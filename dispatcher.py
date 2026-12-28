"""Moves gifts from the in-memory queue into the live match, one at a time.

Only this module (through tg_channel) writes gifts to the game. The queue lives in memory
only, so nothing can leak into a later session.
"""

from collections import deque, namedtuple
import threading
import time

import gifts
import tg_channel

NO_GAME = "NO_GAME"
LOBBY = "LOBBY"
WRONG_MODE = "WRONG_MODE"
READY = "READY"
PAUSED = "PAUSED"
LIVE_STATES = (WRONG_MODE, READY, PAUSED)
WRONG_MAP = "wrongmap"

QUEUE_CAP = 300
ACK_WARN_SECONDS = 15.0
TICK_SECONDS = 0.1
PID_SCAN_SECONDS = 5.0
ATTACH_RETRY_SECONDS = 5.0
ACK_POLL_SECONDS = 1.5
ERROR_BACKOFF_SECONDS = 1.0
ERROR_REPEAT_SECONDS = 10.0

Item = namedtuple("Item", "gift source user received_at")
Pending = namedtuple("Pending", "item value sent_at")


def gift_label(key):
    gift = gifts.BY_KEY.get(key)
    return gift.label if gift else key


def describe(item):
    if item.source == "test":
        return gift_label(item.gift) + " (test)"
    return gift_label(item.gift) + " from @" + (item.user or "someone")


class Dispatcher:
    def __init__(self, channel_factory=tg_channel.Channel, find_pid=tg_channel.find_pid,
                 clock=time.monotonic):
        self._channel_factory = channel_factory
        self._find_pid = find_pid
        self._clock = clock
        self._lock = threading.RLock()
        self._listeners = []

        self._queue = deque()
        self._pending = None
        self._timers = {}
        self._delivered = 0
        self._last_delivered = None
        self._mode = None
        self._state = NO_GAME
        self._seen_mode = None
        self._attach_error = ""

        self._channel = None
        self._closed = False
        self._pid = None
        self._next_scan = 0.0
        self._next_ack = 0.0
        self._retry_at = 0.0
        self._last_ack = None
        self._ping = None
        self._ping_at = 0.0
        self._confirmed = False
        self._rehandshake = False
        self._seq = int(time.time()) % tg_channel.SEQ_LIMIT
        self._warned = False
        self._last_error = ("", 0.0)

        self._stop = threading.Event()
        self._thread = None

    # ---- public API (any thread) ----

    def add_listener(self, fn):
        """fn(kind, data): kind is 'log' (str), 'delivered' (Item) or 'state' (str)."""
        self._listeners.append(fn)

    def set_mode(self, mode):
        """mode needs .mode_id, .name, .max_seconds and .seconds_for(key); None clears it."""
        with self._lock:
            self._mode = mode
            self._rehandshake = True

    @property
    def state(self):
        with self._lock:
            return self._state

    def enqueue(self, gift_key, source="test", user="", count=1):
        """Append count gifts in order. Returns how many were accepted; never drops queued ones."""
        if gift_key not in gifts.BY_KEY:
            raise ValueError("unknown gift %r" % gift_key)
        if count < 1:
            return 0
        now = self._clock()
        with self._lock:
            room = QUEUE_CAP - len(self._queue)
            accepted = max(0, min(count, room))
            for _ in range(accepted):
                self._queue.append(Item(gift_key, source, user, now))
        item = Item(gift_key, source, user, now)
        if accepted:
            suffix = " x%d" % accepted if accepted > 1 else ""
            self._log("Queued " + describe(item) + suffix + ".")
        if accepted < count:
            self._log("Queue is full (%d). Refused %d %s." % (QUEUE_CAP, count - accepted, describe(item)))
        return accepted

    def clear_queue(self):
        with self._lock:
            dropped = len(self._queue)
            self._queue.clear()
        self._log("Cleared %d queued gifts." % dropped)
        return dropped

    def snapshot(self):
        now = self._clock()
        with self._lock:
            counts = {gift.key: 0 for gift in gifts.GIFTS}
            for item in self._queue:
                counts[item.gift] = counts.get(item.gift, 0) + 1
            pending = None
            if self._pending is not None:
                item = self._pending.item
                pending = {"gift": item.gift, "user": item.user, "source": item.source,
                           "age": now - self._pending.sent_at}
            timers = {key: until - now for key, until in self._timers.items() if until > now}
            last = None
            if self._last_delivered is not None:
                last = {"gift": self._last_delivered[0], "age": now - self._last_delivered[1]}
            mode = self._mode
            return {
                "state": self._state,
                "mode_id": mode.mode_id if mode else None,
                "mode_name": mode.name if mode else None,
                "seen_mode": self._seen_mode,
                "attach_error": self._attach_error,
                "queue": counts,
                "queued": len(self._queue),
                "pending": pending,
                "timers": timers,
                "delivered": self._delivered,
                "last_delivered": last,
            }

    def start(self):
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="dispatcher", daemon=True)
        self._thread.start()

    def stop(self, timeout=2.0):
        """Stop the loop. Clears the gift file if a game is attached and nothing is pending."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None
        else:
            self._shutdown()

    # ---- worker ----

    def _run(self):
        while not self._stop.is_set():
            self.tick()
            self._stop.wait(TICK_SECONDS)
        self._shutdown()

    def tick(self):
        """One pass of the loop. Never raises."""
        now = self._clock()
        if now < self._retry_at:
            return
        try:
            self._step(now)
        except Exception as exc:
            self._channel_error(exc, now)

    def _step(self, now):
        self._ensure_channel(now)
        if self._channel is not None:
            self._handshake(now)
            self._poll(now)
        state = self._evaluate(self._last_ack)
        self._transition(state)
        if state == READY:
            self._progress(self._last_ack, now)
        self._prune_timers(now)

    def _handshake(self, now):
        """Ask the gift script once whether it is running. No heartbeat follows."""
        with self._lock:
            mode = self._mode
            if self._rehandshake and self._pending is None:
                self._rehandshake = False
                self._confirmed = False
                self._ping = None
        if self._confirmed or mode is None or self._ping is not None:
            return
        value = self._next_code_value(tg_channel.PING_CODE, self._last_ack)
        if not self._channel.send_value(value):
            raise RuntimeError("write to the game failed")
        self._ping = value
        self._ping_at = now
        self._next_ack = now + ACK_POLL_SECONDS

    def _poll(self, now):
        with self._lock:
            waiting = self._pending is not None
        if not waiting and (self._confirmed or self._ping is None):
            return
        if now < self._next_ack:
            return
        slow = not waiting and now - self._ping_at > ACK_WARN_SECONDS
        self._next_ack = now + (PID_SCAN_SECONDS if slow else ACK_POLL_SECONDS)
        ack = self._channel.ack()
        if ack is None:
            return
        self._last_ack = ack
        if not self._confirmed and self._ping is not None and ack.value == self._ping:
            self._confirmed = True
            self._ping = None

    def _ensure_channel(self, now):
        if self._channel is not None and not self._channel.alive():
            self._detach()
        if now < self._next_scan:
            return
        self._next_scan = now + PID_SCAN_SECONDS
        pid = self._find_pid()
        if self._channel is not None and pid != self._pid:
            self._detach()
        if pid and self._channel is None:
            self._attach(pid, now)

    def _attach(self, pid, now):
        try:
            channel = self._channel_factory(pid)
        except Exception as exc:
            text = "Could not attach to GTA: %s" % exc
            if text != self._attach_error:
                self._log(text)
            with self._lock:
                self._attach_error = text
            self._next_scan = now + ATTACH_RETRY_SECONDS
            return
        self._channel = channel
        self._pid = pid
        self._next_ack = 0.0
        self._ping = None
        self._confirmed = False
        with self._lock:
            self._attach_error = ""
        self._log("Attached to GTA (pid %d)." % pid)

    def _detach(self):
        channel, self._channel = self._channel, None
        self._closed = channel is not None
        self._pid = None
        self._last_ack = None
        self._ping = None
        self._confirmed = False
        if channel is not None:
            try:
                channel.close()
            except Exception:
                pass

    def _evaluate(self, ack):
        if self._channel is None:
            return NO_GAME
        if not self._confirmed or ack is None:
            return LOBBY
        with self._lock:
            expected = self._mode.mode_id if self._mode else None
        if ack.mode == WRONG_MAP or ack.mode != expected:
            return WRONG_MODE
        return READY

    def _transition(self, state):
        with self._lock:
            previous = self._state
            self._state = state
            self._seen_mode = self._last_ack.mode if state in LIVE_STATES else None
        closed, self._closed = self._closed, False
        if previous in LIVE_STATES and state == NO_GAME:
            self._drop_all("Match ended.")
        elif closed or (previous != NO_GAME and state == NO_GAME):
            self._drop_all("GTA closed.")
        if state != previous:
            self._notify("state", state)

    def _drop_all(self, reason):
        with self._lock:
            dropped = len(self._queue) + (1 if self._pending else 0)
            self._queue.clear()
            self._pending = None
            self._timers.clear()
        self._log("%s Dropped %d gifts." % (reason, dropped))

    def _progress(self, ack, now):
        with self._lock:
            pending = self._pending
            head = self._queue[0] if self._queue else None
        if pending is not None:
            self._check_pending(pending, ack, now)
            return
        if head is not None:
            self._send(head, ack, now)

    def _check_pending(self, pending, ack, now):
        if ack.value == pending.value:
            self._deliver(pending.item, now)
        elif not self._warned and now - pending.sent_at > ACK_WARN_SECONDS:
            self._warned = True
            self._log("Warning: %s not acknowledged after %ds. Still waiting."
                      % (describe(pending.item), ACK_WARN_SECONDS))

    def _send(self, item, ack, now):
        value = self._next_value(item, ack)
        if not self._channel.send_value(value):
            self._channel_error(RuntimeError("write to the game failed"), now)
            return
        with self._lock:
            if self._queue and self._queue[0] is item:
                self._queue.popleft()
            self._pending = Pending(item, value, now)
        self._next_ack = now + ACK_POLL_SECONDS
        self._warned = False
        self._log("Sent " + describe(item) + ".")

    def _next_value(self, item, ack):
        return self._next_code_value(gifts.BY_KEY[item.gift].code, ack)

    def _next_code_value(self, code, ack):
        current = self._channel.current()
        seen = ack.value if ack is not None else None
        while True:
            self._seq += 1
            value = tg_channel.encode(self._seq, code)
            if value != current and value != seen:
                return value

    def _deliver(self, item, now):
        with self._lock:
            self._pending = None
            self._delivered += 1
            self._last_delivered = (item.gift, now)
            self._extend_timer(item.gift, now)
        self._log(gift_label(item.gift) + " landed.")
        self._notify("delivered", item)

    def _extend_timer(self, key, now):
        mode = self._mode
        seconds = mode.seconds_for(key) if mode else 0
        if seconds <= 0:
            return
        until = max(self._timers.get(key, now), now) + seconds
        self._timers[key] = min(until, now + mode.max_seconds)

    def _prune_timers(self, now):
        with self._lock:
            for key in [key for key, until in self._timers.items() if until <= now]:
                del self._timers[key]

    def _channel_error(self, exc, now):
        text = "Game channel error (%s: %s). Retrying." % (type(exc).__name__, exc)
        last_text, last_at = self._last_error
        if text != last_text or now - last_at > ERROR_REPEAT_SECONDS:
            self._log(text)
            self._last_error = (text, now)
        self._retry_at = now + ERROR_BACKOFF_SECONDS

    def _shutdown(self):
        channel = self._channel
        if channel is None:
            if self._channel_factory is tg_channel.Channel:
                tg_channel.close_link()
            return
        with self._lock:
            pending = self._pending
        try:
            if pending is None and channel.alive():
                channel.reset()
        except Exception as exc:
            self._log("Could not reset the game channel on close (%s)." % exc)
        self._detach()

    def _log(self, text):
        self._notify("log", text)

    def _notify(self, kind, data):
        for fn in list(self._listeners):
            try:
                fn(kind, data)
            except Exception:
                pass
