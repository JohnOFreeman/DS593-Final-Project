"""Check a CMP's recorded consent against the decision we intended.

`state["groups"]` is a "category:1/0" list in each CMP's own vocabulary:
    OneTrust   C0001:1,C0002:0,C0003:0,C0004:0   (or older 1:1,2:0,... / 0:1,1:0,...)
    Cookiebot  necessary:1,preferences:0,statistics:0,marketing:0
    CookieYes  necessary:1,functional:0,analytics:0,performance:0,advertisement:0
The strictly-necessary category is always on and cannot be refused, so it
is excluded before checking the optional ones.
"""

NECESSARY_IDS = {"C0001", "1", "necessary"}
# categories that carry tracking (as opposed to e.g. "functional"/"preferences")
TRACKING_IDS = {"C0002", "C0004", "2", "4",                      # OneTrust
                "statistics", "marketing",                       # Cookiebot
                "analytics", "performance", "advertisement"}     # CookieYes


def parse_groups(groups: str | None) -> dict:
    flags = {}
    for part in (groups or "").split(","):
        if ":" in part:
            g, v = part.split(":", 1)
            flags[g.strip()] = v.strip()
    return flags


def optional_groups(flags: dict) -> dict:
    necessary = NECESSARY_IDS & flags.keys()
    if "0" in flags and flags["0"] == "1" and (not necessary or flags.get("1") == "0"):
        necessary = {"0"}  # OneTrust 0-based numbering: group 0 is necessary
    return {g: v for g, v in flags.items() if g not in necessary}


def verify(arm: str, state: dict) -> str:
    """'verified', 'partial', 'contradicted' or 'unknown'."""
    decided = state.get("decided", state.get("alert_box_closed"))
    if arm == "control":
        return "contradicted" if decided else "verified"
    opt = optional_groups(parse_groups(state.get("groups")))
    if not opt:
        return "unknown"
    if arm == "accept":
        return "verified" if all(v == "1" for v in opt.values()) else "contradicted"
    if all(v == "0" for v in opt.values()):
        return "verified"
    # Some sites keep a non-tracking category (functional, preferences)
    # always on. If every tracking category is off we call it "partial".
    tracking = [g for g in opt if g in TRACKING_IDS]
    if tracking and all(opt[g] == "0" for g in tracking):
        return "partial"
    # US (CCPA) opt-out: only selling/sharing for advertising is switched off
    if decided and opt.get("advertisement") == "0":
        return "optout"
    return "contradicted"
