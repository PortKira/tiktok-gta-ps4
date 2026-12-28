"""TikTok LIVE gift listener. Only ConnectEvent, DisconnectEvent and GiftEvent are handled."""

import asyncio
import os
import threading
import time

import gifts

SIGN_HOST = "api.eulerstream.com"
OFFLINE_RETRY = 30
RATE_LIMIT_FLOOR = 60
RATE_LIMIT_DEFAULT = 600
RATE_LIMIT_CAP = 14400
RECONNECT_WAIT = 120
DEFAULT_RETRY = RECONNECT_WAIT
STREAK_TTL = 300.0


class StreakTracker:
    """Turns TikTok gift events into how many gifts to enqueue now.

    Streakable gifts repeat with a growing repeat_count. Each event enqueues only the
    increase since the last event of the same streak, so totals are exact no matter
    whether the streak end event repeats the last count or adds to it.
    """

    def __init__(self, clock=time.monotonic, ttl=STREAK_TTL):
        self._clock = clock
        self._ttl = ttl
        self._seen = {}

    def count(self, user, gift_id, group_id, streakable, repeat_count, repeat_end):
        repeat = max(1, int(repeat_count or 1))
        if not streakable:
            return repeat
        now = self._clock()
        self._prune(now)
        key = (user, gift_id, group_id)
        last = self._seen.get(key, (0, now))[0]
        delta = repeat - last if repeat >= last else repeat
        if repeat_end:
            self._seen.pop(key, None)
        else:
            self._seen[key] = (repeat, now)
        return delta

    def open_streaks(self):
        return len(self._seen)

    def _prune(self, now):
        stale = [key for key, (_count, at) in self._seen.items() if now - at > self._ttl]
        for key in stale:
            del self._seen[key]


def _limit_source(exc):
    """The rate-limit error itself, including one wrapped by another error."""
    seen = set()
    current = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if type(current).__name__ == "SignatureRateLimitError" or "Too many connections" in repr(current):
            return current
        current = current.__cause__ or current.__context__
    return None


def rate_limit_wait(exc, now):
    """Seconds to wait after a sign-server limit. Sooner retries extend the limit.

    The library's retry_after reads RateLimit-Remaining, which is requests left, not a delay.
    RateLimit-Reset is either the unix time the limit lifts, or a small number of seconds.
    A known reset is waited out in full. The cap only stops a bad header from waiting all day.
    """
    reset = None
    try:
        reset = exc.reset_time
    except Exception:
        reset = None
    now_i = int(now)
    if isinstance(reset, int) and not isinstance(reset, bool) and reset > now_i + 30:
        wait = reset - now_i
    elif isinstance(reset, int) and not isinstance(reset, bool) and RATE_LIMIT_FLOOR <= reset <= RATE_LIMIT_CAP:
        wait = reset
    else:
        wait = RATE_LIMIT_DEFAULT
    return max(RATE_LIMIT_FLOOR, min(RATE_LIMIT_CAP, wait))


def classify_error(exc, name, now=None):
    """Return (retry_seconds or None to stop, message)."""
    text = repr(exc)
    kind = type(exc).__name__
    if "DEVICE_BLOCKED" in text:
        return None, "TikTok blocked this PC. Close this window and run START TIKTOK ZOMBIES.bat again."
    if kind == "UserOfflineError" or "UserOffline" in text or "is offline" in text:
        return OFFLINE_RETRY, ("TikTok says @%s is not live. Gifts arrive once the live is public. "
                               "Checking again in %d seconds." % (name, OFFLINE_RETRY))
    limited = _limit_source(exc)
    if limited is not None:
        moment = time.time() if now is None else now
        wait = rate_limit_wait(limited, moment)
        minutes = max(1, int(round(wait / 60.0)))
        when = time.strftime("%I:%M %p", time.localtime(moment + wait)).lstrip("0")
        return wait, ("TikTok is limiting this PC. Leave this window open and do not open the old tool. "
                      "Connecting again in %d minutes, at %s." % (minutes, when))
    return DEFAULT_RETRY, "TikTok live dropped (%s). Connecting again in %d seconds." % (kind, DEFAULT_RETRY)


def _user_of(event):
    user = getattr(event, "user", None)
    if user is None:
        return "", ""
    handle = getattr(user, "unique_id", None) or getattr(user, "nickname", None) or ""
    ident = getattr(user, "id", None) or handle
    return str(ident), str(handle)


def _streakable(gift):
    return getattr(gift, "type", 0) == 1


class GiftListener:
    """Runs the TikTok client in its own thread and reconnects on errors.

    on_gift(gift_key, user, count), on_status(text, level) with level 'good'|'wait'|'bad',
    on_log(text). Callbacks run on the listener thread.
    """

    def __init__(self, username, session, on_gift, on_status, on_log):
        self._username = username
        self._session = session
        self._on_gift = on_gift
        self._on_status = on_status
        self._on_log = on_log
        self._streaks = StreakTracker()
        self._stop = threading.Event()
        self._gate = threading.Lock()
        self._thread = None
        self._loop = None
        self._client = None

    def start(self):
        with self._gate:
            self._stop.clear()
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._run, name="tiktok", daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()
        loop, client = self._loop, self._client
        if loop is not None and client is not None and not loop.is_closed():
            try:
                asyncio.run_coroutine_threadsafe(client.disconnect(), loop)
            except RuntimeError:
                pass

    def handle_gift(self, event):
        gift = getattr(event, "gift", None)
        if gift is None:
            return
        name = (getattr(gift, "name", "") or "").strip()
        user_id, handle = _user_of(event)
        streakable = _streakable(gift)
        repeat_end = bool(getattr(event, "repeat_end", 0))
        match = gifts.from_tiktok(name)
        if match is None:
            if not streakable or repeat_end:
                self._on_log("Gift ignored: %s from @%s." % (name or "unknown", handle or "someone"))
            return
        count = self._streaks.count(user_id, getattr(gift, "id", name), getattr(event, "group_id", 0),
                                    streakable, getattr(event, "repeat_count", 1), repeat_end)
        if count > 0:
            self._on_gift(match.key, handle, count)

    def _run(self):
        stopped = False
        while not self._stop.is_set():
            name = self._username()
            if not name:
                self._on_status("Type your TikTok in the login card, then turn the listener on.", "bad")
                return
            retry = self._attempt(name)
            if retry is None:
                return
            if self._stop.is_set():
                stopped = True
                break
            self._stop.wait(retry)
            if self._stop.is_set():
                stopped = True
                break
        if stopped:
            self._resume_if_turned_back_on()

    def _resume_if_turned_back_on(self):
        """A stop that is cleared before this thread exits still needs a running listener."""
        with self._gate:
            if self._stop.is_set() or self._thread is not threading.current_thread():
                return
            self._thread = threading.Thread(target=self._run, name="tiktok", daemon=True)
            self._thread.start()

    def _attempt(self, name):
        try:
            from TikTokLive import TikTokLiveClient
            from TikTokLive.events import ConnectEvent, DisconnectEvent, GiftEvent
        except Exception as exc:
            self._on_status("TikTok listener did not load: %r" % exc, "bad")
            return None
        client = TikTokLiveClient(unique_id=name)
        self._use_session(client)

        @client.on(ConnectEvent)
        async def on_connect(_event):
            self._on_status("Listening to @" + name + ".", "good")

        @client.on(DisconnectEvent)
        async def on_disconnect(_event):
            self._on_status("Disconnected from @" + name + ".", "wait")

        @client.on(GiftEvent)
        async def on_gift(event):
            try:
                self.handle_gift(event)
            except Exception as exc:
                self._on_log("Gift handling failed (%s)." % type(exc).__name__)

        self._on_status("Connecting to @" + name + ".", "wait")
        loop = asyncio.new_event_loop()
        self._loop, self._client = loop, client
        try:
            asyncio.set_event_loop(loop)
            loop.run_until_complete(client.connect(fetch_live_check=True))
            message = "TikTok live stopped. Connecting again in %d seconds." % RECONNECT_WAIT
            self._on_status(message, "wait")
            self._on_log(message)
            return RECONNECT_WAIT
        except Exception as exc:
            retry, message = classify_error(exc, name)
            self._on_status(message, "bad" if retry is None else "wait")
            self._on_log(message)
            return retry
        finally:
            self._loop, self._client = None, None
            self._close(loop, client)

    def _use_session(self, _client):
        """Join the live as a public viewer.

        Attaching the LIVE Studio host session to this client makes TikTok kill the
        gift socket on that same account's stream. Listening to another live with
        that session can look fine, which is why swapping accounts seemed to work.
        """
        cookies = self._session()
        if cookies.get("sessionid") and cookies.get("tt-target-idc"):
            # Keep Euler aware a Studio login exists on this PC, but do not put the
            # host session on the webcast client.
            os.environ["WHITELIST_AUTHENTICATED_SESSION_ID_HOST"] = SIGN_HOST
        self._on_log("Gift listener is joining as a viewer.")

    @staticmethod
    def _close(loop, client):
        try:
            loop.run_until_complete(client.disconnect(close_client=True))
        except Exception:
            pass
        try:
            loop.close()
        except Exception:
            pass
