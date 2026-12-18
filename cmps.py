"""Consent-management-platform (CMP) adapters.

Each CMP renders the same element IDs / classes on every customer site,
which is what makes automatic, consistent clicking possible. An adapter
says how to:
    detect   - is this CMP on the page, and is its banner visible?
    decide   - which controls mean reject / accept / open settings
    read     - where the CMP records the user's decision (for verification)

Supported: OneTrust, Cookiebot (Usercentrics), CookieYes (including the
older "CookieLawInfo" WordPress plugin that CookieYes grew out of).
"""

from __future__ import annotations

import re
from urllib.parse import unquote

CMPS = {
    "onetrust": {
        "banner": "#onetrust-banner-sdk",
        "reject": ["#onetrust-reject-all-handler"],
        "accept": ["#onetrust-accept-btn-handler"],
        "settings": ["#onetrust-pc-btn-handler", ".ot-sdk-show-settings", "#ot-sdk-btn"],
        "pc_reject": [".ot-pc-refuse-all-handler"],
        "pc_accept": ["#accept-recommended-btn-handler"],
        "pc_save": [".save-preference-btn-handler"],
        "pc_toggles": "#onetrust-pc-sdk input.category-switch-handler",
        "open_pc_js": "OneTrust.ToggleInfoDisplay()",
        "js_reject": "OneTrust.RejectAll()",
        "js_accept": "OneTrust.AllowAll()",
        "present_js": "typeof window.OneTrust !== 'undefined' || !!document.querySelector('#onetrust-banner-sdk')",
    },
    "cookiebot": {
        "banner": "#CybotCookiebotDialog",
        "reject": ["#CybotCookiebotDialogBodyButtonDecline"],
        "accept": ["#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll",
                   "#CybotCookiebotDialogBodyButtonAccept"],
        "settings": ["#CybotCookiebotDialogBodyLevelButtonCustomize",
                     "#CybotCookiebotDialogNavDetails"],
        "pc_reject": ["#CybotCookiebotDialogBodyButtonDecline"],
        "pc_accept": ["#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll"],
        "pc_save": ["#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowallSelection",
                    "#CybotCookiebotDialogBodyButtonLevelOptinAllowallSelection"],
        "pc_toggles": "#CybotCookiebotDialog input[type=checkbox]:not([disabled])",
        "open_pc_js": "Cookiebot.renew()",
        "js_reject": "Cookiebot.submitCustomConsent(false, false, false)",
        "js_accept": "Cookiebot.submitCustomConsent(true, true, true)",
        "present_js": "typeof window.Cookiebot !== 'undefined' || !!document.querySelector('#CybotCookiebotDialog') || !!document.querySelector('script[src*=\"cookiebot.com\"],script[src*=\"cookiebot.eu\"]')",
    },
    "cookieyes": {
        "banner": ".cky-consent-container, #cookie-law-info-bar",
        "reject": ['[data-cky-tag="reject-button"]', ".cky-btn-reject",
                   "#cookie_action_close_header_reject"],
        "accept": ['[data-cky-tag="accept-button"]', ".cky-btn-accept",
                   "#wt-cli-accept-all-btn", "#cookie_action_close_header"],
        "settings": ['[data-cky-tag="settings-button"]', ".cky-btn-customize",
                     '[data-cky-tag="revisit-consent"]', ".cky-btn-revisit",
                     ".cli_settings_button"],
        "pc_reject": ['[data-cky-tag="detail-reject-button"]', ".cky-preference-container .cky-btn-reject"],
        "pc_accept": ['[data-cky-tag="detail-accept-button"]', ".cky-preference-container .cky-btn-accept"],
        "pc_save": ['[data-cky-tag="detail-save-button"]', ".cky-btn-preferences",
                    "#wt-cli-privacy-save-btn"],
        "pc_toggles": ".cky-preference-container input[type=checkbox]:not([disabled]), .cli-modal input[type=checkbox]:not([disabled])",
        "open_pc_js": None,
        "js_reject": None,
        "js_accept": None,
        # US (CCPA) mode: no reject button, only a "Do Not Sell or Share"
        # link that opens a box with an opt-out switch and a confirm button
        "ccpa": {
            "trigger": ['[data-cky-tag="optout-button"]', ".cky-btn-optout"],
            "checkbox": ["#ckyCCPAOptOut", '[data-cky-tag*="optout"] input[type=checkbox]',
                         '[class*="opt-out"] input[type=checkbox]',
                         '[class*="optout"] input[type=checkbox]'],
            "confirm": ['[data-cky-tag="optout-confirm-button"]', ".cky-btn-confirm",
                        '[class*="opt-out"] button[class*="confirm"]'],
        },
        "present_js": "typeof window.getCkyConsent === 'function' || !!document.querySelector('.cky-consent-container,#cookie-law-info-bar') || !!document.querySelector('script[src*=\"cookieyes.com\"]')",
    },
}

ALL_BANNERS = ", ".join(c["banner"] for c in CMPS.values())

GENERIC_REJECT = re.compile(
    r"\b(reject( all)?|decline( all)?|deny( all)?|refuse( all)?|"
    r"only (allow )?(necessary|essential|required)|"
    r"necessary (cookies )?only|use necessary cookies only|"
    r"do not (sell|share))\b", re.I)
OPTOUT_LINK = re.compile(r"do not (sell|share)", re.I)
CONFIRM = re.compile(r"\b(save|confirm|submit|opt[- ]?out|apply)\b", re.I)
GENERIC_ACCEPT = re.compile(
    r"\b(accept( all)?( cookies)?|allow all( cookies)?|agree( to all)?|"
    r"i agree|got it|ok(ay)?)\b", re.I)


async def detect_cmp(page) -> dict:
    """Which supported CMP is present, and is its banner visible?"""
    js = "() => ({" + ",".join(
        f'"{name}": (() => {{ try {{ return {c["present_js"]} }} catch (e) {{ return false }} }})()'
        for name, c in CMPS.items()) + "})"
    present = await page.evaluate(js)
    vis_js = """(sel) => {
        for (const b of document.querySelectorAll(sel)) {
            const s = getComputedStyle(b), r = b.getBoundingClientRect();
            if (s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0)
                return true;
        }
        return false;
    }"""
    found = [n for n, p in present.items() if p]
    cmp_name = found[0] if found else "unknown"
    banner_visible = False
    if cmp_name != "unknown":
        banner_visible = await page.evaluate(vis_js, CMPS[cmp_name]["banner"])
    return {
        "cmp": cmp_name,
        "cmps_present": found,
        "banner_visible": banner_visible,
        # kept for compatibility with earlier OneTrust-only results
        "onetrust_banner_visible": banner_visible and cmp_name == "onetrust",
    }


async def _click_first_visible(page, selectors, timeout=1500) -> str | None:
    for frame in page.frames:
        for sel in selectors:
            try:
                loc = frame.locator(sel).first
                if await loc.count() and await loc.is_visible():
                    await loc.click(timeout=timeout)
                    return sel
            except Exception:
                continue
    return None


async def _js(page, expr: str | None) -> bool:
    if not expr:
        return False
    obj = expr.split(".")[0]
    try:
        return await page.evaluate(
            f"() => {{ if (typeof window.{obj} === 'undefined') return false; "
            f"{expr}; return true }}")
    except Exception:
        return False


async def perform_decision(page, arm: str, cmp_name: str, allow_js_api: bool) -> dict:
    """Try, in order of how closely they match a real user:
       1. the banner's own button
       2. the preference centre's reject/accept-all button
       3. preference centre: switch every optional toggle off/on, save
       4. a generic button whose text matches reject/accept wording
       5. (optional) the CMP's JavaScript API
    Returns which method worked."""
    if arm == "control":
        return {"method": "none", "selector": None}
    c = CMPS.get(cmp_name)
    if c is None:  # unknown CMP: only the generic text route is possible
        c = {k: [] for k in ("reject", "accept", "settings", "pc_reject", "pc_accept", "pc_save")}
        c.update({"pc_toggles": None, "open_pc_js": None, "js_reject": None, "js_accept": None})

    sel = await _click_first_visible(page, c[arm])
    if sel:
        return {"method": "banner_button", "selector": sel}

    if arm == "reject" and c.get("ccpa"):
        res = await _ccpa_optout(page, c["ccpa"])
        if res:
            return res

    opened = await _click_first_visible(page, c["settings"])
    via_api = False
    if not opened and allow_js_api:
        via_api = opened = await _js(page, c["open_pc_js"])
    suffix = "_opened_via_api" if via_api else ""
    if opened:
        await page.wait_for_timeout(800)
        sel = await _click_first_visible(page, c["pc_" + arm])
        if sel:
            return {"method": "preference_center" + suffix, "selector": sel}
        if c["pc_toggles"]:
            try:
                toggles = page.locator(c["pc_toggles"])
                want = arm == "accept"
                for i in range(await toggles.count()):
                    t = toggles.nth(i)
                    if await t.is_disabled():
                        continue
                    if await t.is_checked() != want:
                        await t.evaluate("el => el.click()")
                sel = await _click_first_visible(page, c["pc_save"])
                if sel:
                    return {"method": "preference_center_toggles" + suffix, "selector": sel}
            except Exception:
                pass

    pattern = GENERIC_REJECT if arm == "reject" else GENERIC_ACCEPT
    for frame in page.frames:
        try:
            btns = frame.get_by_role("button", name=pattern)
            for i in range(min(await btns.count(), 5)):
                b = btns.nth(i)
                if await b.is_visible():
                    label = (await b.inner_text(timeout=1000)).strip()[:60]
                    await b.click(timeout=1500)
                    return {"method": "generic_text", "selector": label}
        except Exception:
            continue

    if allow_js_api and await _js(page, c["js_" + arm]):
        return {"method": "js_api", "selector": c["js_" + arm]}
    return {"method": "failed", "selector": None}


async def _ccpa_optout(page, ccpa: dict) -> dict | None:
    """Complete a US-style "Do Not Sell or Share" opt-out: open the box,
    switch the opt-out on, confirm."""
    trig = await _click_first_visible(page, ccpa["trigger"])
    if not trig:
        for frame in page.frames:
            try:
                for role in ("button", "link"):
                    loc = frame.get_by_role(role, name=OPTOUT_LINK)
                    for i in range(min(await loc.count(), 3)):
                        el = loc.nth(i)
                        if await el.is_visible():
                            trig = (await el.inner_text(timeout=1000)).strip()[:40]
                            await el.click(timeout=1500)
                            break
                    if trig:
                        break
            except Exception:
                continue
            if trig:
                break
    if not trig:
        return None
    await page.wait_for_timeout(1000)
    ticked = None
    for sel in ccpa["checkbox"]:
        try:
            loc = page.locator(sel).first
            if await loc.count():
                if not await loc.is_checked():
                    await loc.evaluate("el => el.click()")
                ticked = sel
                break
        except Exception:
            continue
    conf = await _click_first_visible(page, ccpa["confirm"])
    if not conf:
        try:
            btns = page.get_by_role("button", name=CONFIRM)
            for i in range(min(await btns.count(), 6)):
                b = btns.nth(i)
                if await b.is_visible():
                    conf = (await b.inner_text(timeout=1000)).strip()[:40]
                    await b.click(timeout=1500)
                    break
        except Exception:
            pass
    return {"method": "ccpa_optout" if conf else "ccpa_optout_unconfirmed",
            "selector": f"{trig} | {ticked} | {conf}"}


async def read_consent_state(context, page, cmp_name: str) -> dict:
    """The CMP's own record of the decision, normalized to
    {"cmp", "groups", "decided", ...}. `groups` maps category -> "1"/"0"."""
    cookies = {c["name"]: c["value"] for c in await context.cookies()}
    state = {"cmp": cmp_name, "groups": None, "decided": False}

    if cmp_name == "onetrust":
        v = cookies.get("OptanonConsent", "")
        m = re.search(r"(?:^|&)groups=([^&]*)", v)
        if m:
            state["groups"] = unquote(m.group(1))  # "C0001:1,C0002:0,..." string
        state["alert_box_closed"] = "OptanonAlertBoxClosed" in cookies
        state["decided"] = state["alert_box_closed"]
        try:
            state["active_groups"] = await page.evaluate("() => window.OnetrustActiveGroups || null")
        except Exception:
            pass

    elif cmp_name == "cookiebot":
        api = None
        try:
            api = await page.evaluate(
                "() => window.Cookiebot ? {consent: Cookiebot.consent || null, "
                "hasResponse: !!Cookiebot.hasResponse, consented: !!Cookiebot.consented, "
                "declined: !!Cookiebot.declined} : null")
        except Exception:
            pass
        flags = {}
        if api and api.get("consent"):
            for k in ("necessary", "preferences", "statistics", "marketing"):
                if k in api["consent"]:
                    flags[k] = "1" if api["consent"][k] else "0"
        raw = unquote(cookies.get("CookieConsent", ""))
        if not flags and raw:
            for k in ("necessary", "preferences", "statistics", "marketing"):
                m = re.search(rf"{k}\s*:\s*(true|false)", raw)
                if m:
                    flags[k] = "1" if m.group(1) == "true" else "0"
        m = re.search(r"method\s*:\s*'?(\w+)", raw)
        state["method"] = m.group(1) if m else None  # explicit / implied
        state["groups"] = ",".join(f"{k}:{v}" for k, v in flags.items()) or None
        state["decided"] = bool(api and api.get("hasResponse")) and state["method"] != "implied"

    elif cmp_name == "cookieyes":
        v = unquote(cookies.get("cookieyes-consent", ""))
        if v:
            kv = dict(p.split(":", 1) for p in v.split(",") if ":" in p)
            cats = {k: ("1" if kv[k] == "yes" else "0") for k in
                    ("necessary", "functional", "analytics", "performance", "advertisement", "other")
                    if k in kv}
            state["groups"] = ",".join(f"{k}:{x}" for k, x in cats.items()) or None
            state["decided"] = kv.get("action") == "yes"
        else:  # legacy CookieLawInfo plugin
            cats = {}
            for name, val in cookies.items():
                if name.startswith("cookielawinfo-checkbox-"):
                    cats[name.removeprefix("cookielawinfo-checkbox-")] = "1" if val == "yes" else "0"
            if cats:
                state["groups"] = ",".join(f"{k}:{x}" for k, x in cats.items())
            state["decided"] = "viewed_cookie_policy" in cookies or "CookieLawInfoConsent" in cookies
    # keep the field the OneTrust-era analysis expects
    state.setdefault("alert_box_closed", state["decided"])
    return state
