#!/usr/bin/env python3
"""
Local testbed: three fake OneTrust-protected websites plus fake tracker
hosts, all served from one process. Used to validate the crawler with
known ground truth (no internet needed).

Run Chromium with  --host-resolver-rules="MAP * 127.0.0.1"  so every
hostname below resolves to this server.

Sites (ground truth):
  www.compliant.test   reject -> no trackers after the decision
  www.leaky.test       reject -> ad beacon keeps firing (a "leak")
  www.prefcenter.test  banner has NO reject button; reject is only inside
                       the preference centre (tests the fallback path)
  www.optout.test      US-style opt-out: no banner, trackers run by default,
                       a footer "Cookie Settings" link opens the preference
                       centre where the user can reject (control ~ accept)
All three load a tag manager and the CMP before any decision, and the
static.<site> subdomain is first-party (tests eTLD+1 grouping).
"""

import argparse
import socket
import ssl
import subprocess
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SITE_CFG = {
    "compliant.test": {"leak": False, "banner_reject": True},
    "leaky.test": {"leak": True, "banner_reject": True},
    "prefcenter.test": {"leak": False, "banner_reject": False},
    "optout.test": {"leak": False, "banner_reject": False, "optout": True},
}

# Sites protected by the other two CMPs (ground truth: compliant, and a
# CookieYes site whose reject leaves an ad beacon running).
OTHER_CMP_SITES = {
    "cookiebot.test": {"cmp": "cookiebot", "leak": False},
    "cookieyes.test": {"cmp": "cookieyes", "leak": False},
    "cookieyesleak.test": {"cmp": "cookieyes", "leak": True},
    "cookieyesus.test": {"cmp": "cookieyes_us", "leak": False},
}

OTHER_PAGE = """<!doctype html><html><head><title>{site}</title>
<script src="http://www.googletagmanager.com:{port}/gtm.js"></script>
<script src="{cmp_src}"></script>
</head><body><h1>{site}</h1><p>Mock {cmp} customer site.</p>
<img src="http://static.{site}:{port}/logo.png"></body></html>"""

TRACKERS_JS = r"""
  function add(src){ const s=document.createElement("script"); s.src=src; document.head.appendChild(s); }
  function pixel(src){ (new Image()).src = src + "?r=" + Math.random(); }
  function loadTrackers(){
    add("http://www.google-analytics.com:"+P+"/analytics.js");
    add("http://connect.facebook.net:"+P+"/fbevents.js");
    setInterval(() => pixel("http://stats.g.doubleclick.net:"+P+"/collect"), 2000);
    setInterval(() => pixel("http://match.adsrvr.org:"+P+"/track"), 3000);
  }
  function leak(){ setInterval(() => pixel("http://stats.g.doubleclick.net:"+P+"/collect"), 2000); }
"""

# Subset of Cookiebot's dialog DOM and JS API
COOKIEBOT_JS = r"""
(function(){
  const P = location.port, LEAK = %(leak)s;
""" + TRACKERS_JS + r"""
  function decide(pref, stat, mkt){
    const v = "{stamp:'abc',necessary:true,preferences:"+pref+",statistics:"+stat+",marketing:"+mkt+",method:'explicit',ver:1}";
    document.cookie = "CookieConsent=" + encodeURIComponent(v) + "; path=/; max-age=31536000";
    Cookiebot.consent = {necessary:true, preferences:pref, statistics:stat, marketing:mkt};
    Cookiebot.hasResponse = true; Cookiebot.consented = mkt; Cookiebot.declined = !mkt;
    document.getElementById("CybotCookiebotDialog").style.display = "none";
    if (stat || mkt) loadTrackers(); else if (LEAK) leak();
  }
  window.Cookiebot = { consent:{necessary:true,preferences:false,statistics:false,marketing:false},
    hasResponse:false, submitCustomConsent:(a,b,c)=>decide(a,b,c), renew:()=>{} };
  setTimeout(function(){
    const d = document.createElement("div");
    d.id = "CybotCookiebotDialog";
    d.style.cssText = "position:fixed;bottom:0;left:0;right:0;background:#eee;padding:20px";
    d.innerHTML = '<p>This website uses cookies.</p>' +
      '<button id="CybotCookiebotDialogBodyButtonDecline">Deny</button>' +
      '<button id="CybotCookiebotDialogBodyLevelButtonCustomize">Customize</button>' +
      '<button id="CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll">Allow all</button>';
    document.body.appendChild(d);
    document.getElementById("CybotCookiebotDialogBodyButtonDecline").onclick = () => decide(false,false,false);
    document.getElementById("CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll").onclick = () => decide(true,true,true);
  }, 1000);
})();
"""

# CookieYes in US (CCPA) mode: tracking on by default, the only control is a
# "Do Not Sell or Share" link -> box with an opt-out switch -> save.
# Deliberately uses no data-cky-tag attributes, to exercise the generic path.
COOKIEYES_US_JS = r"""
(function(){
  const P = location.port, LEAK = %(leak)s;
""" + TRACKERS_JS + r"""
  const timers = [];
  function setCookie(ad, action){
    const v = "consentid:abc,consent:yes,action:"+action+",necessary:yes,functional:yes,analytics:yes,performance:yes,advertisement:"+ad;
    document.cookie = "cookieyes-consent=" + v + "; path=/; max-age=31536000";
  }
  setCookie("yes", "");
  window.getCkyConsent = () => ({isUserActionCompleted: document.cookie.includes("action:yes")});
  window.addEventListener("load", () => {
    add("http://www.google-analytics.com:"+P+"/analytics.js");
    timers.push(setInterval(() => pixel("http://stats.g.doubleclick.net:"+P+"/collect"), 2000));
  });
  setTimeout(function(){
    const d = document.createElement("div");
    d.className = "cky-consent-container";
    d.style.cssText = "position:fixed;bottom:0;left:0;right:0;background:#eee;padding:20px";
    d.innerHTML = '<p>We use cookies.</p><a href="#" id="dns">Do Not Sell or Share My Personal Information</a>';
    document.body.appendChild(d);
    const m = document.createElement("div");
    m.className = "cky-opt-out-container";
    m.style.cssText = "display:none;position:fixed;top:20%%;left:20%%;background:#fff;padding:20px;border:1px solid";
    m.innerHTML = '<label><input type="checkbox" id="optsw"> Do Not Sell or Share My Personal Information</label>' +
      '<button id="cancel">Cancel</button><button id="save">Save My Preferences</button>';
    document.body.appendChild(m);
    document.getElementById("dns").onclick = (e) => { e.preventDefault(); m.style.display = "block"; };
    document.getElementById("save").onclick = () => {
      if (document.getElementById("optsw").checked) { setCookie("no", "yes"); timers.forEach(clearInterval); }
      else setCookie("yes", "yes");
      m.style.display = "none"; d.style.display = "none";
    };
  }, 1000);
})();
"""

# Subset of CookieYes' banner DOM (data-cky-tag attributes) and cookie
COOKIEYES_JS = r"""
(function(){
  const P = location.port, LEAK = %(leak)s;
""" + TRACKERS_JS + r"""
  function decide(on){
    const y = on ? "yes" : "no";
    const v = "consentid:abc,consent:"+y+",action:yes,necessary:yes,functional:"+y+",analytics:"+y+",performance:"+y+",advertisement:"+y+",other:"+y;
    document.cookie = "cookieyes-consent=" + v + "; path=/; max-age=31536000";
    document.querySelector(".cky-consent-container").style.display = "none";
    if (on) loadTrackers(); else if (LEAK) leak();
  }
  window.getCkyConsent = () => ({isUserActionCompleted: document.cookie.includes("action:yes")});
  setTimeout(function(){
    const d = document.createElement("div");
    d.className = "cky-consent-container";
    d.style.cssText = "position:fixed;bottom:0;left:0;right:0;background:#eee;padding:20px";
    d.innerHTML = '<p>We value your privacy</p>' +
      '<button class="cky-btn cky-btn-customize" data-cky-tag="settings-button">Customize</button>' +
      '<button class="cky-btn cky-btn-reject" data-cky-tag="reject-button">Reject All</button>' +
      '<button class="cky-btn cky-btn-accept" data-cky-tag="accept-button">Accept All</button>';
    document.body.appendChild(d);
    d.querySelector('[data-cky-tag="reject-button"]').onclick = () => decide(false);
    d.querySelector('[data-cky-tag="accept-button"]').onclick = () => decide(true);
  }, 1000);
})();
"""

PAGE = """<!doctype html><html><head><title>{site}</title>
<link rel="stylesheet" href="http://static.{site}:{port}/style.css">
<script src="http://www.googletagmanager.com:{port}/gtm.js"></script>
<script src="http://cdn.cookielaw.org:{port}/otSDKStub.js?leak={leak}&br={br}&oo={oo}"></script>
</head><body><h1>{site}</h1><p>Mock OneTrust customer site.</p>
<img src="http://static.{site}:{port}/logo.png">
<script>document.cookie = "session_id=abc; path=/";</script>
<footer><button class="ot-sdk-show-settings" id="ot-sdk-btn">Cookie Settings</button></footer>
</body></html>"""

# A faithful-enough subset of the OneTrust banner DOM + JS API.
CMP_JS = r"""
(function(){
  const P = location.port, LEAK = %(leak)s, BR = %(br)s, OPTOUT = %(oo)s;
  const timers = [];
  const groups = ["C0001","C0002","C0003","C0004"];
  function setConsent(on){
    const g = groups.map(x => x + ":" + (x==="C0001"||on ? 1 : 0)).join(",");
    document.cookie = "OptanonConsent=isGpcEnabled=0&groups=" + encodeURIComponent(g) + "; path=/; max-age=31536000";
    document.cookie = "OptanonAlertBoxClosed=" + new Date().toISOString() + "; path=/; max-age=31536000";
    window.OnetrustActiveGroups = "," + groups.filter(x => x==="C0001"||on).join(",") + ",";
    document.getElementById("onetrust-banner-sdk").style.display = "none";
    document.getElementById("onetrust-pc-sdk").style.display = "none";
    if (!on) { timers.forEach(clearInterval); timers.length = 0; }
    if (on && !OPTOUT) loadTrackers(); else if (!on && LEAK) leak();
  }
  function add(src){ const s=document.createElement("script"); s.src=src; document.head.appendChild(s); }
  function pixel(src){ (new Image()).src = src + (src.includes("?")?"&":"?") + "r=" + Math.random(); }
  function loadTrackers(){
    add("http://www.google-analytics.com:"+P+"/analytics.js");
    add("http://connect.facebook.net:"+P+"/fbevents.js");
    timers.push(setInterval(() => pixel("http://stats.g.doubleclick.net:"+P+"/collect"), 2000));
    timers.push(setInterval(() => pixel("http://match.adsrvr.org:"+P+"/track"), 3000));
  }
  function leak(){ setInterval(() => pixel("http://stats.g.doubleclick.net:"+P+"/collect"), 2000); }
  window.OneTrust = { RejectAll: () => setConsent(false), AllowAll: () => setConsent(true) };
  window.OnetrustActiveGroups = OPTOUT ? ",C0001,C0002,C0003,C0004," : ",C0001,";
  if (OPTOUT) window.addEventListener("load", loadTrackers);
  // banner appears after a short delay, like the real SDK
  setTimeout(function(){
    const b = document.createElement("div");
    b.id = "onetrust-banner-sdk";
    b.style.cssText = "position:fixed;bottom:0;left:0;right:0;background:#eee;padding:20px";
    b.innerHTML = '<p>We use cookies.</p>' +
      '<button id="onetrust-pc-btn-handler">Cookie Settings</button>' +
      (BR ? '<button id="onetrust-reject-all-handler">Reject All</button>' : '') +
      '<button id="onetrust-accept-btn-handler">Accept All Cookies</button>';
    if (OPTOUT) b.style.display = "none";   // US-style: no banner shown
    document.body.appendChild(b);
    const pc = document.createElement("div");
    pc.id = "onetrust-pc-sdk";
    pc.style.cssText = "display:none;position:fixed;top:10%%;left:10%%;background:#fff;padding:20px;border:1px solid";
    pc.innerHTML = '<button class="ot-pc-refuse-all-handler">Reject All</button>' +
      '<button id="accept-recommended-btn-handler">Allow All</button>';
    document.body.appendChild(pc);
    document.getElementById("onetrust-reject-all-handler") &&
      document.getElementById("onetrust-reject-all-handler").addEventListener("click", () => setConsent(false));
    document.getElementById("onetrust-accept-btn-handler").addEventListener("click", () => setConsent(true));
    document.getElementById("onetrust-pc-btn-handler").addEventListener("click", () => pc.style.display = "block");
    document.getElementById("ot-sdk-btn").addEventListener("click", () => pc.style.display = "block");
    window.OneTrust.ToggleInfoDisplay = () => pc.style.display = "block";
    pc.querySelector(".ot-pc-refuse-all-handler").addEventListener("click", () => setConsent(false));
    pc.querySelector("#accept-recommended-btn-handler").addEventListener("click", () => setConsent(true));
  }, 1200);
})();
"""

TRACKER_JS = {
    "www.googletagmanager.com": "/* tag manager: loads the CMP-gated tags */",
    "www.google-analytics.com": 'document.cookie="_ga=GA1.1."+Date.now()+"; path=/; max-age=63072000";',
    "connect.facebook.net": 'document.cookie="_fbp=fb.1."+Date.now()+"; path=/; max-age=7776000";',
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body: bytes, ctype: str, cookie: str | None = None):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        port = self.server.server_address[1]
        path = self.path.split("?")[0]
        qs = self.path.split("?")[1] if "?" in self.path else ""
        for site, cfg in SITE_CFG.items():
            if host == "www." + site and path == "/":
                html = PAGE.format(site=site, port=port,
                                   leak=int(cfg["leak"]), br=int(cfg["banner_reject"]),
                                   oo=int(cfg.get("optout", False)))
                return self._send(html.encode(), "text/html")
        for site, cfg in OTHER_CMP_SITES.items():
            if host == "www." + site and path == "/":
                src = (f"http://consent.cookiebot.com:{port}/uc.js?leak={int(cfg['leak'])}"
                       if cfg["cmp"] == "cookiebot" else
                       f"http://cdn-cookieyes.com:{port}/client_data/us.js?leak={int(cfg['leak'])}"
                       if cfg["cmp"] == "cookieyes_us" else
                       f"http://cdn-cookieyes.com:{port}/client_data/script.js?leak={int(cfg['leak'])}")
                html = OTHER_PAGE.format(site=site, port=port, cmp_src=src, cmp=cfg["cmp"])
                return self._send(html.encode(), "text/html")
        if host in ("consent.cookiebot.com", "cdn-cookieyes.com"):
            leak = "true" if "leak=1" in qs else "false"
            tpl = (COOKIEBOT_JS if host == "consent.cookiebot.com" else
                   COOKIEYES_US_JS if path.endswith("us.js") else COOKIEYES_JS)
            return self._send((tpl % {"leak": leak}).encode(), "application/javascript")
        if host == "cdn.cookielaw.org":
            params = dict(p.split("=") for p in qs.split("&") if "=" in p)
            js = CMP_JS % {"leak": "true" if params.get("leak") == "1" else "false",
                           "br": "true" if params.get("br") == "1" else "false",
                           "oo": "true" if params.get("oo") == "1" else "false"}
            return self._send(js.encode(), "application/javascript")
        if host in TRACKER_JS:
            return self._send(TRACKER_JS[host].encode(), "application/javascript")
        if path.endswith(".css"):
            return self._send(b"body{font-family:sans-serif}", "text/css")
        # ad pixels set a third-party cookie (needs HTTPS + SameSite=None)
        cookie = None
        if host in ("stats.g.doubleclick.net", "match.adsrvr.org"):
            cookie = "uid=tp123; Path=/; Max-Age=31536000; SameSite=None; Secure"
        # 1x1 gif for logos / pixels
        return self._send(cookie=cookie, ctype="image/gif", body=b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!"
                          b"\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01"
                          b"\x00\x00\x02\x02D\x01\x00;")


class DualServer(ThreadingHTTPServer):
    """Serves HTTP and HTTPS on the same port. Needed because real tracker
    domains (cookielaw.org, doubleclick.net, ...) are on Chrome's HSTS
    preload list, so the browser upgrades them to https on our port."""

    tls: ssl.SSLContext

    def finish_request(self, request, client_address):
        # runs in the per-connection thread, so an idle pre-connected
        # socket never blocks the accept loop
        try:
            request.settimeout(30)
            if request.recv(1, socket.MSG_PEEK) == b"\x16":  # TLS ClientHello
                request = self.tls.wrap_socket(request, server_side=True)
        except Exception:
            return
        self.RequestHandlerClass(request, client_address, self)


def self_signed(dirpath: Path) -> tuple[str, str]:
    crt, key = dirpath / "testbed.crt", dirpath / "testbed.key"
    if not crt.exists():
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                        "-keyout", str(key), "-out", str(crt), "-days", "365",
                        "-subj", "/CN=testbed"], check=True, capture_output=True)
    return str(crt), str(key)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    srv = DualServer(("127.0.0.1", a.port), Handler)
    srv.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    srv.tls.load_cert_chain(*self_signed(Path(__file__).parent))
    print(f"testbed on 127.0.0.1:{a.port} (http+https)")
    srv.serve_forever()
