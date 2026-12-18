#!/usr/bin/env python3
"""
consent-audit: measure browser-observable activity after a cookie-consent
decision, with a no-decision control.

For every site we run three independent "arms", each in a fresh browser
context (no prior cookies or consent):

    reject   - click the CMP's "Reject all" (or equivalent)
    accept   - click the CMP's "Accept all"
    control  - do nothing (banner left open)

Every arm follows the *same* timeline so the arms are directly comparable:

    goto ──► wait for banner (<= banner_timeout) ──► settle `pre` s
         ──► snapshot cookies, T = now ──► decision (or none)
         ──► observe `post` s ──► snapshot cookies ──► verify consent state

The main comparison is between arms over the identical post-decision
window [T, T+post]. The pre-decision window is recorded as a sanity check:
it should look the same in all three arms.

Arms and sites run concurrently (one headless Chromium, many contexts).

Privacy: we store hostnames, methods, resource types and timing; never
full URLs, request bodies or cookie values (only a short salted hash of
each value, used to detect changes).
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import os
import random
import re
import shlex
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from playwright.async_api import async_playwright, TimeoutError as PWTimeout

from cmps import ALL_BANNERS, detect_cmp, perform_decision, read_consent_state
from consent_state import verify
from domains import registrable_domain, tracker_category

ARMS = ("reject", "accept", "control")
_HASH_SALT = os.urandom(8)  # per run; hashes are only compared within a run

def _hash(value: str) -> str:
    return hashlib.sha256(_HASH_SALT + value.encode()).hexdigest()[:12]


def now() -> float:
    return time.monotonic()


# --------------------------------------------------------------------------
# Site loading
# --------------------------------------------------------------------------
def load_sites(path: Path) -> list[dict]:
    """Accepts the OneTrust .xlsx (Name, Link), or a CSV with either
    `name,url` columns or Tranco-style `rank,domain` rows."""
    rows: list[tuple[str, str]] = []
    if path.suffix.lower() in {".xlsx", ".xlsm"}:
        import openpyxl

        wb = openpyxl.load_workbook(path, read_only=True)
        for r in wb.active.iter_rows(values_only=True):
            if len(r) >= 2 and r[1] and str(r[1]).startswith("http"):
                rows.append((str(r[0] or "").strip(), str(r[1]).strip()))
    else:
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.reader(f):
                if len(r) < 2:
                    continue
                a, b = r[0].strip(), r[1].strip()
                if b.startswith("http"):
                    rows.append((a, b))
                elif a.isdigit() and b:
                    rows.append((b, "https://" + b))

    sites, seen = [], set()
    for name, url in rows:
        p = urlparse(url)
        # drop ad-click tracking parameters copied into the list
        clean = f"{p.scheme}://{p.netloc}{p.path}"
        site = registrable_domain(p.hostname or "")
        if not site or site in seen:
            continue
        seen.add(site)
        sites.append({"name": name or site, "url": clean, "site": site})
    return sites


# --------------------------------------------------------------------------
# Consent actions
# --------------------------------------------------------------------------
# --------------------------------------------------------------------------
# One arm on one site
# --------------------------------------------------------------------------
def cookie_snapshot(cookies: list[dict]) -> dict:
    snap = {}
    for c in cookies:
        key = f'{c["name"]}|{c["domain"]}|{c["path"]}'
        snap[key] = {
            "name": c["name"], "domain": c["domain"].lstrip("."),
            "path": c["path"], "session": c["expires"] in (-1, None),
            "expires": c["expires"], "httpOnly": c["httpOnly"],
            "secure": c["secure"], "sameSite": c.get("sameSite"),
            "value_hash": _hash(c["value"]),
        }
    return snap


def diff_cookies(before: dict, after: dict) -> dict:
    added = [after[k] for k in after.keys() - before.keys()]
    removed = [before[k] for k in before.keys() - after.keys()]
    # "changed" = value or security attribute changed. Expiry refreshes
    # (sliding expiration) are counted separately - they are noise for
    # our question and inflated the pilot's "changed" counts.
    changed, refreshed = [], []
    for k in before.keys() & after.keys():
        b, a = before[k], after[k]
        if b["value_hash"] != a["value_hash"] or any(
            b[f] != a[f] for f in ("httpOnly", "secure", "sameSite", "session")
        ):
            changed.append(a)
        elif b["expires"] != a["expires"]:
            refreshed.append(a)
    return {"added": added, "removed": removed, "changed": changed,
            "expiry_refreshed": len(refreshed)}


async def run_arm(browser, site: dict, arm: str, rep: int, cfg) -> dict:
    t_start = now()
    rec = {
        "site": site["site"], "name": site["name"], "url": site["url"],
        "arm": arm, "rep": rep,
        "started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "pre_s": cfg.pre, "post_s": cfg.post, "status": "ok", "error": None,
    }
    context = await browser.new_context(
        locale=cfg.locale,
        viewport={"width": 1366, "height": 900},
        accept_downloads=False,
        record_har_path=(str(cfg.har_dir / f'{site["site"]}_{arm}_{rep}.har')
                         if cfg.har_dir else None),
    )
    requests: list[dict] = []
    T = {"decision": None}  # monotonic time of the decision
    first_party = {"site": site["site"]}

    def on_request(req):
        host = urlparse(req.url).hostname
        if not host or req.url.startswith(("data:", "blob:")):
            return
        t = now()
        requests.append({
            "t": round(t - t_start, 3),
            "phase": "pre" if T["decision"] is None else "post",
            "host": host,
            "method": req.method,
            "type": req.resource_type,
        })

    failed = {"n": 0, "hosts": {}}

    def on_failed(req):
        failed["n"] += 1
        h = urlparse(req.url).hostname or "?"
        failed["hosts"][h] = failed["hosts"].get(h, 0) + 1

    context.on("request", on_request)  # context-level: frames, popups, workers
    context.on("requestfailed", on_failed)
    page = await context.new_page()
    try:
        try:
            await page.goto(site["url"], wait_until="domcontentloaded",
                            timeout=cfg.nav_timeout * 1000)
        except PWTimeout:
            rec["nav_timeout"] = True  # keep going; page may be usable
        final_host = urlparse(page.url).hostname or ""
        first_party["site"] = registrable_domain(final_host) or site["site"]
        rec["final_url_host"] = final_host
        rec["first_party_site"] = first_party["site"]

        # wait for the banner (or give up), instead of a blind sleep
        banner_t0 = now()
        try:
            await page.wait_for_selector(ALL_BANNERS, state="visible",
                                         timeout=cfg.banner_timeout * 1000)
        except Exception:
            pass
        rec["banner_wait_s"] = round(now() - banner_t0, 2)

        await page.wait_for_timeout(cfg.pre * 1000)
        # detect after settling, so late-loading CMP scripts are seen
        rec.update(await detect_cmp(page))
        cookies_pre = cookie_snapshot(await context.cookies())

        T["decision"] = now()
        rec["decision_at_s"] = round(T["decision"] - t_start, 3)
        action = await perform_decision(page, arm, rec["cmp"], cfg.allow_js_api)
        rec["action_s"] = round(now() - T["decision"], 2)
        rec["action_method"] = action["method"]
        rec["action_selector"] = action["selector"]

        await page.wait_for_timeout(cfg.post * 1000)
        cookies_post = cookie_snapshot(await context.cookies())
        rec["consent_state"] = await read_consent_state(context, page, rec["cmp"])
        rec["consent_verified"] = verify(arm, rec["consent_state"])
        if cfg.screenshots:
            await page.screenshot(path=str(cfg.out / "shots" /
                                           f'{site["site"]}_{arm}_{rep}.png'))
    except Exception as e:  # record the failure, never crash the crawl
        rec["status"] = "error"
        rec["error"] = f"{type(e).__name__}: {str(e)[:200]}"
        cookies_pre = locals().get("cookies_pre", {})
        cookies_post = locals().get("cookies_post", cookies_pre)
    finally:
        try:
            await asyncio.wait_for(context.close(), timeout=10)
        except BaseException:
            pass

    fp = first_party["site"]
    for r in requests:
        r["third_party"] = registrable_domain(r["host"]) != fp
        r["category"] = tracker_category(r["host"])
    for c in list(cookies_pre.values()) + list(cookies_post.values()):
        c["third_party"] = registrable_domain(c["domain"]) != fp
        c["category"] = tracker_category(c["domain"])

    rec["requests"] = requests
    rec["failed_requests"] = failed["n"]
    rec["failed_hosts"] = failed["hosts"]
    rec["cookies_pre"] = list(cookies_pre.values())
    rec["cookies_post"] = list(cookies_post.values())
    rec["cookie_diff"] = diff_cookies(cookies_pre, cookies_post)
    rec["duration_s"] = round(now() - t_start, 2)
    return rec


# --------------------------------------------------------------------------
# Orchestration
# --------------------------------------------------------------------------
def done_keys(path: Path) -> set:
    keys = set()
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
                if r.get("status") == "ok":
                    keys.add((r["site"], r["arm"], r["rep"]))
            except Exception:
                continue
    return keys


def short_summary(rec: dict) -> str:
    post = [r for r in rec["requests"] if r["phase"] == "post"]
    tp = sum(r["third_party"] for r in post)
    trk = sum(r["category"] in ("advertising", "analytics", "social") for r in post)
    return (f'{rec["site"]:<28} {rec["arm"]:<8} {rec.get("action_method","-"):<26}'
            f'{rec.get("consent_verified","-"):<13} post 3p={tp:<4} trk={trk:<4}'
            f'+cookies={len(rec["cookie_diff"]["added"]):<4} {rec["duration_s"]:>5}s'
            + (f'  ERROR {rec["error"]}' if rec["status"] != "ok" else ""))


async def main_async(cfg) -> None:
    sites = load_sites(cfg.sites)
    if cfg.only:
        wanted = {s.strip().lower() for s in cfg.only.split(",")}
        sites = [s for s in sites if s["site"] in wanted]
    if cfg.limit:
        sites = sites[: cfg.limit]
    arms = [a for a in cfg.arms.split(",") if a in ARMS]

    cfg.out.mkdir(parents=True, exist_ok=True)
    if cfg.screenshots:
        (cfg.out / "shots").mkdir(exist_ok=True)
    if cfg.har_dir:
        cfg.har_dir.mkdir(parents=True, exist_ok=True)
    runs_path = cfg.out / "runs.jsonl"
    skip = done_keys(runs_path)

    jobs = [(s, a, rep) for rep in range(cfg.repeats) for s in sites for a in arms
            if (s["site"], a, rep) not in skip]
    random.Random(cfg.seed).shuffle(jobs)  # spread load; avoid order effects

    meta = {
        "started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sites": len(sites), "arms": arms, "repeats": cfg.repeats,
        "pre_s": cfg.pre, "post_s": cfg.post, "concurrency": cfg.concurrency,
        "banner_timeout_s": cfg.banner_timeout, "locale": cfg.locale,
        "allow_js_api": cfg.allow_js_api, "headless": not cfg.headed,
        "jobs_total": len(jobs), "jobs_skipped_resume": len(skip),
        "python": sys.version.split()[0],
    }
    print(f"{len(sites)} sites x {len(arms)} arms x {cfg.repeats} repeats "
          f"= {len(jobs)} runs (concurrency {cfg.concurrency}; "
          f"{len(skip)} already done)")
    per_run = cfg.pre + cfg.post + 8
    print(f"Estimated time: ~{len(jobs) * per_run / cfg.concurrency / 60:.0f} min")

    t0 = now()
    lock = asyncio.Lock()
    sem = asyncio.Semaphore(cfg.concurrency)
    counter = {"n": 0}

    async with async_playwright() as p:
        launch = dict(headless=not cfg.headed)
        if cfg.chrome_channel:
            launch["channel"] = cfg.chrome_channel
        args = shlex.split(cfg.browser_args) if cfg.browser_args else []
        if cfg.testbed:
            args += ["--host-resolver-rules=MAP * 127.0.0.1", "--no-proxy-server",
                     "--ignore-certificate-errors"]
        if args:
            launch["args"] = args
        browser = await p.chromium.launch(**launch)
        meta["browser_version"] = browser.version

        hard_limit = cfg.nav_timeout + cfg.banner_timeout + cfg.pre + cfg.post + 60

        async def worker(site, arm, rep):
            async with sem:
                try:
                    # a page can hang the browser (e.g. an endless script or
                    # dialog); never let one run stall the whole crawl
                    rec = await asyncio.wait_for(run_arm(browser, site, arm, rep, cfg),
                                                 timeout=hard_limit)
                except asyncio.TimeoutError:
                    rec = {"site": site["site"], "name": site["name"], "url": site["url"],
                           "arm": arm, "rep": rep, "status": "error",
                           "error": f"hard timeout after {hard_limit:.0f}s",
                           "requests": [], "cookies_pre": [], "cookies_post": [],
                           "cookie_diff": {"added": [], "removed": [], "changed": [],
                                           "expiry_refreshed": 0},
                           "duration_s": hard_limit}
            async with lock:
                with open(runs_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec) + "\n")
                counter["n"] += 1
                print(f'[{counter["n"]:>4}/{len(jobs)}] {short_summary(rec)}',
                      flush=True)

        await asyncio.gather(*(worker(*j) for j in jobs))
        try:
            await asyncio.wait_for(browser.close(), timeout=30)
        except Exception:
            pass

    meta["wall_clock_s"] = round(now() - t0, 1)
    meta["finished_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    (cfg.out / f"meta_{int(time.time())}.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"\nDone in {meta['wall_clock_s']/60:.1f} min -> {runs_path}")
    print(f"Next: python analyze.py {cfg.out}")


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sites", type=Path, default=Path("OneTrust_Websites.xlsx"),
                    help="xlsx (name, link) or csv (name,url / rank,domain)")
    ap.add_argument("--out", type=Path,
                    default=Path("results") / datetime.now().strftime("run_%Y%m%d_%H%M"))
    ap.add_argument("--arms", default="reject,accept,control")
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--concurrency", type=int, default=6)
    ap.add_argument("--pre", type=float, default=8, help="seconds observed before the decision")
    ap.add_argument("--post", type=float, default=20, help="seconds observed after the decision")
    ap.add_argument("--banner-timeout", type=float, default=10)
    ap.add_argument("--nav-timeout", type=float, default=30)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", default="", help="comma-separated registrable domains")
    ap.add_argument("--locale", default="en-US")
    ap.add_argument("--headed", action="store_true", help="show browser windows (for demos)")
    ap.add_argument("--no-js-api", dest="allow_js_api", action="store_false",
                    help="never use OneTrust's JS API (by default it is the last-resort "
                         "fallback; the method used is recorded per run)")
    ap.add_argument("--screenshots", action="store_true")
    ap.add_argument("--har-dir", type=Path, default=None,
                    help="save a HAR per run (for validating against DevTools)")
    ap.add_argument("--chrome-channel", default="", help='e.g. "chrome" to use installed Chrome')
    ap.add_argument("--browser-args", default="", help=argparse.SUPPRESS)
    ap.add_argument("--testbed", action="store_true",
                    help="route every hostname to the local mock server (testbed/mock_server.py)")
    ap.add_argument("--seed", type=int, default=593)
    return ap.parse_args(argv)


if __name__ == "__main__":
    asyncio.run(main_async(parse_args()))
