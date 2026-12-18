"""Domain helpers: registrable-domain (eTLD+1) extraction and a small,
documented tracker-category list.

If `tldextract` is installed it is used (full Public Suffix List).
Otherwise we fall back to a compact built-in list of multi-label public
suffixes, which covers the sites in our dataset.
"""

from functools import lru_cache

try:  # optional, more accurate
    import tldextract  # type: ignore

    _EXTRACT = tldextract.TLDExtract(suffix_list_urls=())
except Exception:  # pragma: no cover - fallback path
    _EXTRACT = None

# Multi-label public suffixes we are likely to meet (fallback only).
_MULTI_SUFFIXES = {
    "co.uk", "org.uk", "ac.uk", "gov.uk", "ltd.uk", "plc.uk",
    "com.au", "net.au", "org.au", "edu.au", "gov.au",
    "com.br", "net.br", "org.br", "gov.br",
    "co.jp", "ne.jp", "or.jp", "ac.jp",
    "co.nz", "org.nz", "co.za", "org.za", "co.in", "net.in", "org.in",
    "com.mx", "com.ar", "com.co", "com.sg", "com.hk", "com.tw", "com.cn",
    "com.tr", "co.kr", "or.kr", "com.my", "com.ph", "co.id", "com.pe",
    "co.il", "com.sa", "com.eg", "com.ng", "com.vn", "com.ua",
    "cloudfront.net", "azureedge.net", "herokuapp.com", "github.io",
    "appspot.com", "blogspot.com", "azurewebsites.net",
}


@lru_cache(maxsize=50_000)
def registrable_domain(host: str) -> str:
    """Return the eTLD+1 of a hostname ("www.bbc.co.uk" -> "bbc.co.uk")."""
    if not host:
        return ""
    host = host.lower().strip(".")
    if host.replace(".", "").isdigit() or ":" in host:  # IPv4 / IPv6
        return host
    if _EXTRACT is not None:
        ext = _EXTRACT(host)
        if ext.domain and ext.suffix:
            return f"{ext.domain}.{ext.suffix}"
        return host
    labels = host.split(".")
    if len(labels) <= 2:
        return host
    last_two = ".".join(labels[-2:])
    if last_two in _MULTI_SUFFIXES:
        return ".".join(labels[-3:])
    return last_two


def is_third_party(host: str, first_party_site: str) -> bool:
    return registrable_domain(host) != first_party_site


# --------------------------------------------------------------------------
# Tracker categories. Deliberately small and conservative: a domain is
# only labelled if it is overwhelmingly used for the listed purpose. This
# is a heuristic aid for reading results, NOT a claim that a particular
# request tracked anyone.
# --------------------------------------------------------------------------
TRACKER_CATEGORIES = {
    # advertising / ad-tech
    "doubleclick.net": "advertising", "googlesyndication.com": "advertising",
    "googleadservices.com": "advertising", "adnxs.com": "advertising",
    "adsrvr.org": "advertising", "criteo.com": "advertising",
    "criteo.net": "advertising", "rubiconproject.com": "advertising",
    "pubmatic.com": "advertising", "3lift.com": "advertising",
    "openx.net": "advertising", "casalemedia.com": "advertising",
    "amazon-adsystem.com": "advertising", "taboola.com": "advertising",
    "outbrain.com": "advertising", "mathtag.com": "advertising",
    "rlcdn.com": "advertising", "tapad.com": "advertising",
    "agkn.com": "advertising", "bluekai.com": "advertising",
    "demdex.net": "advertising", "everesttech.net": "advertising",
    "stackadapt.com": "advertising", "quantserve.com": "advertising",
    "adform.net": "advertising", "smartadserver.com": "advertising",
    "bidswitch.net": "advertising", "media.net": "advertising",
    "sharethrough.com": "advertising", "yahoo.com": "advertising",
    "zoominfo.com": "advertising", "6sc.co": "advertising",
    "bing.com": "advertising", "ads-twitter.com": "advertising",
    "adroll.com": "advertising", "rfihub.com": "advertising",
    "crwdcntrl.net": "advertising", "krxd.net": "advertising",
    "turn.com": "advertising", "contextweb.com": "advertising",
    # analytics / session replay
    "google-analytics.com": "analytics", "analytics.google.com": "analytics",
    "scorecardresearch.com": "analytics", "hotjar.com": "analytics",
    "hotjar.io": "analytics", "clarity.ms": "analytics",
    "omtrdc.net": "analytics", "2o7.net": "analytics",
    "mixpanel.com": "analytics", "amplitude.com": "analytics",
    "heapanalytics.com": "analytics", "fullstory.com": "analytics",
    "segment.io": "analytics", "segment.com": "analytics",
    "quantummetric.com": "analytics", "contentsquare.net": "analytics",
    "mouseflow.com": "analytics", "chartbeat.com": "analytics",
    "chartbeat.net": "analytics", "optimizely.com": "analytics",
    "kampyle.com": "analytics", "qualtrics.com": "analytics",
    # social
    "facebook.com": "social", "facebook.net": "social",
    "linkedin.com": "social", "licdn.com": "social",
    "twitter.com": "social", "x.com": "social", "t.co": "social",
    "tiktok.com": "social", "tiktokw.us": "social",
    "pinterest.com": "social", "sc-static.net": "social",
    "snapchat.com": "social", "reddit.com": "social", "redditstatic.com": "social",
    # tag managers (load other tags; not trackers on their own)
    "googletagmanager.com": "tag_manager", "adobedtm.com": "tag_manager",
    "tiqcdn.com": "tag_manager", "tealiumiq.com": "tag_manager",
    "ensighten.com": "tag_manager",
    # the consent-management platform itself
    "cookielaw.org": "cmp", "onetrust.com": "cmp", "cookiepro.com": "cmp",
    "onetrust.io": "cmp", "cookiebot.com": "cmp", "cookiebot.eu": "cmp",
    "usercentrics.eu": "cmp", "usercentrics.com": "cmp", "cookieyes.com": "cmp",
    "cdn-cookieyes.com": "cmp",
}

TRACKING_CATEGORIES = {"advertising", "analytics", "social"}


def tracker_category(host: str) -> str:
    """Category of a host, or "" if unknown. Matches on suffix so that
    e.g. stats.g.doubleclick.net -> advertising."""
    host = (host or "").lower().strip(".")
    parts = host.split(".")
    for i in range(len(parts) - 1):
        cand = ".".join(parts[i:])
        if cand in TRACKER_CATEGORIES:
            return TRACKER_CATEGORIES[cand]
    return ""


# First-party cookies written by well-known tracking scripts. These are the
# main signal on many sites, because the tracker runs inside the page and
# stores its ID under the site's own domain.
TRACKER_COOKIE_PREFIXES = (
    "_ga", "_gid", "_gat", "_gcl_", "_fbp", "_fbc", "_uetsid", "_uetvid",
    "_hjSession", "_hjid", "_hjFirstSeen", "_clck", "_clsk", "_pin_unauth",
    "_tt_enable_cookie", "_ttp", "_scid", "_sctr", "_rdt_uuid", "AMCV_",
    "AMCVS_", "s_ecid", "s_cc", "s_sq", "mbox", "ajs_anonymous_id",
    "ajs_user_id", "_li_", "li_", "_parsely", "__qca", "_cs_", "_hp2_",
    "mp_", "amp_", "optimizely", "_mkto_trk", "__hstc", "hubspotutk",
    "_dc_gtm_", "IDE", "test_cookie", "_an_uid",
)


def is_tracker_cookie_name(name: str) -> bool:
    return any(name.startswith(p) for p in TRACKER_COOKIE_PREFIXES)
