#!/usr/bin/env python3
"""
Confirm which consent-management platform (CMP) each candidate site really
uses, from this machine's location, and write the crawl list.

Third-party "sites using X" lists (BuiltWith, Wappalyzer, wmtips) are
often stale or describe a different region, so every candidate is loaded
once and checked for the CMP's script and a visible banner.

    python detect_cmps.py site_lists/candidates_cookiebot.csv --expect cookiebot \
        --out site_lists/sites_cookiebot.csv --keep 50

Writes:
    <out>                    name,url of the first --keep sites (in input order)
                             where the expected CMP is present AND its banner
                             is visible (a decision can only be made then)
    <out stem>_report.csv    one row per candidate: what was found and why it
                             was kept or dropped
"""
import argparse
import asyncio
import csv
import shlex
from pathlib import Path
from urllib.parse import urlparse

from playwright.async_api import async_playwright

from cmps import ALL_BANNERS, detect_cmp


async def check(browser, row, cfg):
    out = {"name": row["name"], "url": row["url"], "source": row.get("source", ""),
           "final_url": "", "cmp": "", "cmps_present": "", "banner_visible": False,
           "status": "ok", "error": ""}
    urls = [row["url"]]
    host = urlparse(row["url"]).hostname or ""
    if host.count(".") == 1:  # bare domain: try www. too
        urls.append(row["url"].replace("://", "://www.", 1))
    for url in urls:
        ctx = await browser.new_context(locale="en-US", viewport={"width": 1366, "height": 900})
        page = await ctx.new_page()
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=cfg.nav_timeout * 1000)
            try:
                await page.wait_for_selector(ALL_BANNERS, state="visible", timeout=cfg.wait * 1000)
            except Exception:
                pass
            await page.wait_for_timeout(1500)
            info = await detect_cmp(page)
            out.update(final_url=page.url, cmp=info["cmp"],
                       cmps_present=" ".join(info["cmps_present"]),
                       banner_visible=info["banner_visible"], status="ok", error="", url=url)
            await ctx.close()
            return out
        except Exception as e:
            out.update(status="error", error=f"{type(e).__name__}: {str(e)[:120]}")
        finally:
            try:
                await ctx.close()
            except Exception:
                pass
    return out


async def main_async(cfg):
    with open(cfg.candidates, newline="", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r.get("url", "").startswith("http")]
    print(f"Checking {len(rows)} candidates for {cfg.expect} (concurrency {cfg.concurrency})")
    sem = asyncio.Semaphore(cfg.concurrency)
    results = [None] * len(rows)
    done = {"n": 0}
    async with async_playwright() as p:
        launch = {"headless": True}
        if cfg.chrome_channel:
            launch["channel"] = cfg.chrome_channel
        args = shlex.split(cfg.browser_args) if cfg.browser_args else []
        if cfg.testbed:
            args += ["--host-resolver-rules=MAP * 127.0.0.1", "--no-proxy-server",
                     "--ignore-certificate-errors"]
        if args:
            launch["args"] = args
        browser = await p.chromium.launch(**launch)

        async def one(i, row):
            async with sem:
                results[i] = await check(browser, row, cfg)
            done["n"] += 1
            r = results[i]
            print(f'[{done["n"]:>3}/{len(rows)}] {r["name"]:<34} cmp={r["cmp"] or "-":<10} '
                  f'banner={str(r["banner_visible"]):<5} {r["status"]} {r["error"][:60]}', flush=True)

        await asyncio.gather(*(one(i, r) for i, r in enumerate(rows)))
        await browser.close()

    kept = []
    for r in results:
        if r["status"] != "ok":
            r["decision"] = "dropped: site did not load"
        elif cfg.expect not in r["cmps_present"].split():
            r["decision"] = f"dropped: {cfg.expect} not found" + (f" (found {r['cmp']})" if r["cmp"] not in ("", "unknown") else "")
        elif not r["banner_visible"]:
            r["decision"] = "dropped: no banner shown in this region"
        elif len(kept) >= cfg.keep:
            r["decision"] = "eligible (beyond --keep)"
        else:
            r["decision"] = "kept"
            kept.append(r)

    cfg.out.parent.mkdir(parents=True, exist_ok=True)
    with open(cfg.out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["name", "url"])
        for r in kept:
            w.writerow([r["name"], r["url"]])
    report = cfg.out.with_name(cfg.out.stem + "_report.csv")
    with open(report, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        w.writeheader()
        w.writerows(results)
    from collections import Counter
    print("\n" + "\n".join(f"  {n:>3}  {d}" for d, n in Counter(
        r["decision"].split(" (")[0] for r in results).most_common()))
    print(f"\nKept {len(kept)} {cfg.expect} sites -> {cfg.out}  (details: {report})")


def parse_args():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("candidates", type=Path)
    ap.add_argument("--expect", required=True, choices=["onetrust", "cookiebot", "cookieyes"])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--keep", type=int, default=50)
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--wait", type=float, default=10, help="seconds to wait for a banner")
    ap.add_argument("--nav-timeout", type=float, default=30)
    ap.add_argument("--chrome-channel", default="")
    ap.add_argument("--browser-args", default="")
    ap.add_argument("--testbed", action="store_true")
    return ap.parse_args()


if __name__ == "__main__":
    asyncio.run(main_async(parse_args()))
