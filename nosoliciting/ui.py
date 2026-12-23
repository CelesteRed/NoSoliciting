"""Tkinter UI: one big button that removes the ads from every supported app."""
from __future__ import annotations

import queue
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import traceback
import webbrowser
from pathlib import Path
from tkinter import messagebox

from . import APP_NAME, GITHUB_REPO, __version__, engine, updater
from .common import IS_WINDOWS, file_log
from .targets import all_targets

C = {
    "bg": "#0d0f13", "card": "#161920", "border": "#252a34", "text": "#eceef3", "muted": "#8b91a1",
    "faint": "#5d6372", "accent": "#ff4757", "accent_hover": "#ff6371", "accent_off": "#4a2329",
    "ok": "#2fd27c", "warn": "#f5b041", "err": "#ff6b6b", "log_bg": "#101318",
}
# Brand colours (Simple Icons for CurseForge/Modrinth, Medal's own splash colour) and a fallback letter.
BRAND = {"curseforge": ("#f16436", "C"), "modrinth": ("#00af5c", "M"), "medal": ("#cfff53", "M")}
ICON_SIZES = (22, 33, 44)  # glyph PNGs for 100% / 150% / 200% display scaling
SUGGEST_URL = f"https://github.com/{GITHUB_REPO}/issues/new?template=suggest-app.yml"
FONT = "Segoe UI" if IS_WINDOWS else "DejaVu Sans"


def resource(rel: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / rel


def blend(fg: str, bg: str, amount: float) -> str:
    """Mix `amount` of colour fg into bg (both #rrggbb)."""
    a = [int(fg[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(bg[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x * amount + y * (1 - amount)):02x}" for x, y in zip(a, b))


def round_rect(c: tk.Canvas, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
           x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return c.create_polygon(pts, smooth=True, **kw)


class BigButton(tk.Canvas):
    def __init__(self, master, text, command, height, font, scale):
        super().__init__(master, height=height, bg=C["bg"], highlightthickness=0, bd=0, cursor="hand2")
        self.text, self.command, self.font, self.s = text, command, font, scale
        self.enabled, self.hover = True, False
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", self._click)

    def _set_hover(self, v):
        self.hover = v
        self._draw()

    def _click(self, e):
        if self.enabled and 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height():
            self.command()

    def set(self, text=None, enabled=None):
        if text is not None:
            self.text = text
        if enabled is not None:
            self.enabled = enabled
            self.configure(cursor="hand2" if enabled else "arrow")
        self._draw()

    def _draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 10:
            return
        fill = C["accent_off"] if not self.enabled else C["accent_hover"] if self.hover else C["accent"]
        round_rect(self, 1, 1, w - 1, h - 1, int(14 * self.s), fill=fill, outline=fill)
        self.create_text(w / 2, h / 2, text=self.text, font=self.font,
                         fill="#ffffff" if self.enabled else "#b9a0a4")


class PillButton(tk.Canvas):
    """Small outlined secondary button."""

    def __init__(self, master, text, command, font, scale):
        self.text, self.command, self.font, self.s = text, command, font, scale
        w = font.measure(text) + int(28 * scale)
        h = int(28 * scale)
        super().__init__(master, width=w, height=h, bg=C["bg"], highlightthickness=0, bd=0, cursor="hand2")
        self.hover = False
        self.bind("<Enter>", lambda e: self._set(True))
        self.bind("<Leave>", lambda e: self._set(False))
        self.bind("<ButtonRelease-1>", lambda e: self.command())
        self._draw()

    def _set(self, hover):
        self.hover = hover
        self._draw()

    def _draw(self):
        self.delete("all")
        w, h = int(self["width"]), int(self["height"])
        border = C["muted"] if self.hover else C["border"]
        fill = C["card"] if self.hover else C["bg"]
        round_rect(self, 1, 1, w - 1, h - 1, h // 2, fill=fill, outline=border, width=max(1, int(self.s)))
        self.create_text(w / 2, h / 2, text=self.text, font=self.font, fill=C["text"] if self.hover else C["muted"])


class AppCard(tk.Frame):
    def __init__(self, master, key, name, fonts, scale):
        super().__init__(master, bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
        self.s, self.fonts = scale, fonts
        color, letter = BRAND.get(key, ("#888888", "?"))
        d = int(36 * scale)
        badge = tk.Canvas(self, width=d, height=d, bg=C["card"], highlightthickness=0)
        tile = blend(color, C["card"], 0.16)
        round_rect(badge, 1, 1, d - 1, d - 1, int(9 * scale), fill=tile, outline=blend(color, C["card"], 0.32))
        size = min(ICON_SIZES, key=lambda n: abs(n - 22 * scale))
        png = resource(f"assets/apps/{key}-{size}.png")
        if png.exists():
            self.icon = tk.PhotoImage(file=str(png))  # keep a reference or Tk drops the image
            badge.create_image(d / 2, d / 2, image=self.icon)
        else:
            badge.create_text(d / 2, d / 2, text=letter, fill=color, font=fonts["badge"])
        badge.grid(row=0, column=0, rowspan=2, padx=(int(14 * scale), int(12 * scale)), pady=int(12 * scale))
        tk.Label(self, text=name, bg=C["card"], fg=C["text"], font=fonts["card_title"], anchor="w").grid(
            row=0, column=1, sticky="sw", pady=(int(10 * scale), 0))
        self.sub = tk.Label(self, text="Checking…", bg=C["card"], fg=C["muted"], font=fonts["small"], anchor="w")
        self.sub.grid(row=1, column=1, sticky="nw", pady=(0, int(10 * scale)))
        self.pill = tk.Canvas(self, height=int(26 * scale), width=int(110 * scale), bg=C["card"], highlightthickness=0)
        self.pill.grid(row=0, column=2, rowspan=2, padx=int(14 * scale))
        self.columnconfigure(1, weight=1)
        self.set_pill("Checking…", C["faint"])

    def set_pill(self, text, color):
        f = self.fonts["pill"]
        w = f.measure(text) + int(26 * self.s)
        h = int(26 * self.s)
        self.pill.configure(width=w)
        self.pill.delete("all")
        round_rect(self.pill, 1, 1, w - 1, h - 1, h // 2, fill=C["card"], outline=color, width=max(1, int(self.s)))
        self.pill.create_oval(int(10 * self.s), h / 2 - 3 * self.s, int(10 * self.s) + 6 * self.s, h / 2 + 3 * self.s,
                              fill=color, outline=color)
        self.pill.create_text(int(10 * self.s) + 6 * self.s + int(6 * self.s), h / 2, text=text, anchor="w",
                              fill=color, font=f)

    def show(self, st: engine.AppStatus | None):
        if st is None:
            self.set_pill("Checking…", C["faint"])
            self.sub.configure(text="Checking…")
        elif not st.installed:
            self.set_pill("Not installed", C["faint"])
            self.sub.configure(text="Not found on this PC")
        elif st.error:
            self.set_pill("Error", C["err"])
            self.sub.configure(text=st.error[:70])
        else:
            extra = " · open" if st.running else ""
            self.sub.configure(text=f"Version {st.version}{extra}")
            if st.patched:
                self.set_pill("Ads removed", C["ok"])
            else:
                self.set_pill("Ads showing", C["warn"])


class App:
    def __init__(self, updated_from: str | None = None):
        self.q: queue.Queue = queue.Queue()
        self.busy = False
        self.updating = False
        self.targets = all_targets()
        self.updated_from = updated_from
        self.last_refresh = 0.0

        self.root = tk.Tk()
        self.root.withdraw()
        self.s = max(1.0, self.root.winfo_fpixels("1i") / 96.0)
        s = self.s
        self.root.title(APP_NAME)
        self.root.configure(bg=C["bg"])
        self.root.minsize(int(480 * s), int(560 * s))
        icon = resource("assets/icon.ico")
        if IS_WINDOWS and icon.exists():
            try:
                self.root.iconbitmap(default=str(icon))
            except tk.TclError:
                pass

        self.fonts = {
            "title": tkfont.Font(family=FONT, size=19, weight="bold"),
            "subtitle": tkfont.Font(family=FONT, size=10),
            "card_title": tkfont.Font(family=FONT, size=11, weight="bold"),
            "small": tkfont.Font(family=FONT, size=9),
            "pill": tkfont.Font(family=FONT, size=9, weight="bold"),
            "badge": tkfont.Font(family=FONT, size=13, weight="bold"),
            "button": tkfont.Font(family=FONT, size=13, weight="bold"),
            "log": tkfont.Font(family="Consolas" if IS_WINDOWS else "DejaVu Sans Mono", size=9),
            "link": tkfont.Font(family=FONT, size=9, underline=True),
        }
        self._build()
        self.root.update_idletasks()
        w, h = int(520 * s), int(660 * s)
        x = (self.root.winfo_screenwidth() - w) // 2
        y = (self.root.winfo_screenheight() - h) // 3
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self.root.deiconify()
        self.root.bind("<FocusIn>", self._on_focus)
        self.root.after(80, self._pump)
        self._refresh()
        threading.Thread(target=self._update_worker, daemon=True).start()

    # ------------------------------------------------------------------ layout

    def _build(self):
        s, f = self.s, self.fonts
        pad = int(22 * s)
        wrap = tk.Frame(self.root, bg=C["bg"])
        wrap.pack(fill="both", expand=True, padx=pad, pady=(pad, int(12 * s)))

        head = tk.Frame(wrap, bg=C["bg"])
        head.pack(fill="x")
        size = min((48, 72, 96), key=lambda n: abs(n - 48 * s))
        png = resource(f"assets/logo-{size}.png")
        if png.exists():
            self.logo_img = tk.PhotoImage(file=str(png))
            logo = tk.Label(head, image=self.logo_img, bg=C["bg"])
        else:
            logo = tk.Canvas(head, width=int(46 * s), height=int(46 * s), bg=C["bg"], highlightthickness=0)
            d, t = int(46 * s), max(3, int(5 * s))
            logo.create_oval(t, t, d - t, d - t, outline=C["accent"], width=t)
            logo.create_line(d * 0.24, d * 0.24, d * 0.76, d * 0.76, fill=C["accent"], width=t)
        logo.pack(side="left")
        titles = tk.Frame(head, bg=C["bg"])
        titles.pack(side="left", padx=int(12 * s))
        tk.Label(titles, text=APP_NAME, bg=C["bg"], fg=C["text"], font=f["title"]).pack(anchor="w")
        tk.Label(titles, text="Removes the ads from your launchers in one click", bg=C["bg"], fg=C["muted"],
                 font=f["subtitle"]).pack(anchor="w")

        cards = tk.Frame(wrap, bg=C["bg"])
        cards.pack(fill="x", pady=(int(20 * s), int(16 * s)))
        self.cards = {}
        for t_ in self.targets:
            card = AppCard(cards, t_.key, t_.name, f, s)
            card.pack(fill="x", pady=int(4 * s))
            self.cards[t_.key] = card

        self.button = BigButton(wrap, "Remove Ads", self.on_remove, int(54 * s), f["button"], s)
        self.button.pack(fill="x")

        self.close_var = tk.BooleanVar(value=True)
        tk.Checkbutton(wrap, text="Close and reopen apps that are running", variable=self.close_var,
                       bg=C["bg"], fg=C["muted"], activebackground=C["bg"], activeforeground=C["text"],
                       selectcolor=C["card"], font=f["small"], bd=0, highlightthickness=0).pack(
            anchor="w", pady=(int(8 * s), int(10 * s)))

        self.log = tk.Text(wrap, height=7, bg=C["log_bg"], fg=C["muted"], font=f["log"], bd=0,
                           highlightthickness=1, highlightbackground=C["border"], wrap="word",
                           padx=int(10 * s), pady=int(8 * s), state="disabled", cursor="arrow")
        self.log.tag_configure("ok", foreground=C["ok"])
        self.log.tag_configure("err", foreground=C["err"])
        self.log.pack(fill="both", expand=True)

        foot = tk.Frame(self.root, bg=C["bg"])
        foot.pack(fill="x", padx=pad, pady=(0, int(14 * s)))
        self.update_label = tk.Label(foot, text=f"v{__version__}", bg=C["bg"], fg=C["faint"], font=f["small"],
                                     cursor="arrow")
        self.update_label.pack(side="left")
        self.suggest = PillButton(foot, "+  Suggest an App", self.on_suggest, f["small"], s)
        self.suggest.pack(side="right")
        self.restore_link = tk.Label(foot, text="Restore originals", bg=C["bg"], fg=C["faint"], font=f["link"],
                                     cursor="hand2")
        self.restore_link.pack(side="right", padx=(0, int(14 * s)))
        self.restore_link.bind("<Button-1>", lambda e: self.on_restore())

    # ----------------------------------------------------------------- helpers

    def ui(self, fn):
        self.q.put(fn)

    def _pump(self):
        try:
            while True:
                self.q.get_nowait()()
        except queue.Empty:
            pass
        self.root.after(80, self._pump)

    def write(self, msg: str):
        tag = "ok" if msg.startswith("✓") else "err" if msg.startswith("✗") else None
        self.log.configure(state="normal")
        self.log.insert("end", msg + "\n", tag)
        self.log.see("end")
        self.log.configure(state="disabled")

    def set_busy(self, busy: bool, label: str = "Working…"):
        self.busy = busy
        self.button.set(text=label if busy else "Remove Ads", enabled=not busy and not self.updating)
        self.restore_link.configure(fg=C["faint"] if not busy else C["border"])

    def _on_focus(self, _e):
        if not self.busy and time.monotonic() - self.last_refresh > 20:
            self._refresh()

    def _refresh(self):
        self.last_refresh = time.monotonic()

        def work():
            from .common import running_processes
            running = running_processes()
            for t in self.targets:
                st = engine.status(t, running)
                self.ui(lambda st=st: self.cards[st.key].show(st))
        threading.Thread(target=work, daemon=True).start()

    # ----------------------------------------------------------------- actions

    def on_remove(self):
        self._start("patch")

    def on_suggest(self):
        webbrowser.open(SUGGEST_URL)

    def on_restore(self):
        if self.busy or self.updating:
            return
        if messagebox.askyesno(APP_NAME, "Put the original apps back? Their ads will return.", parent=self.root):
            self._start("restore")

    def _start(self, mode: str):
        if self.busy or self.updating:
            return
        self.set_busy(True)
        self.write("Removing ads…" if mode == "patch" else "Restoring originals…")
        close = self.close_var.get()

        def work():
            try:
                res = engine.run(self.targets, mode, lambda m: self.ui(lambda m=m: self.write(m)),
                                 close_running=close)
                self.ui(lambda: self.write(self._summary(mode, res)))
            except Exception as e:  # noqa: BLE001
                file_log(traceback.format_exc())
                self.ui(lambda: self.write(f"✗ Unexpected error: {e}"))
            finally:
                self.ui(lambda: self.set_busy(False))
                self.ui(self._refresh)
        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def _summary(mode, res: engine.RunResult) -> str:
        if res.failed:
            return f"✗ Done with problems: {', '.join(res.failed)} (see above)"
        if res.changed:
            verb = "Ads removed from" if mode == "patch" else "Restored"
            return f"✓ {verb} {', '.join(res.changed)}"
        if res.unchanged:
            return "✓ Nothing to do — " + ("ads are already removed" if mode == "patch" else "already original")
        return "None of the supported apps are installed."

    # ---------------------------------------------------------------- updates

    def _set_update(self, text, color=None, url=None):
        text = text if len(text) <= 44 else text[:43] + "…"
        self.update_label.configure(text=text, fg=color or C["faint"], cursor="hand2" if url else "arrow")
        self.update_label.unbind("<Button-1>")
        if url:
            self.update_label.bind("<Button-1>", lambda e: webbrowser.open(url))

    def _update_worker(self):
        v = f"v{__version__}"
        prefix = f"Updated to {v}" if self.updated_from else v
        try:
            updater.cleanup_old()
            self.ui(lambda: self._set_update(f"{prefix} · checking for updates…"))
            rel = updater.fetch_latest()
            if not rel or not updater.is_newer(rel.version):
                self.ui(lambda: self._set_update(f"{prefix} · up to date"))
                return
            if not updater.can_self_update():
                self.ui(lambda: self._set_update(f"{v} · v{rel.version} available — download", C["warn"],
                                                 rel.page_url or f"https://github.com/{GITHUB_REPO}/releases"))
                return
            go = threading.Event()

            def claim():
                if self.busy:
                    self.root.after(500, claim)
                    return
                self.updating = True
                self.button.set(text=f"Updating to v{rel.version}…", enabled=False)
                go.set()
            self.ui(claim)
            go.wait()
            exe = updater.current_exe()
            dest = exe.with_name(f"{exe.stem}.download.exe")

            def progress(done, total):
                pct = f" {done * 100 // total}%" if total else ""
                self.ui(lambda: self._set_update(f"{v} · downloading v{rel.version}{pct}", C["text"]))
            updater.download(rel, dest, progress)
            self.ui(lambda: self._set_update(f"{v} · restarting into v{rel.version}…", C["text"]))
            updater.install_and_restart(dest)
            self.ui(self.root.destroy)
        except Exception as e:  # noqa: BLE001
            file_log(f"update: {traceback.format_exc()}")
            msg = "couldn't check for updates" if not self.updating else f"update failed ({e})"

            def fail():
                self.updating = False
                self._set_update(f"{v} · {msg}", C["faint"])
                self.set_busy(self.busy)
            self.ui(fail)

    def run(self):
        self.root.mainloop()
