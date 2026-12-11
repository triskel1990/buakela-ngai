"""Interface tkinter de BUAKELA NGAI (style Goza). Le réseau tourne dans des threads -> file d'attente -> boucle tk."""
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import avatar
import notify
import update
from transfert import (CONFIG, PORT, REPUBLISH_EVERY, Client, human, lookup_address, parse_addr,
                       register_startup, server_id, server_running, start_background_server)

APP = "BUAKELA NGAI"
SIGNATURE = "Créé par The King 3"
RETRY_MS = 3000
RETRY_SEND_MS = 10000
MAX_RETRIES = 50
UPDATE_EVERY_MS = 6 * 3600 * 1000
SERVER_WATCH_MS = 30000  # PC serveur : relance le serveur s'il s'est arrêté
UPDATE_WAIT_MS = 30000  # une mise à jour attend la fin des transferts en cours
FONT = "Segoe UI"
PALETTE = ["#7B6CFF", "#5B8CFF", "#2FBF71", "#E0A030", "#D9534F", "#2F9BC9", "#C86BFA"]
BADGE = "#E5484D"
C = {"bg": "#0D0E12", "panel": "#15161D", "card": "#1C1E27", "line": "#2A2C38",
     "accent": "#7B6CFF", "accent2": "#A08CFF", "bubble": "#2B2545",
     "text": "#F2F3F7", "muted": "#9AA0AE", "ok": "#2FBF71", "err": "#D9534F"}


def resource(name):
    """Fichier livré avec l'app (dans l'exe PyInstaller, ou à côté du code)."""
    return os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "assets", name)


def draw_avatar(cv, nick, photo, size, online=False, bg="panel"):
    """Photo ronde, ou rond coloré avec l'initiale ; point vert si en ligne."""
    cv.delete("all")
    if photo:
        cv.create_image(size / 2, size / 2, image=photo)
    else:
        color = PALETTE[sum(map(ord, nick)) % len(PALETTE)]
        cv.create_oval(1, 1, size - 1, size - 1, fill=color, outline="")
        cv.create_text(size / 2, size / 2, text=(nick[:1] or "?").upper(), fill="#FFFFFF",
                       font=(FONT, int(size * 0.38), "bold"))
    if online:
        r = max(5, size * 0.14)
        cv.create_oval(size - 2 * r - 1, size - 2 * r - 1, size - 1, size - 1, fill=C["ok"], outline=C[bg], width=2)


def photo_from_b64(b64, size):
    """PNG base64 venu du réseau -> image tk à la bonne taille, ou None si illisible."""
    try:
        img = tk.PhotoImage(data=b64)
    except (tk.TclError, TypeError):
        return None
    if not 0 < img.width() <= 400 or not 0 < img.height() <= 400:
        return None
    step = max(1, round(img.width() / size))
    return img.subsample(step) if step > 1 else img


def apply_theme(root):
    root.configure(bg=C["bg"])
    s = ttk.Style(root)
    s.theme_use("clam")
    s.configure(".", background=C["bg"], foreground=C["text"], font=(FONT, 10), borderwidth=0)
    s.configure("TFrame", background=C["bg"])
    s.configure("Panel.TFrame", background=C["panel"])
    s.configure("TLabel", background=C["bg"], foreground=C["text"])
    s.configure("TButton", background=C["card"], foreground=C["text"], padding=(12, 7), relief="flat")
    s.map("TButton", background=[("active", C["line"])])
    s.configure("Accent.TButton", background=C["accent"], foreground="#FFFFFF", font=(FONT, 10, "bold"))
    s.map("Accent.TButton", background=[("active", C["accent2"])])
    s.configure("TCheckbutton", background=C["bg"], foreground=C["text"])
    s.map("TCheckbutton", background=[("active", C["bg"])], indicatorcolor=[("selected", C["accent"])])
    s.configure("TEntry", fieldbackground=C["card"], foreground=C["text"], insertcolor=C["text"],
                bordercolor=C["line"], lightcolor=C["line"], darkcolor=C["line"], padding=6)
    s.configure("Horizontal.TProgressbar", troughcolor=C["line"], background=C["accent"],
                bordercolor=C["card"], lightcolor=C["accent"], darkcolor=C["accent"], thickness=8)
    for sb in ("TScrollbar", "Vertical.TScrollbar"):
        s.configure(sb, background=C["line"], troughcolor=C["bg"], arrowcolor=C["muted"], bordercolor=C["bg"],
                    lightcolor=C["line"], darkcolor=C["line"], gripsize=0, arrowsize=10)
        s.map(sb, background=[("pressed", C["accent"]), ("active", C["accent2"])])


def label(parent, text, bg="bg", fg="text", size=10, bold=False, **kw):
    return tk.Label(parent, text=text, bg=C[bg], fg=C[fg], font=(FONT, size, "bold" if bold else "normal"), **kw)


def load_config():
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def setup_dialog(root, cfg=None):
    """Premier lancement (ou bouton Paramètres) : pseudo + serveur."""
    cfg = cfg or {"nick": "", "server": "auto", "host": False}
    win = tk.Toplevel(root)
    win.title(f"{APP} — profil et configuration")
    win.configure(bg=C["bg"], padx=24, pady=18)
    win.resizable(False, False)
    win.grab_set()
    nick, server, host = tk.StringVar(value=cfg["nick"]), tk.StringVar(value=cfg["server"]), tk.BooleanVar(value=cfg["host"])
    label(win, APP, fg="accent", size=18, bold=True).pack(anchor="w")
    label(win, "Envoi de fichiers et messagerie", fg="muted").pack(anchor="w", pady=(0, 14))
    label(win, "Votre pseudo").pack(anchor="w")
    e = ttk.Entry(win, textvariable=nick, width=38)
    e.pack(anchor="w", pady=(2, 10))
    e.focus()
    label(win, "Adresse du serveur (laisser « auto »)").pack(anchor="w")
    ttk.Entry(win, textvariable=server, width=38).pack(anchor="w", pady=(2, 10))
    ttk.Checkbutton(win, text="Ce PC est le serveur (un seul PC du groupe)", variable=host).pack(anchor="w", pady=(0, 14))

    label(win, "Photo de profil").pack(anchor="w")
    prow = tk.Frame(win, bg=C["bg"])
    prow.pack(fill="x", pady=(4, 14))
    pcv = tk.Canvas(prow, width=80, height=80, bg=C["bg"], highlightthickness=0)
    pcv.pack(side="left")
    pic = {"b64": avatar.load_avatar(), "img": None}

    def show_pic():
        pic["img"] = photo_from_b64(pic["b64"], 80) if pic["b64"] else None
        draw_avatar(pcv, nick.get() or "?", pic["img"], 80, bg="bg")

    def choose():
        path = filedialog.askopenfilename(parent=win, title="Choisir une photo",
                                          filetypes=[("Images", "*.png *.jpg *.jpeg *.webp *.bmp *.gif"), ("Tous", "*.*")])
        if path:
            try:
                pic["b64"] = avatar.make_avatar(path)
            except OSError as e:
                messagebox.showwarning(APP, f"Photo impossible : {e}", parent=win)
            show_pic()

    def remove():
        pic["b64"] = None
        show_pic()
    ttk.Button(prow, text="Choisir une photo…", command=choose).pack(side="left", padx=(12, 6))
    ttk.Button(prow, text="Retirer", command=remove).pack(side="left")
    show_pic()
    result = {}

    def ok():
        n = nick.get().strip()
        if not n:
            messagebox.showwarning(APP, "Choisissez un pseudo.", parent=win)
            return
        try:
            if server.get().strip().lower() != "auto":
                parse_addr(server.get())
        except ValueError:
            messagebox.showwarning(APP, "Adresse invalide (exemple : 1.2.3.4:5050).", parent=win)
            return
        result.update(nick=n[:32], server=server.get().strip(), host=host.get())
        try:
            avatar.save_avatar(pic["b64"])
        except OSError as e:
            messagebox.showwarning(APP, f"Photo non enregistrée : {e}", parent=win)
        win.destroy()

    ttk.Button(win, text="Valider", style="Accent.TButton", command=ok).pack(fill="x")
    label(win, f"{SIGNATURE} · v{update.VERSION}", fg="muted", size=8).pack(pady=(14, 0))
    win.bind("<Return>", lambda _: ok())
    root.wait_window(win)
    if result:
        CONFIG.write_text(json.dumps(result), encoding="utf-8")
    return result or None


def round_rect(cv, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return cv.create_polygon(pts, smooth=True, **kw)


class ChatView(tk.Frame):
    """Bulles de discussion dessinées sur un Canvas. Un message = (moi?, texte, heure) ; moi=None -> note centrée."""

    def __init__(self, master):
        super().__init__(master, bg=C["bg"])
        self.cv = tk.Canvas(self, bg=C["bg"], highlightthickness=0, bd=0)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.cv.yview)
        self.cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.cv.pack(side="left", fill="both", expand=True)
        self.msgs, self.placeholder = [], ""
        self.cv.bind("<Configure>", lambda _: self.redraw())
        self.cv.bind("<MouseWheel>", lambda e: self.cv.yview_scroll(-e.delta // 120, "units"))
        self.cv.bind("<Button-4>", lambda _: self.cv.yview_scroll(-3, "units"))  # molette sous Linux
        self.cv.bind("<Button-5>", lambda _: self.cv.yview_scroll(3, "units"))

    def show(self, msgs, placeholder=""):
        self.msgs, self.placeholder = msgs, placeholder
        self.redraw()

    def redraw(self):
        cv, w = self.cv, self.cv.winfo_width()
        cv.delete("all")
        if w < 60:
            return
        if not self.msgs:
            cv.create_text(w / 2, 60, text=self.placeholder, fill=C["muted"], font=(FONT, 10), width=w - 40)
        y, pad, maxw = 14, 10, int(w * 0.62)
        for mine, text, hour in self.msgs:
            if mine is None:
                t = cv.create_text(w / 2, y, text=text, fill=C["muted"], font=(FONT, 8, "italic"), anchor="n", width=w - 40)
                y = cv.bbox(t)[3] + 12
                continue
            t = cv.create_text(0, 0, text=text, fill="#FFFFFF" if mine else C["text"], font=(FONT, 10),
                               width=maxw, anchor="nw")
            x1, y1, x2, y2 = cv.bbox(t)
            tw, th = x2 - x1, y2 - y1
            x = w - 16 - pad - tw if mine else 16 + pad
            cv.coords(t, x, y + pad)
            bx1, by2, bx2 = x - pad, y + th + 2 * pad, x + tw + pad
            cv.tag_lower(round_rect(cv, bx1, y, bx2, by2, 14, fill=C["accent"] if mine else C["bubble"]), t)
            cv.create_text(bx2 if mine else bx1, by2 + 3, anchor="ne" if mine else "nw", text=hour,
                           fill=C["muted"], font=(FONT, 7))
            y = by2 + 20
        cv.configure(scrollregion=(0, 0, w, y))
        cv.yview_moveto(1.0)


class ScrollList(tk.Frame):
    """Colonne qui défile (cartes de transfert)."""

    def __init__(self, master, bg):
        super().__init__(master, bg=C[bg])
        self.cv = tk.Canvas(self, bg=C[bg], highlightthickness=0, bd=0)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.cv.yview)
        self.inner = tk.Frame(self.cv, bg=C[bg])
        win = self.cv.create_window(0, 0, window=self.inner, anchor="nw")
        self.cv.configure(yscrollcommand=sb.set)
        self.inner.bind("<Configure>", lambda _: self.cv.configure(scrollregion=self.cv.bbox("all")))
        self.cv.bind("<Configure>", lambda e: self.cv.itemconfigure(win, width=e.width))
        self.cv.bind("<MouseWheel>", lambda e: self.cv.yview_scroll(-e.delta // 120, "units"))
        self.cv.bind("<Button-4>", lambda _: self.cv.yview_scroll(-3, "units"))
        self.cv.bind("<Button-5>", lambda _: self.cv.yview_scroll(3, "units"))
        sb.pack(side="right", fill="y")
        self.cv.pack(side="left", fill="both", expand=True)


class App:
    def __init__(self, root, cfg, q=None):
        self.root, self.cfg = root, cfg
        self.q = q or queue.Queue()
        self.client = None
        self.rows = {}      # id -> (barre, libellé)
        self.active = set()  # transferts pas encore terminés (une mise à jour les attend)
        self.outgoing = {}  # id -> [destinataire, chemin, essais]  (pour le renvoi automatique)
        self.resume = {}    # (expéditeur, nom, taille) -> chemin d'enregistrement
        self.chats = {}     # pseudo -> [(moi?, texte, heure)]
        self.unread = {}    # pseudo -> nombre de messages non lus
        self.names = []     # personnes connectées, dans l'ordre de la liste
        self.current = None  # personne sélectionnée
        self.photos = {}    # pseudo -> photo de profil (40 px)
        self.my_nick = cfg["nick"]
        self.toaster = notify.Toaster(root, C, FONT)
        self.tray = None
        self.tray_hint = False
        self.target = None   # (hôte, port) du serveur auquel on est connecté
        self.build()
        self.start_tray()
        self.start_relay()
        self.connect()
        root.after(50, self.pump)
        root.after(2000, self.check_update)
        root.after(REPUBLISH_EVERY * 1000, self.recheck_host)
        root.after(SERVER_WATCH_MS, self.watch_server)

    # -- construction de la fenêtre
    def build(self):
        root = self.root
        root.title(APP)
        root.geometry("1040x640")
        root.minsize(820, 480)
        apply_theme(root)

        try:
            self.logo = tk.PhotoImage(file=resource("logo.png"))
            root.iconphoto(True, self.logo)
            self.logo_small = tk.PhotoImage(file=resource("logo_36.png"))
        except tk.TclError:
            self.logo = self.logo_small = None
        head = tk.Frame(root, bg=C["bg"], padx=18, pady=12)
        head.pack(fill="x")
        if self.logo_small:
            tk.Label(head, image=self.logo_small, bg=C["bg"]).pack(side="left", padx=(0, 10))
        label(head, "BUAKELA", fg="text", size=17, bold=True).pack(side="left")
        label(head, " NGAI", fg="accent", size=17, bold=True).pack(side="left")
        self.status = label(head, "● Connexion…", fg="muted")
        self.status.pack(side="right")
        self.me = label(head, "", fg="muted", cursor="hand2")
        self.me.pack(side="right", padx=(6, 14))
        self.me_cv = tk.Canvas(head, width=40, height=40, bg=C["bg"], highlightthickness=0, cursor="hand2")
        self.me_cv.pack(side="right")
        for w in (self.me, self.me_cv):
            w.bind("<Button-1>", lambda _: self.settings())
        tk.Frame(root, bg=C["line"], height=1).pack(fill="x")

        foot = tk.Frame(root, bg=C["bg"], padx=18, pady=6)
        foot.pack(side="bottom", fill="x")
        label(foot, f"{SIGNATURE} · 2026", fg="muted", size=8).pack(side="left")
        self.version = label(foot, f"v{update.VERSION}", fg="muted", size=8)
        self.version.pack(side="right")

        body = tk.Frame(root, bg=C["bg"])
        body.pack(fill="both", expand=True)

        side = tk.Frame(body, bg=C["panel"], width=230, padx=12, pady=12)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        label(side, "EN LIGNE", bg="panel", fg="muted", size=8, bold=True).pack(anchor="w", pady=(0, 6))
        ttk.Button(side, text="⚙  Profil et paramètres", command=self.settings).pack(side="bottom", fill="x", pady=(8, 0))
        self.people = ScrollList(side, "panel")
        self.people.pack(fill="both", expand=True)

        trans = tk.Frame(body, bg=C["panel"], width=300, padx=12, pady=12)
        trans.pack(side="right", fill="y")
        trans.pack_propagate(False)
        label(trans, "TRANSFERTS", bg="panel", fg="muted", size=8, bold=True).pack(anchor="w", pady=(0, 6))
        self.transfers = ScrollList(trans, "panel")
        self.transfers.pack(fill="both", expand=True)

        mid = tk.Frame(body, bg=C["bg"], padx=14, pady=10)
        mid.pack(side="left", fill="both", expand=True)
        top = tk.Frame(mid, bg=C["bg"])
        top.pack(fill="x", pady=(0, 6))
        self.chat_cv = tk.Canvas(top, width=40, height=40, bg=C["bg"], highlightthickness=0)
        self.chat_title = label(top, "Discussion", size=12, bold=True)
        self.chat_cv.pack(side="left", padx=(0, 10))
        self.chat_title.pack(side="left")
        self.chat = ChatView(mid)
        self.chat.pack(fill="both", expand=True)
        bar = tk.Frame(mid, bg=C["bg"], pady=8)
        bar.pack(fill="x")
        ttk.Button(bar, text="📎  Fichier", command=self.send).pack(side="left")
        self.entry = ttk.Entry(bar)
        self.entry.pack(side="left", fill="x", expand=True, padx=8)
        self.entry.bind("<Return>", lambda _: self.send_chat())
        ttk.Button(bar, text="Envoyer", style="Accent.TButton", command=self.send_chat).pack(side="left")
        self.show_chat()

    def set_status(self, text, color):
        self.status.config(text="● " + (text if len(text) <= 60 else text[:57] + "…"), fg=C[color])

    # -- réseau
    def start_relay(self):
        """PC serveur : serveur détaché (survit à la fermeture de la fenêtre) + lancement au démarrage de Windows."""
        if not self.cfg.get("host"):
            return
        try:
            register_startup()
            if not server_running():
                start_background_server()
        except OSError as e:
            messagebox.showerror(APP, f"Impossible de lancer le serveur : {e}")

    def watch_server(self):
        if self.cfg.get("host"):
            threading.Thread(target=lambda: None if server_running() else start_background_server(),
                             daemon=True).start()
        self.root.after(SERVER_WATCH_MS, self.watch_server)

    @staticmethod
    def host_target():
        """PC serveur : si un AUTRE PC serveur est déjà actif, on le rejoint (sinon on serait seuls chacun de son côté)."""
        try:
            addr = lookup_address()
            sid = server_id(*addr)
            if sid and sid != server_id("127.0.0.1", PORT, timeout=2):
                return addr, "un autre PC est le serveur"
        except (OSError, ValueError):
            pass
        return ("127.0.0.1", PORT), "ce PC est le serveur"

    def recheck_host(self):
        """Le serveur actif peut changer (tunnel renouvelé toutes les 60 min) : on suit."""
        if self.cfg.get("host"):
            threading.Thread(target=lambda: self.q.put({"t": "retarget", "to": self.host_target()[0]}),
                             daemon=True).start()
        self.root.after(REPUBLISH_EVERY * 1000, self.recheck_host)

    def connect(self):
        try:
            note = ""
            if self.cfg.get("host"):
                (host, port), note = self.host_target()
            elif self.cfg["server"].strip().lower() == "auto":
                host, port = lookup_address()
            else:
                host, port = parse_addr(self.cfg["server"])
            self.client = Client(host, port, self.cfg["nick"], self.q.put)
            self.target = (host, port)
            self.set_status("Connecté" + (f" ({note})" if note else ""), "ok")
        except (OSError, ValueError) as e:
            self.client = None
            self.set_status(f"Serveur injoignable ({e}) — nouvel essai…", "err")
            self.root.after(RETRY_MS, self.connect)

    def pump(self):
        try:
            while True:
                self.handle(self.q.get_nowait())
        except queue.Empty:
            pass
        self.root.after(50, self.pump)

    def handle(self, m):
        t = m.get("t")
        if t == "welcome":
            self.root.title(f"{APP} — {m['nick']}")
            self.my_nick = m["nick"]
            self.me.config(text=m["nick"])
            self.send_avatar()
        elif t == "profile":
            img = photo_from_b64(m.get("avatar"), 40) if isinstance(m.get("avatar"), str) else None
            if img:
                self.photos[m["nick"]] = img
                self.refresh_users()
        elif t in ("show", "tray_open"):
            self.show_window()
        elif t == "quit":
            self.quit_app()
        elif t == "users":
            me = self.client.nick if self.client else None
            self.names = [n for n in m["list"] if n != me]
            self.refresh_users()
        elif t == "chat":
            self.add_msg(m["from"], False, str(m["text"]))
            self.notify_msg(m["from"], str(m["text"]))
        elif t == "chat_gone":
            self.add_msg(m["who"], None, f"{m['who']} n'est plus connecté : message non remis")
        elif t == "offer":
            self.incoming(m)
        elif t == "decline":
            self.outgoing.pop(m["id"], None)
            self.set_row(m["id"], None, f"refusé par {m['from']}", "err")
        elif t == "gone":
            self.set_row(m["id"], None, f"{m['who']} n'est pas connecté — nouvel essai…")
            self.retry_later(m["id"])
        elif t == "progress":
            self.progress(m)
        elif t == "retarget":
            if self.client and tuple(m["to"]) != self.target:
                self.client.close()  # le thread lecteur déclenche la reconnexion vers le bon serveur
        elif t == "update":
            self.apply_update(m)
        elif t == "disconnected":
            self.names = []
            self.photos = {n: p for n, p in self.photos.items() if n == self.my_nick}
            self.refresh_users()
            self.set_status("Déconnecté — reconnexion…", "err")
            self.client = None
            self.root.after(RETRY_MS, self.connect)

    # -- messagerie
    def refresh_users(self):
        """Une ligne par personne : photo, pseudo, bulle rouge des messages non lus."""
        for w in self.people.inner.winfo_children():
            w.destroy()
        if not self.names:
            label(self.people.inner, "Personne d'autre en ligne pour l'instant.", bg="panel", fg="muted", size=9,
                  wraplength=190, justify="left").pack(anchor="w", pady=4)
        for n in self.names:
            sel = n == self.current
            bg = C["card"] if sel else C["panel"]
            row = tk.Frame(self.people.inner, bg=bg, padx=8, pady=6, cursor="hand2")
            row.pack(fill="x", pady=1)
            tk.Frame(row, bg=C["accent"] if sel else bg, width=3).pack(side="left", fill="y", padx=(0, 8))
            cv = tk.Canvas(row, width=40, height=40, bg=bg, highlightthickness=0)
            cv.pack(side="left")
            draw_avatar(cv, n, self.photos.get(n), 40, online=True, bg="card" if sel else "panel")
            u = self.unread.get(n, 0)
            name = tk.Label(row, text=n, bg=bg, fg=C["text"], font=(FONT, 10, "bold" if u else "normal"), anchor="w")
            name.pack(side="left", fill="x", expand=True, padx=8)
            parts = [row, cv, name]
            if u:
                b = tk.Canvas(row, width=26, height=20, bg=bg, highlightthickness=0)
                b.pack(side="right")
                round_rect(b, 1, 1, 25, 19, 9, fill=BADGE)
                b.create_text(13, 10, text=str(u) if u < 10 else "9+", fill="#FFFFFF", font=(FONT, 8, "bold"))
                parts.append(b)
            for w in parts:
                w.bind("<Button-1>", lambda _, n=n: self.select_user(n))
        self.show_chat(redraw=False)
        draw_avatar(self.me_cv, self.my_nick, self.photos.get(self.my_nick), 40, bg="bg")

    def select_user(self, nick):
        self.current = nick
        self.unread[nick] = 0
        self.refresh_users()
        self.show_chat()
        self.entry.focus()

    def show_chat(self, redraw=True):
        n = self.current
        draw_avatar(self.chat_cv, n or "", self.photos.get(n), 40, bg="bg") if n else self.chat_cv.delete("all")
        if not n:
            self.chat_title.config(text="Discussion")
            self.chat.show([], "Choisissez une personne à gauche pour discuter ou lui envoyer un fichier.")
            return
        self.chat_title.config(text=n + ("" if n in self.names else "  (hors ligne)"))
        if redraw:
            self.chat.show(self.chats.setdefault(n, []), f"Écrivez votre premier message à {n}.")

    def add_msg(self, who, mine, text):
        self.chats.setdefault(who, []).append((mine, text, time.strftime("%H:%M")))
        if who == self.current:
            self.show_chat()
        elif mine is False:
            self.unread[who] = self.unread.get(who, 0) + 1
            self.refresh_users()

    def send_chat(self):
        text = self.entry.get().strip()
        if not text:
            return
        if not self.client or self.current not in self.names:
            messagebox.showinfo(APP, "Choisissez d'abord une personne connectée.")
            return
        try:
            self.client.chat(self.current, text)
        except OSError as e:
            messagebox.showerror(APP, f"Message non envoyé : {e}")
            return
        self.entry.delete(0, "end")
        self.add_msg(self.current, True, text)

    def send_avatar(self):
        b64 = avatar.load_avatar()
        img = photo_from_b64(b64, 40) if b64 else None
        if img:
            self.photos[self.my_nick] = img
        else:
            self.photos.pop(self.my_nick, None)
        if b64 and self.client:
            try:
                self.client.set_avatar(b64)
            except OSError:
                pass  # renvoyée à la prochaine connexion
        self.refresh_users()

    # -- notifications, fenêtre cachée près de l'horloge
    def window_active(self):
        return self.root.state() == "normal" and self.root.focus_get() is not None

    def notify_msg(self, who, text):
        if self.window_active() and who == self.current:
            return  # on est déjà en train de lire cette discussion
        notify.play_sound()
        self.toaster.show(who, text, lambda cv, s: draw_avatar(cv, who, self.photos.get(who), s, bg="card"),
                          on_click=lambda: (self.show_window(), self.select_user(who)))

    def show_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(200, lambda: self.root.attributes("-topmost", False))
        self.root.focus_force()

    def hide_window(self):
        """Croix de la fenêtre : on reste ouvert près de l'horloge (sinon dans la barre des tâches)."""
        if not self.tray:
            self.root.iconify()
            return
        self.root.withdraw()
        if not self.tray_hint:
            self.tray_hint = True
            self.toaster.show("Toujours là", "L'app reste ouverte près de l'horloge (clic droit sur l'icône pour quitter).",
                              lambda cv, s: cv.create_image(s / 2, s / 2, image=self.logo_small) if self.logo_small else None,
                              on_click=self.show_window)

    def start_tray(self):
        self.root.protocol("WM_DELETE_WINDOW", self.hide_window)
        if sys.platform != "win32":
            # shortcut: Linux = la croix réduit la fenêtre (l'icône près de l'horloge n'existe pas sur tous les bureaux, GNOME surtout) ; ajouter AppIndicator plus tard
            try:
                register_startup("BUAKELA NGAI (fenêtre)", ("--tray",))
            except OSError:
                pass
            return
        try:
            self.tray = notify.Tray(resource("logo.png"), lambda: self.q.put({"t": "tray_open"}),
                                    lambda: self.q.put({"t": "quit"}))
        except Exception:  # pystray absent ou zone de notification indisponible : la croix réduit la fenêtre
            self.tray = None
            return
        try:  # au démarrage de Windows : fenêtre cachée près de l'horloge, prête à notifier
            register_startup("BUAKELA NGAI (fenêtre)", ("--tray",))
        except OSError:
            pass
        if getattr(sys, "frozen", False):  # Windows crée l'entrée de l'icône quelques secondes après son apparition
            self.root.after(8000, lambda: threading.Thread(
                target=notify.promote_tray_icon, args=(sys.executable,), daemon=True).start())

    def quit_app(self):
        if self.active and not messagebox.askyesno(APP, "Des transferts sont en cours. Quitter quand même ?"):
            return
        if self.tray:
            self.tray.stop()
        if self.client:
            self.client.close()
        self.root.destroy()

    # -- transferts
    def add_row(self, oid, title):
        f = tk.Frame(self.transfers.inner, bg=C["card"], padx=10, pady=8)
        f.pack(fill="x", pady=(0, 8))
        label(f, title, bg="card", size=9, bold=True, anchor="w", justify="left", wraplength=240).pack(fill="x")
        bar = ttk.Progressbar(f, maximum=100)
        bar.pack(fill="x", pady=6)
        lbl = label(f, "", bg="card", fg="muted", size=8, anchor="w", justify="left", wraplength=240)
        lbl.pack(fill="x")
        self.rows[oid] = (bar, lbl)
        self.active.add(oid)
        return bar, lbl

    def set_row(self, oid, pct, text, color="muted"):
        if oid in self.rows:
            bar, lbl = self.rows[oid]
            if pct is not None:
                bar["value"] = pct
            lbl.config(text=text, fg=C[color])
        if color in ("ok", "err"):
            self.active.discard(oid)

    def progress(self, m):
        pct = 100 * m["done"] / m["total"] if m["total"] else 100
        if m["state"] == "run":
            via = " — direct" if m["info"] == "direct" else " — via le serveur"
            self.set_row(m["id"], pct, f"{pct:.0f} % — {human(m['done'])} / {human(m['total'])}{via}")
        elif m["state"] == "done":
            self.set_row(m["id"], 100, "terminé ✔" + (f" → {m['info']}" if m["info"] else ""), "ok")
            self.outgoing.pop(m["id"], None)
            self.resume = {k: v for k, v in self.resume.items() if v != m["info"]}
        elif m["id"] in self.outgoing:
            self.set_row(m["id"], pct, f"coupé à {pct:.0f} % — reprise automatique…")
            self.retry_later(m["id"])
        else:
            self.set_row(m["id"], None, f"échec : {m['info']}", "err")

    def send(self):
        if not self.client or self.current not in self.names:
            messagebox.showinfo(APP, "Choisissez d'abord une personne connectée.")
            return
        to = self.current
        path = filedialog.askopenfilename(title=f"Fichier à envoyer à {to}")
        if not path:
            return
        oid = self.client.offer(to, path)
        self.outgoing[oid] = [to, path, 0]
        self.add_row(oid, f"→ {to} : {os.path.basename(path)} ({human(os.path.getsize(path))})")
        self.set_row(oid, 0, "en attente d'acceptation…")
        self.add_msg(to, None, f"📎 {os.path.basename(path)} proposé")

    def retry_later(self, oid):
        job = self.outgoing.pop(oid, None)
        if not job or job[2] >= MAX_RETRIES:
            if job:
                self.set_row(oid, None, "abandonné après trop de coupures", "err")
            return
        self.root.after(RETRY_SEND_MS, lambda: self.resend(oid, job))

    def resend(self, old, job):
        """Re-propose le même fichier ; le destinataire reprend à partir de son .part."""
        if not self.client:
            self.root.after(RETRY_SEND_MS, lambda: self.resend(old, job))
            return
        try:
            new = self.client.offer(job[0], job[1])
        except OSError:
            self.root.after(RETRY_SEND_MS, lambda: self.resend(old, job))
            return
        self.outgoing[new] = [job[0], job[1], job[2] + 1]
        self.rows[new] = self.rows.pop(old)
        self.active.discard(old)
        self.active.add(new)
        self.set_row(new, None, "reprise en cours…")

    def incoming(self, m):
        name = os.path.basename(str(m.get("name", "fichier")))  # nom venant du réseau : jamais de chemin
        size = int(m.get("size", 0))
        key = (m["from"], name, size)
        if key in self.resume and os.path.exists(self.resume[key] + ".part"):
            # déjà accepté avant la coupure : on reprend sans redemander
            self.add_row(m["id"], f"← {m['from']} : {name} ({human(size)}) — reprise")
            try:
                self.client.accept(dict(m, name=name, size=size), self.resume[key])
            except OSError as e:
                self.set_row(m["id"], None, f"échec : {e}", "err")
            return
        self.add_msg(m["from"], None, f"📎 {m['from']} propose {name} ({human(size)})")
        notify.play_sound()
        self.show_window()
        if not messagebox.askyesno(APP, f"{m['from']} veut vous envoyer :\n\n{name} ({human(size)})\n\nAccepter ?"):
            self.client.decline(m["id"], m["from"])
            return
        save = filedialog.asksaveasfilename(title="Enregistrer sous", initialfile=name)
        if not save or not self.client:
            if self.client:
                self.client.decline(m["id"], m["from"])
            return
        self.add_row(m["id"], f"← {m['from']} : {name} ({human(size)})")
        self.resume[key] = save
        try:
            self.client.accept(dict(m, name=name, size=size), save)
        except OSError as e:
            self.set_row(m["id"], None, f"échec : {e}", "err")

    # -- mise à jour automatique
    def check_update(self):
        def work():
            try:
                found = update.check()
            except (OSError, ValueError):
                return  # pas d'internet / GitHub injoignable : on réessaiera plus tard
            if found:
                self.q.put({"t": "update", "tag": found[0], "url": found[1]})
        threading.Thread(target=work, daemon=True).start()
        self.root.after(UPDATE_EVERY_MS, self.check_update)

    def apply_update(self, m):
        if self.active:
            self.version.config(text=f"v{update.VERSION} — {m['tag']} s'installera après les transferts")
            self.root.after(UPDATE_WAIT_MS, lambda: self.apply_update(m))
            return
        self.version.config(text=f"Mise à jour {m['tag']} en cours…")

        def work():
            try:
                update.install(m["url"], m["tag"])
                self.root.after(0, self.root.destroy)
            except OSError as e:
                self.root.after(0, lambda: self.version.config(text=f"v{update.VERSION} — mise à jour impossible ({e})"))
        threading.Thread(target=work, daemon=True).start()

    def settings(self):
        new = setup_dialog(self.root, self.cfg)
        if new:
            same_server = (new["server"], new["host"]) == (self.cfg["server"], self.cfg.get("host"))
            nick_changed = new["nick"] != self.cfg["nick"]
            self.cfg = new
            self.send_avatar()
            if same_server and not nick_changed:
                return  # seule la photo a changé : pas besoin de se reconnecter
            self.start_relay()
            if self.client:
                self.client.close()  # le thread lecteur déclenche la reconnexion
            # sinon un nouvel essai est déjà programmé et prendra la nouvelle config


def main():
    q = queue.Queue()
    if not notify.claim_instance(lambda: q.put({"t": "show"})):
        return  # déjà ouverte (peut-être cachée près de l'horloge) : on l'a fait réapparaître
    root = tk.Tk()
    root.withdraw()
    apply_theme(root)
    cfg = load_config()
    hidden = bool(cfg) and "--tray" in sys.argv  # lancé par Windows au démarrage : on reste caché
    cfg = cfg or setup_dialog(root)
    if not cfg:
        return
    if not hidden:
        root.deiconify()
    elif sys.platform != "win32":
        root.iconify()  # Linux : pas d'icône près de l'horloge, on démarre réduit dans la barre des tâches
    App(root, cfg, q)  # la file reçoit aussi les « montre-toi » d'une 2e fenêtre lancée
    root.mainloop()
