"""Notifications : son, petite fenêtre en bas à droite, icône près de l'horloge, une seule fenêtre ouverte."""
import ctypes
import math
import os
import shutil
import socket
import subprocess
import sys
import struct
import tempfile
import threading
import tkinter as tk
import wave

try:
    import winsound
except ImportError:  # hors Windows : pas de son
    winsound = None

SOUND = os.path.join(tempfile.gettempdir(), "buakela_ngai_msg.wav")
INSTANCE_PORT = 5051  # la 1re fenêtre écoute ici ; une 2e la fait réapparaître puis se ferme
TOAST_MS = 7000
TOAST_W, TOAST_H, TOAST_GAP = 340, 92, 10
MAX_TOASTS = 4


def _make_sound():
    """Petit « ding-dong » de deux notes, généré une fois."""
    rate, frames = 44100, bytearray()
    for freq, dur in ((880, 0.09), (1318.5, 0.18)):
        n = int(rate * dur)
        for i in range(n):
            env = min(1.0, i / 300) * (1 - i / n)
            frames += struct.pack("<h", int(9000 * env * math.sin(2 * math.pi * freq * i / rate)))
    with wave.open(SOUND, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))


def play_sound():
    try:
        if not os.path.exists(SOUND):
            _make_sound()
        if winsound:
            winsound.PlaySound(SOUND, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            return
        player = shutil.which("paplay") or shutil.which("aplay")  # Linux (PulseAudio / ALSA)
        if player:
            subprocess.Popen([player, SOUND], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, RuntimeError):
        pass  # pas de carte son : la notification visuelle suffit


def _work_area(root):
    """Coin bas-droit de l'écran, au-dessus de la barre des tâches."""
    if sys.platform == "win32":
        try:
            import ctypes.wintypes
            r = ctypes.wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0):  # SPI_GETWORKAREA
                return r.right, r.bottom
        except (AttributeError, OSError, ValueError):
            pass
    return root.winfo_screenwidth(), root.winfo_screenheight() - 48


class Toaster:
    """Petites fenêtres empilées en bas à droite, qui disparaissent seules."""

    def __init__(self, root, colors, font):
        self.root, self.C, self.font = root, colors, font
        self.toasts = []

    def show(self, title, text, draw_icon=None, on_click=None):
        C = self.C
        while len(self.toasts) >= MAX_TOASTS:
            self.close(self.toasts[0])
        t = tk.Toplevel(self.root)
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        t.configure(bg=C["accent"])
        box = tk.Frame(t, bg=C["card"], padx=12, pady=10)
        box.pack(fill="both", expand=True, padx=(3, 1), pady=1)
        icon = tk.Canvas(box, width=44, height=44, bg=C["card"], highlightthickness=0)
        icon.pack(side="left", padx=(0, 10))
        if draw_icon:
            draw_icon(icon, 44)
        col = tk.Frame(box, bg=C["card"])
        col.pack(side="left", fill="both", expand=True)
        tk.Label(col, text="BUAKELA NGAI", bg=C["card"], fg=C["muted"], font=(self.font, 7, "bold"), anchor="w").pack(fill="x")
        tk.Label(col, text=title, bg=C["card"], fg=C["text"], font=(self.font, 10, "bold"), anchor="w").pack(fill="x")
        short = text if len(text) <= 80 else text[:77] + "…"
        tk.Label(col, text=short, bg=C["card"], fg=C["muted"], font=(self.font, 9), anchor="w", justify="left",
                 wraplength=TOAST_W - 90).pack(fill="x")
        x = tk.Label(box, text="✕", bg=C["card"], fg=C["muted"], font=(self.font, 9), cursor="hand2")
        x.place(relx=1.0, x=4, y=-6, anchor="ne")

        def click(_=None):
            self.close(t)
            if on_click:
                on_click()
        for w in [t, box, icon, col, *col.winfo_children()]:
            w.bind("<Button-1>", click)
            w.configure(cursor="hand2")
        x.bind("<Button-1>", lambda _: self.close(t))
        self.toasts.append(t)
        self._place()
        try:
            t.attributes("-alpha", 0.0)
            self._fade(t, 0.0)
        except tk.TclError:
            pass
        t.after(TOAST_MS, lambda: self.close(t))
        return t

    def _fade(self, t, a):
        if a < 1.0 and t.winfo_exists():
            t.attributes("-alpha", a + 0.2)
            t.after(25, lambda: self._fade(t, a + 0.2))

    def _place(self):
        right, bottom = _work_area(self.root)
        for i, t in enumerate(reversed(self.toasts)):  # la plus récente en bas
            y = bottom - 16 - (TOAST_H + TOAST_GAP) * (i + 1) + TOAST_GAP
            t.geometry(f"{TOAST_W}x{TOAST_H}+{right - TOAST_W - 16}+{y}")

    def close(self, t):
        if t in self.toasts:
            self.toasts.remove(t)
            t.destroy()
            self._place()


class Tray:
    """Icône près de l'horloge : Ouvrir / Quitter complètement. Les actions arrivent dans un autre thread."""

    def __init__(self, image_path, on_open, on_quit):
        import pystray
        from PIL import Image
        menu = pystray.Menu(pystray.MenuItem("Ouvrir BUAKELA NGAI", lambda icon, item: on_open(), default=True),
                            pystray.MenuItem("Quitter complètement", lambda icon, item: on_quit()))
        self.icon = pystray.Icon("buakela_ngai", Image.open(image_path), "BUAKELA NGAI", menu)
        self.icon.run_detached()

    def stop(self):
        self.icon.stop()


def promote_tray_icon(exe):
    """Windows 11 range les nouvelles icônes derrière la flèche ^ : on demande « toujours visible » pour la nôtre.
    Windows l'applique au prochain démarrage de l'Explorateur (session suivante)."""
    try:
        import winreg
        base = r"Control Panel\NotifyIconSettings"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base) as root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                sub = winreg.EnumKey(root, i)
                with winreg.OpenKey(root, sub, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
                    try:
                        path = winreg.QueryValueEx(k, "ExecutablePath")[0]
                    except OSError:
                        continue
                    if os.path.normcase(path) == os.path.normcase(exe):
                        winreg.SetValueEx(k, "IsPromoted", 0, winreg.REG_DWORD, 1)
    except (ImportError, OSError):
        pass  # autre version de Windows : l'icône reste derrière la flèche


def claim_instance(on_show, port=INSTANCE_PORT):
    """Vrai si on est la première fenêtre. Sinon on demande à la première de s'afficher et on renvoie Faux."""
    try:
        srv = socket.create_server(("127.0.0.1", port))
    except OSError:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=2) as s:
                s.sendall(b"show\n")
            return False
        except OSError:
            return True  # port occupé par autre chose : on démarre quand même

    def loop():
        while True:
            c, _ = srv.accept()
            with c:
                c.settimeout(2)
                try:
                    if c.recv(16).startswith(b"show"):
                        on_show()
                except OSError:
                    pass
    threading.Thread(target=loop, daemon=True).start()
    return True
