"""TikTok Studio browser-source overlay. Serves overlay.html and live state from memory.

LIVE Studio rejects localhost, raw IPs, and URLs with a port. The Studio link is therefore
http://overlay.tiktokgta.local with no port. That name is mapped to this PC, and the
overlay is served on port 80. Public tunnels are not used: free tunnel links die, throttle,
or return 502, which is why Studio showed a blank source.

Gift icons are baked into the HTML as data URLs. TikTok's browser source often fails to
load separate /icons requests, which left the menu text up and images blank.
"""

import base64
import json
import os
import re
import subprocess
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import gifts

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(HERE, "overlay.html")
ICON_DIR = os.path.join(HERE, "icons")
URL_FILE = os.path.join(HERE, "overlay_url.txt")
PID_FILE = os.path.join(HERE, "overlay_tunnel.pid")
TUNNEL_LOG = os.path.join(HERE, "tunnel_log.txt")
SSH_LOG = os.path.join(HERE, "ssh_tunnel_log.txt")
SSH_KNOWN_HOSTS = os.path.join(HERE, "ssh_known_hosts")
CLOUDFLARED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cloudflared.exe")
HOST = "127.0.0.1"
PORT = 80
STUDIO_HOST = "overlay.tiktokgta.local"
HOSTS_FILE = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "drivers", "etc", "hosts")
FLASH_SECONDS = 4.0
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
SSH_URL_RE = re.compile(r"https://[a-z0-9.-]+\.lhr\.life")


def _find_icons():
    """{gift key: file name} for every gift with icons\\<key>.png or .webp (png wins)."""
    found = {}
    for gift in gifts.GIFTS:
        for ext in (".png", ".webp"):
            if os.path.isfile(os.path.join(ICON_DIR, gift.key + ext)):
                found[gift.key] = gift.key + ext
                break
    return found


ICONS = _find_icons()

_source = None
_page_bytes = None
_page_stamp = None


def overlay_state(snapshot, mode):
    """Shape a dispatcher snapshot for the page. Pure; mode may be None."""
    timers = snapshot.get("timers") or {}
    queue = snapshot.get("queue") or {}
    rows = []
    if mode is not None:
        listed = [(effect.key, effect.label, effect.effect, effect.seconds) for effect in mode.effects]
    else:
        listed = [(gift.key, gift.label, "", 0) for gift in gifts.GIFTS]
    for key, label, effect, seconds in listed:
        rows.append({
            "key": key,
            "label": label.upper(),
            "effect": effect,
            "timed": seconds > 0,
            "queued": int(queue.get(key, 0)),
            "remaining": round(max(0.0, timers.get(key, 0.0)), 2),
            "icon": key if key in ICONS else "",
        })
    return {
        "title": (mode.name if mode else "TikTok GTA").upper(),
        "live": snapshot.get("state") == "READY",
        "rows": rows,
        "active": _active(rows, snapshot.get("last_delivered")),
    }


def _icon_data_url(name):
    path = os.path.join(ICON_DIR, name)
    with open(path, "rb") as handle:
        raw = handle.read()
    kind = "image/webp" if name.endswith(".webp") else "image/png"
    return "data:%s;base64,%s" % (kind, base64.b64encode(raw).decode("ascii"))


def _page():
    """HTML with gift icons inlined so Studio does not need extra image requests."""
    global _page_bytes, _page_stamp
    stamp = (os.path.getmtime(PAGE),) + tuple(os.path.getmtime(os.path.join(ICON_DIR, name)) for name in ICONS.values())
    if _page_bytes is not None and _page_stamp == stamp:
        return _page_bytes
    with open(PAGE, "rb") as handle:
        html = handle.read().decode("utf-8")
    icons = {key: _icon_data_url(name) for key, name in ICONS.items()}
    rows = overlay_state({}, None)["rows"]
    blob = "window.TZ_ICONS = %s;\n    window.TZ_ROWS = %s;" % (
        json.dumps(icons, separators=(",", ":")), json.dumps(rows, separators=(",", ":")))
    if "/* TZ_ICONS */" not in html:
        raise RuntimeError("overlay.html is missing the TZ_ICONS marker")
    html = html.replace("/* TZ_ICONS */", blob, 1)
    _page_bytes = html.encode("utf-8")
    _page_stamp = stamp
    return _page_bytes


def _active(rows, last):
    running = [row for row in rows if row["remaining"] > 0]
    if running:
        top = max(running, key=lambda row: row["remaining"])
        return {"key": top["key"], "label": top["label"], "effect": top["effect"],
                "remaining": top["remaining"]}
    if last and last.get("age", FLASH_SECONDS) < FLASH_SECONDS:
        for row in rows:
            if row["key"] == last.get("gift"):
                return {"key": row["key"], "label": row["label"], "effect": row["effect"], "remaining": 0}
    return None


def set_source(fn):
    """fn() -> overlay_state dict. Called on server threads, so it must be thread-safe."""
    global _source
    _source = fn


def _current():
    if _source is None:
        return overlay_state({}, None)
    return _source()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def _send(self, code, body, content_type):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/status":
            try:
                body = json.dumps(_current()).encode("utf-8")
            except Exception:
                body = json.dumps(overlay_state({}, None)).encode("utf-8")
            self._send(200, body, "application/json")
        elif path.startswith("/icons/"):
            self._icon(path[len("/icons/"):])
        elif path in ("/", "/index.html"):
            self._send(200, _page(), "text/html; charset=utf-8")
        else:
            self._send(404, b"", "text/plain")

    def _icon(self, name):
        if name not in ICONS.values():
            self._send(404, b"", "text/plain")
            return
        kind = "image/webp" if name.endswith(".webp") else "image/png"
        with open(os.path.join(ICON_DIR, name), "rb") as handle:
            self._send(200, handle.read(), kind)


def studio_url():
    """Link LIVE Studio will accept: a hostname, no localhost, no port."""
    return "http://%s/" % STUDIO_HOST


def ensure_local_name(path=HOSTS_FILE):
    """Point STUDIO_HOST at this PC. Returns (ok, note)."""
    line = "127.0.0.1 %s" % STUDIO_HOST
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError as exc:
        return False, "Could not read the hosts file (%s)." % exc
    if STUDIO_HOST in text:
        return True, "Studio name is already mapped."
    try:
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            if text and not text.endswith("\n"):
                handle.write("\n")
            handle.write(line + "\n")
    except OSError as exc:
        return False, "Could not map %s. Open START TIKTOK GTA PS4.bat as admin. (%s)" % (STUDIO_HOST, exc)
    try:
        subprocess.run(["ipconfig", "/flushdns"], capture_output=True, creationflags=NO_WINDOW)
    except OSError:
        pass
    return True, "Mapped %s to this PC." % STUDIO_HOST


def start():
    """Serve the overlay on port 80. Returns the port, or None when it is taken."""
    try:
        server = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError:
        return None
    threading.Thread(target=server.serve_forever, name="overlay", daemon=True).start()
    return PORT


def _url_up(url):
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/status?t=1", timeout=2) as resp:
            return resp.status == 200
    except Exception:
        return False


def _read(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def saved_url():
    url = _read(URL_FILE)
    return url if url.startswith("https://") else ""


def start_public():
    """Return a public https link to the overlay, or '' when no tunnel could be made.

    localhost.run (*.lhr.life) is tried first. TikTok LIVE Studio rejects many
    trycloudflare.com quick-tunnel links with "Enter correct URL".
    """
    url = saved_url()
    if url and ".trycloudflare.com" not in url and _url_up(url):
        return url
    return _start_ssh_tunnel() or _start_cloudflare()


def _remember(url, pid):
    with open(URL_FILE, "w", encoding="utf-8") as handle:
        handle.write(url)
    with open(PID_FILE, "w", encoding="utf-8") as handle:
        handle.write(str(pid))


def _wait_for_url(log_path, pattern, proc, deadline):
    while time.time() < deadline:
        text = _read(log_path)
        found = pattern.search(text)
        if found:
            return found.group(0)
        # Cloudflare quick tunnels often 429; fail fast so localhost.run can take over.
        if "status 429" in text or "Tunnelstore request failed" in text:
            if proc.poll() is None:
                proc.kill()
            return ""
        if proc.poll() is not None:
            return ""
        time.sleep(0.3)
    return ""


def _launch(args, log_path, pattern, wait):
    try:
        log_handle = open(log_path, "w", encoding="utf-8")
        proc = subprocess.Popen(args, stdout=log_handle, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
    except OSError:
        return ""
    url = _wait_for_url(log_path, pattern, proc, time.time() + wait)
    if not url:
        if proc.poll() is None:
            proc.kill()
        return ""
    _remember(url, proc.pid)
    return url


def _start_cloudflare():
    if not os.path.isfile(CLOUDFLARED):
        return ""
    args = [CLOUDFLARED, "tunnel", "--url", "http://%s:%d" % (HOST, PORT), "--no-autoupdate"]
    return _launch(args, TUNNEL_LOG, URL_RE, 40)


def _start_ssh_tunnel():
    args = ["ssh", "-T", "-o", "StrictHostKeyChecking=accept-new",
            "-o", "UserKnownHostsFile=" + SSH_KNOWN_HOSTS, "-o", "ServerAliveInterval=20",
            "-R", "80:%s:%d" % (HOST, PORT), "nokey@localhost.run"]
    return _launch(args, SSH_LOG, SSH_URL_RE, 25)
