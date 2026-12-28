"""TikTok GTA window. Every widget is touched on the main thread only; workers post to a queue."""

import json
import os
import queue
import threading
import time
import traceback
import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox, ttk

import dispatcher as dispatch
import gifts
import modes
import overlay_server
import tiktok_login
import tg_channel
from tiktok_listener import GiftListener

TITLE = "TikTok GTA PS4"
HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE = os.path.join(HERE, "settings.json")
ERROR_FILE = os.path.join(HERE, "app_error.txt")
LOG_LINES = 200
DRAIN_MS = 150
REFRESH_MS = 250

BG = "#0e0e10"
PANEL = "#16161a"
FIELD = "#101014"
BUTTON = "#2a2618"
BUTTON_ACTIVE = "#3a3420"
GOLD = "#ffe08a"
CREAM = "#fff4cc"
DIM = "#9a9aa3"
TEXT = "#f3f3f4"
GOOD = "#b7e3c2"
WAIT = "#d7d7dc"
BAD = "#e07070"
LISTENER_OFF = "#c43838"
LISTENER_ON = "#1f8a4c"
LEVELS = {"good": GOOD, "wait": WAIT, "bad": BAD}
NO_MODES = "No modes yet"


def listener_button_face(connected):
    """(label, color). Green only while the listener is actually connected."""
    if connected:
        return "ON", LISTENER_ON
    return "OFF", LISTENER_OFF


def load_guard(state):
    """GTA can take the gift script while the game is open. Velora reloads it."""
    return None


def match_text(snapshot, known):
    """(sentence, level) for the match card. known maps mode_id -> Mode."""
    state = snapshot["state"]
    name = snapshot.get("mode_name")
    if state == dispatch.NO_GAME:
        error = snapshot.get("attach_error")
        if error:
            return error, "bad"
        return "GTA is not open, or Velora is not loaded.", "wait"
    if state == dispatch.LOBBY:
        if not name:
            return "Press Load, then start GTA with Velora.", "wait"
        return "Close GTA and start it again. Velora keeps the script it started with.", "wait"
    if state == dispatch.READY:
        return "%s is live - gifts land." % name, "good"
    if state == dispatch.PAUSED:
        return "GTA is paused - gifts wait.", "wait"
    seen = snapshot.get("seen_mode") or "unknown"
    seen_name = known[seen].name if seen in known else seen
    if not name:
        return "GTA answered as %s. Press Load." % seen_name, "bad"
    return "GTA answered as %s. Expected %s. Gifts wait." % (seen_name, name), "bad"


def queue_text(snapshot, mode):
    keys = [effect.key for effect in mode.effects] if mode else [gift.key for gift in gifts.GIFTS]
    lines = []
    for key in keys:
        queued = snapshot["queue"].get(key, 0)
        remaining = snapshot["timers"].get(key, 0)
        if not queued and remaining <= 0:
            continue
        line = "%-18s queued %3d" % (gifts.BY_KEY[key].label, queued)
        if remaining > 0:
            line += "   %3ds left" % int(remaining + 0.999)
        lines.append(line)
    pending = snapshot.get("pending")
    if pending:
        lines.append("Sending %s, waiting for the game." % gifts.BY_KEY[pending["gift"]].label)
    if not lines:
        lines.append("Nothing queued.")
    lines.append("Landed this session: %d" % snapshot["delivered"])
    return "\n".join(lines)


def read_settings(path=SETTINGS_FILE):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_settings(data, path=SETTINGS_FILE):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
    os.replace(tmp, path)


def write_error(text):
    try:
        with open(ERROR_FILE, "w", encoding="utf-8") as handle:
            handle.write(text)
    except OSError:
        pass


class App(tk.Tk):
    def __init__(self, start_services=True):
        super().__init__()
        self.title(TITLE)
        self.configure(bg=BG)
        self.geometry("1120x800")
        self.minsize(900, 480)
        self.messages = queue.Queue()
        self.settings = read_settings()
        found, problems = modes.discover()
        self.known = {mode.mode_id: mode for mode in found}
        self.mode = found[0]
        self.loaded = self.known.get(self.settings.get("loaded"))
        self.busy = False
        self.listener_on = False
        self.closing = False
        self.built = False
        self.error_shown = False

        self.dispatcher = dispatch.Dispatcher()
        self.dispatcher.set_mode(self.loaded)
        self.dispatcher.add_listener(self._on_dispatch)
        self.listener = GiftListener(tiktok_login.username, tiktok_login.session, self._on_tiktok_gift,
                                     lambda text, level: self.post("listener", text, level),
                                     lambda text: self.post("log", text))
        overlay_server.set_source(self._overlay_state)

        self._build()
        self.built = True
        for problem in problems:
            self.post("log", "Mode skipped: " + problem)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(DRAIN_MS, self._drain)
        self.after(REFRESH_MS, self._refresh)
        if start_services:
            self.after(200, self._boot)

    # ---- layout ----

    def _build(self):
        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", padx=22, pady=(18, 8))
        tk.Label(head, text=TITLE.upper(), bg=BG, fg=GOLD, font=("Segoe UI", 22, "bold")).pack(anchor="w")
        tk.Label(head, text="Load the gift script, start GTA with Velora, and gifts land in Los Santos.",
                 bg=BG, fg=DIM, font=("Segoe UI", 10)).pack(anchor="w", pady=(2, 0))
        body = self._scroll_body()
        left = tk.Frame(body, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        right = tk.Frame(body, bg=BG)
        right.grid(row=0, column=1, sticky="nsew")
        self._build_mode(left)
        self._build_gifts(left)
        self._build_log(left)
        self._build_status(right)

    def _scroll_body(self):
        shell = tk.Frame(self, bg=BG)
        shell.pack(fill="both", expand=True, padx=22, pady=(8, 18))
        canvas = tk.Canvas(shell, bg=BG, highlightthickness=0, bd=0)
        bar = tk.Scrollbar(shell, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        body = tk.Frame(canvas, bg=BG)
        body_id = canvas.create_window((0, 0), window=body, anchor="nw")
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(body_id, width=event.width))
        body.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        self._body_canvas = canvas
        self.bind_all("<MouseWheel>", self._on_mousewheel)
        return body

    def _panel(self, parent, title, expand=False):
        card = tk.Frame(parent, bg=PANEL)
        card.pack(fill="both" if expand else "x", expand=expand, pady=(0, 10))
        tk.Label(card, text=title.upper(), bg=PANEL, fg=DIM,
                 font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=14, pady=(12, 2))
        return card

    def _card(self, parent, title, value):
        card = self._panel(parent, title)
        label = tk.Label(card, text=value, bg=PANEL, fg=WAIT, justify="left", anchor="w",
                         font=("Segoe UI", 11), wraplength=360)
        label.pack(anchor="w", padx=14, pady=(0, 12))
        return card, label

    def _button(self, parent, text, command):
        return tk.Button(parent, text=text, command=command, bg=BUTTON, fg=CREAM,
                         activebackground=BUTTON_ACTIVE, activeforeground=CREAM, relief="flat",
                         disabledforeground=DIM, font=("Segoe UI", 10, "bold"), pady=7)

    def _build_mode(self, parent):
        card = self._panel(parent, "Los Santos")
        self.effects = tk.Label(card, text="%d gifts. Pick one under Gifts to see what it does." % len(self.mode.effects),
                                bg=PANEL, fg=TEXT, justify="left", anchor="w",
                                font=("Segoe UI", 10), wraplength=420)
        self.effects.pack(fill="x", padx=14, pady=(4, 8))
        buttons = tk.Frame(card, bg=PANEL)
        buttons.pack(fill="x", padx=14, pady=(0, 8))
        self.load_button = self._button(buttons, "Load", self.load_mode)
        self.load_button.pack(side="left", fill="x", expand=True)
        self.unload_button = self._button(buttons, "Unload", self.unload_mode)
        self.unload_button.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.loaded_value = tk.Label(card, text="", bg=PANEL, fg=WAIT, justify="left", anchor="w",
                                     font=("Segoe UI", 10), wraplength=420)
        self.loaded_value.pack(fill="x", padx=14, pady=(0, 12))
        self._show_loaded()
        self._update_buttons()

    def _build_gifts(self, parent):
        card = self._panel(parent, "Gifts")
        self.queue_value = tk.Label(card, text="", bg=PANEL, fg=DIM, justify="left", anchor="w",
                                    font=("Consolas", 10))
        self.queue_value.pack(anchor="w", padx=14, pady=(2, 8))
        row = tk.Frame(card, bg=PANEL)
        row.pack(fill="x", padx=14, pady=(0, 6))
        self.gift_index = 0
        self.gift_menu = None
        self.gift_face = tk.Frame(row, bg=FIELD, cursor="hand2")
        self.gift_face.pack(side="left", fill="x", expand=True, ipady=2)
        self.gift_name = tk.Label(self.gift_face, text=gifts.GIFTS[0].label, bg=FIELD, fg=CREAM,
                                  font=("Segoe UI", 11), anchor="w", padx=8)
        self.gift_name.pack(side="left", fill="x", expand=True)
        self.gift_arrow = tk.Label(self.gift_face, text="▼", bg=FIELD, fg=GOLD, font=("Segoe UI", 8), padx=8)
        self.gift_arrow.pack(side="right")
        for widget in (self.gift_face, self.gift_name, self.gift_arrow):
            widget.bind("<Button-1>", lambda _event: self._toggle_gift_menu())
        self._button(row, "Test", self.test_selected).pack(side="left", padx=(8, 0), ipadx=14)
        self.gift_effect = tk.Label(card, text="", bg=PANEL, fg=TEXT, justify="left", anchor="w",
                                    font=("Segoe UI", 10), wraplength=420)
        self.gift_effect.pack(fill="x", padx=14, pady=(0, 8))
        self._button(card, "Clear queue", self.clear_queue).pack(fill="x", padx=14, pady=(0, 14))
        self._show_gift_effect()

    def _selected_gift(self):
        if 0 <= self.gift_index < len(gifts.GIFTS):
            return gifts.GIFTS[self.gift_index]
        return gifts.GIFTS[0]

    def _gift_effect_text(self, gift):
        mode = self._selected_mode()
        effect = mode.effect_for(gift.key) if mode else None
        if effect is None:
            return "Not in this mode." if mode else "Pick a mode to see what it does."
        text = effect.effect or "No effect text."
        if effect.seconds:
            text += " (%ds)" % effect.seconds
        return text

    def _show_gift_effect(self):
        self._close_gift_menu()
        self.gift_effect.configure(text=self._gift_effect_text(self._selected_gift()))

    def _toggle_gift_menu(self):
        if self.gift_menu is not None:
            self._close_gift_menu()
        else:
            self._open_gift_menu()

    def _open_gift_menu(self):
        font = tkfont.Font(family="Segoe UI", size=10)
        name_w = max(font.measure(gift.label) for gift in gifts.GIFTS)
        effect_w = max(font.measure(self._gift_effect_text(gift)) for gift in gifts.GIFTS)
        width = min(max(name_w + effect_w + 56, self.gift_face.winfo_width()), 720)
        row_h = font.metrics("linespace") + 10
        shown = min(len(gifts.GIFTS), 16)
        height = shown * row_h

        menu = tk.Toplevel(self)
        menu.overrideredirect(True)
        menu.configure(bg=GOLD)
        menu.attributes("-topmost", True)
        self.gift_menu = menu
        shell = tk.Frame(menu, bg=FIELD)
        shell.pack(padx=1, pady=1, fill="both", expand=True)
        canvas = tk.Canvas(shell, bg=FIELD, highlightthickness=0, bd=0, width=width, height=height)
        bar = tk.Scrollbar(shell, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(canvas, bg=FIELD)
        window_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        self._gift_rows = []
        for index, gift in enumerate(gifts.GIFTS):
            row = tk.Frame(inner, bg=FIELD, cursor="hand2", height=row_h)
            row.pack(fill="x")
            row.pack_propagate(False)
            row._tz_index = index
            name = tk.Label(row, text=gift.label, bg=FIELD, fg=CREAM, font=font, anchor="w")
            name.place(x=12, y=0, width=name_w + 8, relheight=1)
            effect = tk.Label(row, text=self._gift_effect_text(gift), bg=FIELD, fg=DIM, font=font, anchor="e")
            effect.place(x=name_w + 28, y=0, relwidth=1, width=-(name_w + 40), relheight=1)
            for widget in (row, name, effect):
                widget.bind("<Button-1>", lambda _event, i=index: self._pick_gift(i))
                widget.bind("<Enter>", lambda _event, r=row: self._paint_gift_row(r, True))
                widget.bind("<Leave>", lambda _event, r=row: self._paint_gift_row(r, False))
            self._gift_rows.append(row)
        inner.update_idletasks()
        canvas.configure(scrollregion=(0, 0, width, inner.winfo_reqheight()))
        canvas.itemconfigure(window_id, width=width)
        canvas.yview_moveto(max(0, (self.gift_index - 1) * row_h) / max(1, inner.winfo_reqheight()))
        self._paint_gift_row(self._gift_rows[self.gift_index], False)

        menu.update_idletasks()
        popup_w = menu.winfo_reqwidth()
        x = self.gift_face.winfo_rootx()
        y = self.gift_face.winfo_rooty() + self.gift_face.winfo_height()
        if x + popup_w > self.winfo_screenwidth() - 8:
            x = max(8, self.winfo_screenwidth() - popup_w - 8)
        menu.geometry("%dx%d+%d+%d" % (popup_w, height + 2, x, y))
        menu.bind("<Escape>", lambda _event: self._close_gift_menu())
        self.bind_all("<Button-1>", self._gift_menu_click, add="+")
        self._gift_canvas = canvas

    def _paint_gift_row(self, row, hot):
        chosen = row._tz_index == self.gift_index
        bg = BUTTON_ACTIVE if hot or chosen else FIELD
        row.configure(bg=bg)
        labels = row.winfo_children()
        if labels:
            labels[0].configure(bg=bg, fg=GOLD if hot or chosen else CREAM)
        if len(labels) > 1:
            labels[1].configure(bg=bg, fg=CREAM if hot or chosen else DIM)

    def _pick_gift(self, index):
        self.gift_index = index
        self.gift_name.configure(text=gifts.GIFTS[index].label)
        self._show_gift_effect()

    def _gift_menu_click(self, event):
        if self.gift_menu is None:
            return
        widget = event.widget
        while widget is not None:
            if widget in (self.gift_menu, self.gift_face):
                return
            widget = getattr(widget, "master", None)
        self._close_gift_menu()

    def _close_gift_menu(self):
        menu = self.gift_menu
        if menu is None:
            return
        self.gift_menu = None
        self.unbind_all("<Button-1>")
        menu.destroy()

    def _on_mousewheel(self, event):
        steps = int(-event.delta / 120)
        if self.gift_menu is not None:
            self._gift_canvas.yview_scroll(steps, "units")
            return
        self._body_canvas.yview_scroll(steps, "units")

    def _build_log(self, parent):
        card = self._panel(parent, "Activity", expand=True)
        self.log = tk.Text(card, height=12, bg=PANEL, fg=DIM, relief="flat", font=("Consolas", 9),
                           padx=14, pady=4, borderwidth=0, highlightthickness=0, cursor="arrow", wrap="word")
        self.log.pack(fill="both", expand=True, pady=(0, 10))
        self.log.configure(state="disabled")

    def _build_status(self, parent):
        card = self._panel(parent, "TikTok login")
        self.profile = tk.Entry(card, bg=FIELD, fg=CREAM, insertbackground=CREAM, relief="flat",
                                font=("Segoe UI", 12))
        self.profile.pack(fill="x", padx=14, pady=(4, 8), ipady=6)
        saved = tiktok_login.username()
        if saved:
            self.profile.insert(0, saved)
        self._profile_saved = saved
        self.profile.bind("<Return>", self._save_profile)
        self.profile.bind("<FocusOut>", self._save_profile)
        self.login_value = tk.Label(card, text="Checking.", bg=PANEL, fg=WAIT, justify="left", anchor="w",
                                    font=("Segoe UI", 11), wraplength=360)
        self.login_value.pack(anchor="w", padx=14, pady=(0, 8))
        self._button(card, "Find login again", self.find_login).pack(fill="x", padx=14, pady=(0, 12))
        card = self._panel(parent, "Gift listener")
        row = tk.Frame(card, bg=PANEL)
        row.pack(fill="x", padx=14, pady=(0, 12))
        self.listener_value = tk.Label(row, text="Off.", bg=PANEL, fg=BAD, justify="left", anchor="w",
                                       font=("Segoe UI", 11), wraplength=280)
        self.listener_value.pack(side="left", fill="x", expand=True)
        self.listener_button = tk.Button(row, text="OFF", command=self.toggle_listener, width=5,
                                         relief="flat", font=("Segoe UI", 10, "bold"), pady=6, cursor="hand2")
        self.listener_button.pack(side="right", padx=(12, 0))
        self._paint_listener_button(False)
        card = self._panel(parent, "PS4")
        self.ip_entry = tk.Entry(card, bg=FIELD, fg=CREAM, insertbackground=CREAM, relief="flat",
                                 font=("Segoe UI", 12))
        self.ip_entry.pack(fill="x", padx=14, pady=(4, 8), ipady=6)
        saved_ip = str(self.settings.get("ps4_ip") or "")
        if saved_ip:
            self.ip_entry.insert(0, saved_ip)
        self.ip_entry.bind("<Return>", self._save_ip)
        self.ip_entry.bind("<FocusOut>", self._save_ip)
        self._button(card, "Save IP", self._save_ip).pack(fill="x", padx=14, pady=(0, 12))
        _card, self.match_value = self._card(parent, "Match", "GTA is not open, or Velora is not loaded.")
        card = self._panel(parent, "Studio link")
        row = tk.Frame(card, bg=PANEL)
        row.pack(fill="x", padx=14, pady=(2, 12))
        self.link = tk.Entry(row, bg=FIELD, fg=CREAM, insertbackground=CREAM, relief="flat",
                             font=("Segoe UI", 9), readonlybackground=FIELD)
        self.link.pack(side="left", fill="x", expand=True, ipady=6)
        self._show_link(overlay_server.studio_url())
        self._button(row, "Copy", self.copy_link).pack(side="left", padx=(8, 0))

    # ---- services ----

    def _boot(self):
        self.dispatcher.start()
        threading.Thread(target=self._start_overlay, name="overlay-link", daemon=True).start()
        text, level = tiktok_login.status()
        self.post("login", text, level)

    def _start_overlay(self):
        port = overlay_server.start()
        if port is None:
            self.post("log", "Overlay port %d is taken. Close anything using that port and reopen this." % overlay_server.PORT)
            return
        ok, note = overlay_server.ensure_local_name()
        self.post("log", note)
        url = overlay_server.studio_url()
        self.post("link", url)
        if ok:
            self.post("log", "Studio link: " + url)
            self.post("log", "Paste this exact link into TikTok LIVE Studio. It stays the same every time.")
        else:
            self.post("log", "Studio will not accept a localhost link. The name mapping failed.")

    def _overlay_state(self):
        return overlay_server.overlay_state(self.dispatcher.snapshot(), self.loaded)

    def _on_dispatch(self, kind, data):
        if kind == "log":
            self.post("log", data)

    def _on_tiktok_gift(self, key, user, count):
        self.dispatcher.enqueue(key, "tiktok", user, count)

    def post(self, kind, *payload):
        if kind == "log":
            payload = (time.strftime("%H:%M:%S ") + payload[0],)
        self.messages.put((kind, payload))

    # ---- main-thread updates ----

    def _drain(self):
        try:
            while True:
                kind, payload = self.messages.get_nowait()
                self._handle(kind, payload)
        except queue.Empty:
            pass
        finally:
            if not self.closing:
                self.after(DRAIN_MS, self._drain)

    def _handle(self, kind, payload):
        labels = {"login": self.login_value}
        if kind == "log":
            self._append(payload[0])
        elif kind == "link":
            self._show_link(payload[0])
        elif kind == "listener":
            self._show_listener(payload[0], payload[1])
        elif kind in labels:
            self._set(labels[kind], payload[0], LEVELS.get(payload[1], WAIT))
        elif kind == "loader":
            self._loader_done(*payload)

    def _refresh(self):
        if self.closing:
            return
        try:
            snapshot = self.dispatcher.snapshot()
            text, level = match_text(snapshot, self.known)
            self._set(self.match_value, text, LEVELS[level])
            busy = snapshot["queued"] or snapshot["pending"] or snapshot["timers"]
            self._set(self.queue_value, queue_text(snapshot, self.loaded), GOLD if busy else DIM)
        finally:
            self.after(REFRESH_MS, self._refresh)

    def toggle_listener(self):
        self.listener_on = not self.listener_on
        if self.listener_on:
            self.listener.start()
            self._set(self.listener_value, "Connecting.", WAIT)
            self._paint_listener_button(False)
        else:
            self.listener.stop()
            self._set(self.listener_value, "Off.", BAD)
            self._paint_listener_button(False)

    def _show_listener(self, text, level):
        if not self.listener_on:
            self._set(self.listener_value, "Off.", BAD)
            self._paint_listener_button(False)
            return
        self._set(self.listener_value, text, LEVELS.get(level, WAIT))
        self._paint_listener_button(level == "good")

    def _paint_listener_button(self, connected):
        text, color = listener_button_face(connected)
        self.listener_button.configure(text=text, bg=color, fg="#ffffff",
                                      activebackground=color, activeforeground="#ffffff")

    def _set(self, label, text, color):
        if label.cget("text") != text or label.cget("fg") != color:
            label.configure(text=text, fg=color)

    def _append(self, line):
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        lines = int(self.log.index("end-1c").split(".")[0])
        if lines > LOG_LINES:
            self.log.delete("1.0", "%d.0" % (lines - LOG_LINES + 1))
        self.log.see("end")
        self.log.configure(state="disabled")

    def _show_link(self, url):
        self.link.configure(state="normal")
        self.link.delete(0, "end")
        self.link.insert(0, url)
        self.link.configure(state="readonly")

    # ---- map and mode ----

    def _selected_mode(self):
        return self.mode

    def _show_loaded(self):
        if self.loaded:
            self._set(self.loaded_value, "Loaded: %s." % self.loaded.name, GOOD)
        else:
            self._set(self.loaded_value, "Nothing loaded by this app.", WAIT)

    def _update_buttons(self):
        can_load = not self.busy
        self.load_button.configure(state="normal" if can_load else "disabled")
        self.unload_button.configure(state="disabled" if self.busy else "normal")

    def _save_settings(self):
        if not self.built:
            return
        self.settings.update({
            "loaded": self.loaded.mode_id if self.loaded else None,
            "ps4_ip": self.settings.get("ps4_ip") or "",
        })
        try:
            write_settings(self.settings)
        except OSError as exc:
            self._append("Could not save settings.json (%s)." % exc)

    def load_mode(self):
        mode = self._selected_mode()
        if mode is not None and self._allowed():
            self._run_loader("load", mode)

    def unload_mode(self):
        if self._allowed():
            self._run_loader("unload", None)

    def _save_ip(self, _event=None):
        host = self.ip_entry.get().strip()
        if host == (self.settings.get("ps4_ip") or ""):
            return
        self.settings["ps4_ip"] = host
        tg_channel._cache.update(host="", pid=None, at=0.0)
        self._save_settings()
        if host:
            self.post("log", "PS4 IP saved: " + host + ".")
        else:
            self.post("log", "PS4 IP cleared.")

    def _allowed(self):
        if not (self.settings.get("ps4_ip") or "").strip():
            messagebox.showinfo(TITLE, "Save the PS4 IP first.", parent=self)
            return False
        refusal = load_guard(self.dispatcher.state)
        if refusal:
            messagebox.showinfo(TITLE, refusal, parent=self)
            return False
        return not self.busy

    def _run_loader(self, verb, mode):
        self.busy = True
        self._update_buttons()
        what = mode.name if mode else "the loaded mode"
        self.post("log", "%s %s." % ("Loading" if verb == "load" else "Unloading", what))
        threading.Thread(target=self._loader_worker, args=(verb, mode), name="loader", daemon=True).start()

    def _loader_worker(self, verb, mode):
        refusal = load_guard(self.dispatcher.state)
        if refusal:
            self.post("loader", verb, mode, None, refusal)
            return
        try:
            import tg_loader
            if verb == "load":
                ok, text = tg_loader.load()
            else:
                ok, text = tg_loader.unload()
        except Exception as exc:
            ok, text = False, "%s: %s" % (type(exc).__name__, exc)
        self.post("loader", verb, mode, ok, text)

    def _loader_done(self, verb, mode, ok, text):
        """ok is None when the worker refused because the match went live meanwhile."""
        self.busy = False
        if ok is None:
            self._update_buttons()
            messagebox.showinfo(TITLE, text, parent=self)
            return
        details = [line.strip() for line in (text or "").splitlines() if line.strip()]
        for line in details[-6:]:
            self._append("  " + line)
        if ok:
            self.loaded = mode if verb == "load" else None
            self._append(time.strftime("%H:%M:%S ") + (
                "Loaded %s. Close GTA and start it again." % mode.name if mode else
                "Unloaded. Close GTA and start it again."))
        else:
            self.loaded = None
            self._append(time.strftime("%H:%M:%S ") + "%s failed. Nothing is counted as loaded." % verb.title())
            messagebox.showerror(TITLE, "%s failed.\n\n%s" % (verb.title(), details[-1] if details else ""),
                                 parent=self)
        self.dispatcher.set_mode(self.loaded)
        self._show_loaded()
        self._update_buttons()
        self._save_settings()

    # ---- buttons ----

    def test_gift(self, key):
        self.dispatcher.enqueue(key, "test")

    def test_selected(self):
        self.test_gift(self._selected_gift().key)

    def clear_queue(self):
        self.dispatcher.clear_queue()

    def _save_profile(self, _event=None):
        raw = self.profile.get()
        name = tiktok_login.save_username(raw)
        if raw != name:
            self.profile.delete(0, "end")
            if name:
                self.profile.insert(0, name)
        if name == self._profile_saved:
            return
        self._profile_saved = name
        if name:
            note = "TikTok saved: @" + name + "."
            if self.listener_on:
                note += " Turn the listener off and on to use it."
            self.post("log", note)
        else:
            self.post("log", "TikTok name cleared.")

    def find_login(self):
        self._set(self.login_value, "Looking on this PC.", WAIT)
        threading.Thread(target=lambda: self.post("login", *tiktok_login.refresh_from_studio()),
                         name="login", daemon=True).start()

    def copy_link(self):
        url = self.link.get().strip()
        if url.startswith("http"):
            self.clipboard_clear()
            self.clipboard_append(url)
            self._append(time.strftime("%H:%M:%S ") + "Studio link copied.")

    def report_callback_exception(self, exc, value, tb):
        text = "".join(traceback.format_exception(exc, value, tb))
        write_error(text)
        self._append("Window error: %s. Details are in app_error.txt." % exc.__name__)
        if not self.error_shown:
            self.error_shown = True
            messagebox.showerror(TITLE, "Something went wrong. Details are in app_error.txt.", parent=self)

    def thread_exception(self, args):
        write_error("".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))
        name = args.thread.name if args.thread else "worker"
        self.post("log", "Background task %s stopped (%s). Details are in app_error.txt."
                  % (name, args.exc_type.__name__))

    def shutdown(self):
        self.closing = True
        self.dispatcher.stop()
        self.listener.stop()

    def _on_close(self):
        self.withdraw()
        try:
            self.shutdown()
        finally:
            self.destroy()


def main():
    try:
        app = App()
        threading.excepthook = app.thread_exception
        app.mainloop()
    except Exception:
        write_error(traceback.format_exc())
        try:
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(TITLE, "The window hit an error. Details are in app_error.txt.")
            root.destroy()
        except Exception:
            pass
        raise


if __name__ == "__main__":
    main()
