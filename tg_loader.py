"""Puts the TikTok gift script on Velora for GTA.

Load uploads Velora.sprx from PortKira, clears every other plugin on the GTA
title, and leaves the other games alone. Velora already runs
/data/Velora/lua/stats.lua. Load adds a small hook to that file and uploads
lua/tiktok.lua. PortKira's spunky.cmd is left alone.
"""

import io
import os
import re
from ftplib import FTP, error_perm

import tg_channel

HERE = os.path.dirname(os.path.abspath(__file__))


def find_portkira():
    """PortKira folder that holds Velora.sprx. No personal path is baked in."""
    desktop = os.path.join(os.path.expanduser("~"), "Desktop")
    guesses = [
        os.environ.get("PORTKIRA") or "",
        os.path.join(HERE, "PortKira 14.05 Tool - Release"),
        os.path.join(os.path.dirname(HERE), "PortKira 14.05 Tool - Release"),
        os.path.join(desktop, "PortKira 14.05 Tool - Release"),
    ]
    for path in guesses:
        if path and os.path.isfile(os.path.join(path, "plugins", "gtav", "Velora.sprx")):
            return path
    return os.path.join(desktop, "PortKira 14.05 Tool - Release")


PORTKIRA = find_portkira()
VELORA = os.path.join(PORTKIRA, "plugins", "gtav", "Velora.sprx")
STOCK_STATS = os.path.join(PORTKIRA, "plugins", "gtav", "Velora", "lua", "stats.lua")
STOCK_NATIVES = os.path.join(PORTKIRA, "plugins", "gtav", "Velora", "lua", "natives.lua")
HOOK = os.path.join(HERE, "lua", "stats_hook.lua")
SCRIPT = os.path.join(HERE, "lua", "tiktok.lua")
STATS_REMOTE = "/data/Velora/lua/stats.lua"
STATS_BACKUP = "/data/Velora/lua/stats.lua.tiktokbak"
SCRIPT_REMOTE = "/data/Velora/lua/tiktok.lua"
RELOAD_REMOTE = "/data/Velora/spunky.reload"
CMD_REMOTE = "/data/Velora/tiktok.cmd"
ACK_REMOTE = "/data/Velora/tiktok.ack"
STATE_REMOTE = "/data/Velora/tiktok.state"
VELORA_REMOTE = "/data/GoldHEN/plugins/Velora.sprx"
NATIVES_REMOTE = "/data/Velora/lua/natives.lua"
INI_REMOTE = "/data/GoldHEN/plugins.ini"
INI_BACKUP = "/data/GoldHEN/plugins.ini.toolbak"
CONFIG_REMOTE = "/data/GoldHEN/config.ini"
GTA_IDS = ("CUSA00419", "CUSA00411", "CUSA00880", "CUSA01436")
HOOK_MARK = "-- TIKTOK GTA HOOK"
LOADER_OFF = re.compile(r"(?im)^(\s*PluginLoader_Enabled\s*=\s*)0(\s*)$")


def _ftp(host):
    if not host:
        raise RuntimeError("Set the PS4 IP first.")
    ftp = FTP()
    ftp.connect(host, 2121, timeout=15)
    ftp.login("anonymous", "anonymous@")
    return ftp


def _close(ftp):
    try:
        ftp.quit()
    except Exception:
        ftp.close()


def _names(ftp, path):
    try:
        lines = ftp.nlst(path)
    except error_perm:
        return set()
    names = set()
    for line in lines:
        line = line.strip().replace("\\", "/")
        if line not in ("", ".", ".."):
            names.add(line.rsplit("/", 1)[-1].lower())
    return names


def _mkdirs(ftp, folder):
    path = ""
    for part in [p for p in folder.split("/") if p]:
        path += "/" + part
        try:
            ftp.mkd(path)
        except error_perm:
            pass


def _upload(ftp, remote, data):
    _mkdirs(ftp, remote.rsplit("/", 1)[0])
    try:
        ftp.delete(remote)
    except error_perm:
        pass
    ftp.storbinary("STOR " + remote, io.BytesIO(data))


def _download(ftp, remote):
    buf = io.BytesIO()
    try:
        ftp.retrbinary("RETR " + remote, buf.write)
    except error_perm:
        return b""
    return buf.getvalue()


def _title(ftp, current):
    running = _names(ftp, "/mnt/sandbox/pfsmnt")
    for game_id in GTA_IDS:
        if any(name.startswith(game_id.lower() + "-") for name in running):
            return game_id
    for game_id in GTA_IDS:
        if "[" + game_id.lower() + "]" in current.lower():
            return game_id
    return GTA_IDS[0]


def _ini_text(ftp):
    return _download(ftp, INI_REMOTE).decode("utf-8", "replace")


def _section_plugins(text, title):
    plugins = []
    inside = False
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.strip()
        if line.startswith("["):
            inside = line.lower() == "[" + title.lower() + "]"
            continue
        if inside and line:
            plugins.append(line)
    return plugins


def rewrite_ini(current, title, plugin_lines):
    """Drop every plugin line for this title. Other games stay. Add the new lines after that."""
    nl = "\r\n" if "\r\n" in current or "\n" not in current else "\n"
    kept = []
    skipping = False
    for raw in current.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("["):
            skipping = line.lower() == "[" + title.lower() + "]"
            if skipping:
                continue
        elif skipping:
            continue
        kept.append(line)
    if plugin_lines:
        kept.append("[" + title + "]")
        kept.extend(plugin_lines)
    return nl.join(kept) + nl


def _rewrite_title(ftp, title, plugin_lines):
    current = _ini_text(ftp)
    if current:
        ftp.storbinary("STOR " + INI_BACKUP, io.BytesIO(current.encode("utf-8")))
    ftp.storbinary("STOR " + INI_REMOTE, io.BytesIO(rewrite_ini(current, title, plugin_lines).encode("utf-8")))
    return _ini_text(ftp)


def _ensure_plugin_loader(ftp):
    current = _download(ftp, CONFIG_REMOTE).decode("utf-8", "replace")
    if not current or not LOADER_OFF.search(current):
        return ""
    try:
        ftp.storbinary("STOR " + CONFIG_REMOTE + ".portkira-bak", io.BytesIO(current.encode("utf-8")))
    except error_perm:
        pass
    ftp.storbinary("STOR " + CONFIG_REMOTE, io.BytesIO(LOADER_OFF.sub(r"\g<1>1\g<2>", current).encode("utf-8")))
    return " GoldHEN's plugin loader was off, so it was turned on."


def _signed(path, label):
    if not os.path.isfile(path):
        raise RuntimeError("%s was not found in the PortKira folder." % label)
    with open(path, "rb") as handle:
        payload = handle.read()
    if payload[:4] == b"\x7fELF":
        raise RuntimeError("%s is the unwrapped copy, not the signed plugin. It was not sent." % label)
    return payload


def _hook_text():
    with open(HOOK, "r", encoding="utf-8") as handle:
        return handle.read().replace("\r\n", "\n")


def _script_text():
    with open(SCRIPT, "r", encoding="utf-8") as handle:
        return handle.read().replace("\r\n", "\n")


def patch_stats(source, hook=None, script=None):
    """Return stats.lua with one gift hook and the gift script appended.

    Velora's stats script is what already runs. The gift code is appended so it
    does not depend on dofile, which the stats script never uses.
    """
    hook = _hook_text() if hook is None else hook
    script = _script_text() if script is None else script
    text = source.replace("\r\n", "\n").replace("\r", "\n")
    if HOOK_MARK in text:
        text = text[:text.index(HOOK_MARK)]
    text = text.rstrip() + "\n"
    hook = hook.strip() + "\n"
    if not hook.startswith(HOOK_MARK):
        hook = HOOK_MARK + "\n" + hook
    return text + "\n" + hook + "\n" + script.strip() + "\n"


def _stats_source(ftp):
    raw = _download(ftp, STATS_REMOTE)
    if raw:
        return raw.decode("utf-8", "replace")
    if not os.path.isfile(STOCK_STATS):
        raise RuntimeError("Velora stats.lua is missing on the console and in PortKira.")
    with open(STOCK_STATS, "r", encoding="utf-8", errors="replace") as handle:
        return handle.read()


def _point_velora(ftp, title):
    """Upload PortKira's Velora and make it the only plugin for this GTA title."""
    _upload(ftp, VELORA_REMOTE, _signed(VELORA, "Velora.sprx"))
    if not _download(ftp, NATIVES_REMOTE) and os.path.isfile(STOCK_NATIVES):
        with open(STOCK_NATIVES, "rb") as handle:
            _upload(ftp, NATIVES_REMOTE, handle.read())
    text = _rewrite_title(ftp, title, [VELORA_REMOTE])
    if _section_plugins(text, title) != [VELORA_REMOTE]:
        raise RuntimeError("plugins.ini did not keep only Velora for %s." % title)


def load():
    """Upload the gift script. Returns (ok, log text)."""
    try:
        host = tg_channel.console_host()
        if not os.path.isfile(SCRIPT):
            raise RuntimeError("lua/tiktok.lua is missing.")
        with open(SCRIPT, "r", encoding="utf-8") as handle:
            script = handle.read()
        if "function TikTokGift" not in script:
            raise RuntimeError("tiktok.lua has no TikTokGift.")
        ftp = _ftp(host)
        try:
            title = _title(ftp, _ini_text(ftp))
            source = _stats_source(ftp)
            if HOOK_MARK not in source.replace("\r\n", "\n").replace("\r", "\n"):
                backup = _download(ftp, STATS_BACKUP)
                if not backup:
                    _upload(ftp, STATS_BACKUP, source.encode("utf-8"))
            patched = patch_stats(source)
            if "function TikTokGift" not in patched:
                raise RuntimeError("The gift script was not added to Velora stats.lua.")
            _upload(ftp, STATS_REMOTE, patched.encode("utf-8"))
            written = _download(ftp, STATS_REMOTE).decode("utf-8", "replace")
            if "function TikTokGift" not in written:
                raise RuntimeError("The console stats.lua did not keep the gift script.")
            _upload(ftp, SCRIPT_REMOTE, script.encode("utf-8"))
            _upload(ftp, CMD_REMOTE, b"0!\n")
            if not _download(ftp, ACK_REMOTE):
                _upload(ftp, ACK_REMOTE, b"TG1 gta 0 0 0\n")
            _point_velora(ftp, title)
            note = _ensure_plugin_loader(ftp)
            _upload(ftp, RELOAD_REMOTE, b"1\n")
        finally:
            _close(ftp)
    except Exception as exc:
        return False, str(exc)
    return True, ("Velora is on the PS4 for %s, and the other GTA plugins were removed. "
                  "Close GTA and start it again.%s" % (title, note))


def unload():
    """Restore Velora's stats script and remove the gift files. Velora stays."""
    try:
        host = tg_channel.console_host()
        ftp = _ftp(host)
        try:
            backup = _download(ftp, STATS_BACKUP)
            if backup:
                _upload(ftp, STATS_REMOTE, backup)
            else:
                source = _download(ftp, STATS_REMOTE).decode("utf-8", "replace")
                text = source.replace("\r\n", "\n").replace("\r", "\n")
                if HOOK_MARK in text:
                    _upload(ftp, STATS_REMOTE, text[:text.index(HOOK_MARK)].encode("utf-8"))
            for remote in (SCRIPT_REMOTE, CMD_REMOTE, ACK_REMOTE, STATE_REMOTE):
                try:
                    ftp.delete(remote)
                except error_perm:
                    pass
            _upload(ftp, RELOAD_REMOTE, b"1\n")
            title = _title(ftp, _ini_text(ftp))
        finally:
            _close(ftp)
    except Exception as exc:
        return False, str(exc)
    return True, "Gift script is off. Velora stays loaded for %s." % title


def status():
    host = tg_channel.console_host()
    if not host:
        return False, "Set the PS4 IP first."
    ftp = None
    try:
        ftp = _ftp(host)
        have = "yes" if "tiktok.lua" in _names(ftp, "/data/Velora/lua") else "no"
        return True, "PS4 %s. Gift script on console: %s." % (host, have)
    except Exception as exc:
        return False, str(exc)
    finally:
        if ftp is not None:
            _close(ftp)
