"""TikTok username and saved login cookies. Cookie values are never printed or logged."""

import os
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
USER_FILE = os.path.join(HERE, "tiktok_user.txt")
SESSION_FILE = os.path.join(HERE, "tiktok_session.txt")
STUDIO_SCRIPT = os.path.join(HERE, "studio_login.js")
STUDIO_ROOT = r"C:\Program Files\TikTok LIVE Studio"


def _lines(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return [line.strip() for line in handle]
    except OSError:
        return []


def clean_username(text):
    """TikTok handle with the @ and any profile link removed."""
    text = (text or "").strip()
    if "tiktok.com/" in text.lower():
        path = text.split("?")[0]
        if "@" in path:
            text = path.split("@", 1)[1].split("/")[0]
        else:
            text = path.rstrip("/").split("/")[-1]
    text = text.strip().lstrip("@").strip()
    if text:
        text = text.split()[0].lstrip("@")
    return text


def username(path=USER_FILE):
    for line in _lines(path):
        line = clean_username(line)
        if line and not line.startswith("#"):
            return line
    return ""


def save_username(text, path=USER_FILE):
    """Remember the handle. Returns the cleaned name."""
    name = clean_username(text)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        if name:
            handle.write(name + "\n")
    return name


def session(path=SESSION_FILE):
    found = {}
    for line in _lines(path):
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if value.strip():
            found[key.strip().lower()] = value.strip()
    return found


def status(path=SESSION_FILE):
    """(text, level) describing the saved login."""
    cookies = session(path)
    if cookies.get("sessionid") and cookies.get("tt-target-idc"):
        return "Saved on this PC.", "good"
    if cookies.get("sessionid"):
        return "Saved on this PC. Data center cookie is missing.", "wait"
    return "Not saved. Stay logged into TikTok LIVE Studio, then press Find login again.", "bad"


def _studio_paths():
    try:
        names = os.listdir(STUDIO_ROOT)
    except OSError:
        return "", ""
    for name in sorted(names, reverse=True):
        exe = os.path.join(STUDIO_ROOT, name, "TikTok LIVE Studio.exe")
        bundle = os.path.join(STUDIO_ROOT, name, "resources", "app", "electron", "main-bundle.js")
        if os.path.isfile(exe) and os.path.isfile(bundle):
            return exe, bundle
    return "", ""


def refresh_from_studio():
    """Ask TikTok LIVE Studio's own cipher to unlock its saved login into tiktok_session.txt.

    Returns (text, level). The script prints only flags, never cookie values.
    """
    exe, bundle = _studio_paths()
    if not exe or not os.path.isfile(STUDIO_SCRIPT):
        return status()
    env = os.environ.copy()
    env["ELECTRON_RUN_AS_NODE"] = "1"
    env["STUDIO_BUNDLE"] = bundle
    try:
        proc = subprocess.run([exe, STUDIO_SCRIPT], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=env, timeout=30,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
    except (OSError, subprocess.TimeoutExpired) as exc:
        text, level = status()
        return text + " (Studio reader failed: %s)" % type(exc).__name__, level
    if "wrote 1" not in (proc.stdout or ""):
        text, level = status()
        for line in (proc.stdout or "").splitlines():
            if line.startswith("fail "):
                return text + " (Studio: %s)" % line[5:].strip(), level
        return text, level
    return status()
