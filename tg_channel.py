"""Gift channel between the tool and GTA on the PS4.

Tool -> game: one FTP write of the gift value to /data/Velora/tiktok.cmd.
Game -> tool: Velora's Lua writes /data/Velora/tiktok.ack as
"TG1 gta <count> <last value> <beat>".

This console's GoldHEN FTP is enough. ps4debug is not required.
PortKira keeps /data/Velora/spunky.cmd. This channel never writes that file.
"""

from collections import namedtuple
from ftplib import FTP, error_perm
import io
import json
import os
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
ALIVE_SECONDS = 1.0
ACK_CACHE_SECONDS = 0.2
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


def _ftp(host):
    if not host:
        raise ChannelError("Set the PS4 IP first.")
    ftp = FTP()
    ftp.connect(host, FTP_PORT, timeout=8)
    ftp.login("anonymous", "anonymous@")
    return ftp


def _ftp_close(ftp):
    try:
        ftp.quit()
    except Exception:
        try:
            ftp.close()
        except Exception:
            pass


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
    ftp = _ftp(host)
    try:
        running = _names(ftp, "/mnt/sandbox/pfsmnt")
    finally:
        _ftp_close(ftp)
    return any(name.startswith(game_id + "-") for name in running for game_id in GTA_IDS)


def find_pid():
    host = console_host()
    if not host:
        return None
    now = time.monotonic()
    if _cache["host"] == host and now - _cache["at"] < ALIVE_SECONDS:
        return _cache["pid"]
    try:
        pid = GTA_PID if gta_open(host) else None
    except Exception:
        pid = None
    _cache.update(host=host, pid=pid, at=now)
    return pid


def _ftp_read(host, remote):
    ftp = _ftp(host)
    try:
        buf = io.BytesIO()
        try:
            ftp.retrbinary("RETR " + remote, buf.write)
        except error_perm:
            return ""
        return buf.getvalue().decode("latin-1", "replace")
    finally:
        _ftp_close(ftp)


def _ftp_write(host, remote, text):
    ftp = _ftp(host)
    try:
        ftp.storbinary("STOR " + remote, io.BytesIO(text.encode("ascii")))
    finally:
        _ftp_close(ftp)


class Channel:
    """FTP attach to the open GTA session."""

    def __init__(self, pid):
        self.host = console_host()
        if not self.host:
            raise ChannelError("Set the PS4 IP first.")
        self.pid = pid
        self._alive_at = 0.0
        self._alive = True
        self._value = STOCK_VALUE
        self._ack = None
        self._ack_at = 0.0

    def close(self):
        return

    def alive(self):
        now = time.monotonic()
        if now - self._alive_at < ALIVE_SECONDS:
            return self._alive
        self._alive_at = now
        try:
            self._alive = gta_open(self.host)
        except Exception:
            self._alive = False
        return self._alive

    def current(self):
        return self._value

    def ack(self):
        now = time.monotonic()
        if self._ack is not None and now - self._ack_at < ACK_CACHE_SECONDS:
            return self._ack
        try:
            text = _ftp_read(self.host, ACK_REMOTE)
        except Exception:
            return self._ack
        parsed = parse_ack(text.strip())
        self._ack_at = now
        if parsed is not None:
            self._ack = parsed
        return self._ack

    def send_value(self, value):
        if not MARKER <= value <= 0x7FFFFFFF and value != STOCK_VALUE:
            raise ValueError("refusing to write %r" % value)
        _ftp_write(self.host, CMD_REMOTE, "%d\n" % value)
        self._value = value
        return True

    def reset(self):
        return self.send_value(STOCK_VALUE)
