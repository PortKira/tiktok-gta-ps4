"""Gift channel between the tool and GTA on the PS4.

Tool -> game: one FTP write of "<value>!" to /data/Velora/tiktok.cmd.
Game -> tool: Velora's Lua writes /data/Velora/tiktok.ack as
"TG1 gta <count> <last value> <beat>" only at startup and after each command.

One FTP connection is reused, and the ack is read only while a command waits.

This console's GoldHEN FTP is enough. ps4debug is not required.
PortKira keeps /data/Velora/spunky.cmd. This channel never writes that file.
"""

from collections import namedtuple
from ftplib import FTP, error_perm
import io
import json
import os
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE = os.path.join(HERE, "settings.json")
CMD_REMOTE = "/data/Velora/tiktok.cmd"
ACK_REMOTE = "/data/Velora/tiktok.ack"
STOCK_VALUE = 0
MARKER = 0x40000000
CODE_BITS = 6
CODE_MASK = (1 << CODE_BITS) - 1
SEQ_LIMIT = (0x7FFFFFFF - MARKER) >> CODE_BITS

FTP_PORT = 2121
ALIVE_SECONDS = 5.0
ACK_CACHE_SECONDS = 1.5
PING_CODE = 63
GTA_IDS = ("cusa00419", "cusa00411", "cusa00880", "cusa01436")
GTA_PID = 419

_cache = {"host": "", "pid": None, "at": 0.0}


def encode(seq, code):
    if not 1 <= code <= CODE_MASK:
        raise ValueError("gift code must be 1..%d" % CODE_MASK)
    return MARKER | ((seq % SEQ_LIMIT) << CODE_BITS) | code


def decode(value):
    if value < MARKER:
        return None
    return (value - MARKER) >> CODE_BITS, value & CODE_MASK


Ack = namedtuple("Ack", "mode count value beat")


def parse_ack(text):
    """'TG1 <mode> <count> <value> [<beat>]' -> Ack, else None."""
    if not text:
        return None
    parts = text.split()
    if len(parts) not in (4, 5) or parts[0] != "TG1":
        return None
    try:
        numbers = [int(part) for part in parts[2:]]
    except ValueError:
        return None
    beat = numbers[2] if len(numbers) == 3 else None
    return Ack(parts[1], numbers[0], numbers[1], beat)


def console_host(path=SETTINGS_FILE):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    return str(data.get("ps4_ip") or "").strip()


class ChannelError(RuntimeError):
    pass


_link = {"host": "", "ftp": None}
_link_lock = threading.Lock()


def _ftp(host):
    if not host:
        raise ChannelError("Set the PS4 IP first.")
    ftp = FTP()
    try:
        ftp.connect(host, FTP_PORT, timeout=8)
        ftp.login("anonymous", "anonymous@")
    except Exception:
        ftp.close()
        raise
    return ftp


def _ftp_close(ftp):
    try:
        ftp.quit()
    except Exception:
        try:
            ftp.close()
        except Exception:
            pass


def _drop_link():
    ftp, _link["ftp"] = _link["ftp"], None
    _link["host"] = ""
    if ftp is not None:
        _ftp_close(ftp)


def close_link():
    with _link_lock:
        _drop_link()


def _with_link(host, action):
    """Run action on the shared FTP connection, reconnecting once if it went stale."""
    if not host:
        raise ChannelError("Set the PS4 IP first.")
    with _link_lock:
        if _link["host"] != host:
            _drop_link()
        reused = _link["ftp"] is not None
        for attempt in (0, 1):
            if _link["ftp"] is None:
                _link["ftp"] = _ftp(host)
                _link["host"] = host
            try:
                return action(_link["ftp"])
            except error_perm:
                raise
            except Exception:
                _drop_link()
                if attempt or not reused:
                    raise


def _names(ftp, path):
    try:
        lines = ftp.nlst(path)
    except error_perm:
        return []
    names = []
    for line in lines:
        line = line.strip().replace("\\", "/")
        if line not in ("", ".", ".."):
            names.append(line.rsplit("/", 1)[-1].lower())
    return names


def gta_open(host):
    """True when a GTA sandbox is mounted."""
    running = _with_link(host, lambda ftp: _names(ftp, "/mnt/sandbox/pfsmnt"))
    return any(name.startswith(game_id + "-") for name in running for game_id in GTA_IDS)


def _cached_pid(host):
    now = time.monotonic()
    if _cache["host"] == host and now - _cache["at"] < ALIVE_SECONDS:
        return _cache["pid"]
    try:
        pid = GTA_PID if gta_open(host) else None
    except Exception:
        # One failed check should not end a live session.
        misses = _cache.get("misses", 0) + 1 if _cache["host"] == host else 1
        if misses < 3 and _cache["host"] == host and _cache["pid"]:
            _cache.update(at=now, misses=misses)
            return _cache["pid"]
        pid = None
    _cache.update(host=host, pid=pid, at=now, misses=0)
    return pid


def find_pid():
    host = console_host()
    if not host:
        return None
    return _cached_pid(host)


def _ftp_read(host, remote):
    def action(ftp):
        buf = io.BytesIO()
        try:
            ftp.retrbinary("RETR " + remote, buf.write)
        except error_perm:
            return ""
        return buf.getvalue().decode("latin-1", "replace")
    return _with_link(host, action)


def _ftp_write(host, remote, text):
    data = text.encode("ascii")
    _with_link(host, lambda ftp: ftp.storbinary("STOR " + remote, io.BytesIO(data)))


class Channel:
    """FTP attach to the open GTA session."""

    def __init__(self, pid):
        self.host = console_host()
        if not self.host:
            raise ChannelError("Set the PS4 IP first.")
        self.pid = pid
        self._value = STOCK_VALUE
        self._ack = None
        self._ack_at = 0.0

    def close(self):
        close_link()

    def alive(self):
        return _cached_pid(self.host) == self.pid

    def current(self):
        return self._value

    def ack(self):
        now = time.monotonic()
        if self._ack_at and now - self._ack_at < ACK_CACHE_SECONDS:
            return self._ack
        self._ack_at = now
        try:
            text = _ftp_read(self.host, ACK_REMOTE)
        except Exception:
            return self._ack
        parsed = parse_ack(text.strip())
        if parsed is not None:
            self._ack = parsed
        return self._ack

    def send_value(self, value):
        if not MARKER <= value <= 0x7FFFFFFF and value != STOCK_VALUE:
            raise ValueError("refusing to write %r" % value)
        _ftp_write(self.host, CMD_REMOTE, "%d!\n" % value)
        self._value = value
        self._ack_at = time.monotonic()
        return True

    def reset(self):
        return self.send_value(STOCK_VALUE)
