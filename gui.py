"""Interface tkinter de BUAKELA NGAI (style Goza). Le réseau tourne dans des threads -> file d'attente -> boucle tk."""
import base64
import json
import os
import queue
import shutil
import signal
import sys
import threading
import time
import uuid
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import avatar
import notify
import store
import update
from transfert import (CONFIG, ID_RE, PORT, REPUBLISH_EVERY, Client, human, lookup_address, parse_addr,
                       is_dangerous, is_phone_server, local_server_info, register_startup, safe_file_name, server_id, server_info,
                       server_running,
                       start_background_server)

APP = "BUAKELA NGAI"
SIGNATURE = "Créé par The King 3"
RETRY_MS = 3000
RETRY_SEND_MS = 10000
RESUME_WINDOW = 30 * 60  # s : passé ce délai, une reprise redemande l'accord (pseudo peut-être usurpé)
UPDATE_EVERY_MS = 6 * 3600 * 1000
DIRECTORY_WATCH_MS = 60000  # chaque appareil vérifie l'annuaire : si le serveur change, on le suit
SERVER_WATCH_MS = 30000  # PC serveur : relance le serveur s'il s'est arrêté
UPDATE_WAIT_MS = 30000  # une mise à jour attend la fin des transferts en cours
SHARES_TIMEOUT_MS = 10000  # pas de réponse à « ses fichiers partagés » : hors ligne ou version trop ancienne
SAVE_CHATS_MS = 1500  # discussions enregistrées sur le disque peu après chaque message
DOWNLOADS = Path.home() / "Downloads" / "BUAKELA NGAI"  # fichiers partagés téléchargés
# Sous Linux : police standard qui contient ★ ☆ ⟳ ✓ ✕ (sinon Tk va chercher une police emoji et plante)
FONT = "Segoe UI" if sys.platform == "win32" else "DejaVu Sans"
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


def png_size(b64):
    """Largeur et hauteur lues dans l'en-tête PNG, AVANT tout décodage (image piégée = refusée)."""
    try:
        head = base64.b64decode(str(b64)[:64] + "==")[:24]
    except ValueError:
        return 0, 0
    if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return 0, 0
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def photo_from_b64(b64, size):
    """PNG base64 venu du réseau -> image tk à la bonne taille, ou None si illisible."""
    w, h = png_size(b64)
    if not 0 < w <= 400 or not 0 < h <= 400:
        return None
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
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not cfg.get("host_v15"):  # 1.5 : chaque appareil peut servir de serveur, on ne dépend plus d'un seul PC
        cfg.update(host=True, host_v15=True)
        try:
            CONFIG.write_text(json.dumps(cfg), encoding="utf-8")
        except OSError:
            pass
    return cfg


def setup_dialog(root, cfg=None):
    """Premier lancement (ou bouton Paramètres) : pseudo + serveur."""
    cfg = cfg or {"nick": "", "server": "auto", "host": True, "host_v15": True}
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
    ttk.Checkbutton(win, text="Ce PC peut servir de serveur (recommandé : le groupe ne dépend d'aucun appareil)",
                    variable=host).pack(anchor="w", pady=(0, 14))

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
        result.update(cfg, nick=n[:32], server=server.get().strip(), host=host.get())  # garde amis et vue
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
        for m in self.msgs:
            mine, text, hour = m[:3]
            status = m[4] if len(m) > 4 else ""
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
            mark = {"sent": "  ✓", "seen": "  ✓✓ Vu"}.get(status, "") if mine else ""
            cv.create_text(bx2 if mine else bx1, by2 + 3, anchor="ne" if mine else "nw", text=hour + mark,
                           fill=C["accent"] if status == "seen" else C["muted"], font=(FONT, 7))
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
        self.jobs = store.load(store.OUTBOX)   # fid -> envoi à terminer (survit à la fermeture)
        self.inbox = store.load(store.INBOX)   # fid -> réception à reprendre (chemin du .part)
        self.oid_of, self.job_of = {}, {}      # fid <-> id de l'essai en cours
        self.awaiting = set()                  # essais d'envoi pas encore acceptés (à relancer si l'autre disparaît)
        self.recv_key = {}                     # id de l'essai reçu -> ligne (une seule ligne par fichier, même après reprise)
        self.avatar_b64 = store.load(store.AVATARS)  # photos des gens, gardées même quand ils sont hors ligne
        self.rates = {}                        # ligne -> (heure, octets, texte vitesse)
        self.resume = {}    # (expéditeur, nom, taille) -> chemin d'enregistrement
        self.resume_at = {}  # même clé -> heure de l'acceptation (reprise sans question limitée dans le temps)
        saved = store.load(store.CHATS)
        self.chats = {n: [list(x) for x in v if isinstance(x, list) and len(x) >= 3]  # gardées d'une fois sur l'autre
                      for n, v in saved.items() if isinstance(v, list)}
        self.chats_dirty = False
        self.archive = store.load(store.ARCHIVE)  # discussions retirées de la liste, gardées (menaces, preuves)
        self.my_shares = store.load(store.SHARES)  # sid -> {path, name}
        self.share_wins = {}  # id de la demande -> fenêtre « fichiers partagés » qui attend la liste
        self.dl_reqs = {}     # id de la demande -> pseudo du propriétaire (son envoi sera accepté tout seul)
        self.unread = {}    # pseudo -> nombre de messages non lus
        self.unseen = {}    # pseudo -> ids de ses messages pas encore vus (accusé de lecture à envoyer)
        self.names = []     # personnes connectées, dans l'ordre de la liste
        self.current = None  # personne sélectionnée
        self.photos = {}    # pseudo -> photo de profil (40 px)
        self.my_nick = cfg["nick"]
        self.toaster = notify.Toaster(root, C, FONT)
        self.tray = None
        self.tray_hint = False
        self.target = None   # (hôte, port) du serveur auquel on est connecté
        self.build()
        for who, b64 in list(self.avatar_b64.items()):
            img = photo_from_b64(b64, 40) if isinstance(b64, str) else None
            if img:
                self.photos[who] = img
        self.load_jobs()
        self.load_inbox()  # envois pas finis la dernière fois : en pause, ils repartiront tout seuls
        self.start_tray()
        self.start_relay()
        self.connect()
        root.after(50, self.pump)
        root.after(2000, self.check_update)
        root.after(DIRECTORY_WATCH_MS, self.recheck_host)
        root.after(SERVER_WATCH_MS, self.watch_server)
        root.bind("<FocusIn>", lambda _: self.flush_seen())  # on revient sur la fenêtre : « Vu » pour la discussion ouverte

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
        top_side = tk.Frame(side, bg=C["panel"])
        top_side.pack(fill="x", pady=(0, 6))
        label(top_side, "EN LIGNE", bg="panel", fg="muted", size=8, bold=True).pack(side="left")
        refresh = label(top_side, "⟳ Actualiser", bg="panel", fg="accent", size=8, bold=True)
        refresh.config(cursor="hand2")
        refresh.pack(side="right")
        refresh.bind("<Button-1>", lambda _: self.reconnect_now())
        self.search = tk.StringVar()
        self.search.trace_add("write", lambda *_: self.refresh_users())
        ttk.Entry(side, textvariable=self.search).pack(fill="x")
        label(side, "rechercher un surnom", bg="panel", fg="muted", size=8).pack(anchor="w", pady=(1, 6))
        tabs = tk.Frame(side, bg=C["panel"])
        tabs.pack(fill="x", pady=(0, 6))
        self.view_btns = {}
        for key, txt in (("friends", "★ Amis"), ("all", "Tout le monde")):
            b = tk.Label(tabs, text=txt, font=(FONT, 9, "bold"), padx=8, pady=4, cursor="hand2")
            b.pack(side="left", fill="x", expand=True, padx=(0, 4) if key == "friends" else 0)
            b.bind("<Button-1>", lambda _, k=key: self.set_view(k))
            self.view_btns[key] = b
        ttk.Button(side, text="⚙  Profil et paramètres", command=self.settings).pack(side="bottom", fill="x", pady=(4, 0))
        ttk.Button(side, text="🗄  Archives", command=self.show_archives).pack(side="bottom", fill="x", pady=(4, 0))
        ttk.Button(side, text="📁  Mes fichiers partagés", command=self.manage_shares).pack(side="bottom", fill="x", pady=(8, 0))
        self.people = ScrollList(side, "panel")
        self.people.pack(fill="both", expand=True)

        trans = tk.Frame(body, bg=C["panel"], width=300, padx=12, pady=12)
        trans.pack(side="right", fill="y")
        trans.pack_propagate(False)
        top_trans = tk.Frame(trans, bg=C["panel"])
        top_trans.pack(fill="x", pady=(0, 6))
        label(top_trans, "TRANSFERTS", bg="panel", fg="muted", size=8, bold=True).pack(side="left")
        clear = label(top_trans, "Vider", bg="panel", fg="accent", size=8, bold=True)
        clear.config(cursor="hand2")
        clear.pack(side="right")
        clear.bind("<Button-1>", lambda _: self.clear_transfers())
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
        self.chat_btns = tk.Frame(top, bg=C["bg"])
        ttk.Button(self.chat_btns, text="🗑", width=3, command=self.archive_chat).pack(side="right")
        ttk.Button(self.chat_btns, text="📁 Ses fichiers partagés", command=self.open_profile).pack(side="right", padx=(0, 6))
        for w in (self.chat_cv, self.chat_title):  # clic sur la photo ou le nom : son profil
            w.bind("<Button-1>", lambda _: self.current and self.open_profile())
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
            threading.Thread(target=self._ensure_server, daemon=True).start()
        self.root.after(SERVER_WATCH_MS, self.watch_server)

    @staticmethod
    def _ensure_server():
        """Relance le serveur de ce PC s'il est arrêté, ou s'il tourne encore avec une ancienne version."""
        info = local_server_info()
        if info and info.get("v") != update.VERSION and isinstance(info.get("pid"), int):
            try:
                os.kill(info["pid"], signal.SIGTERM)
            except OSError:
                return
            time.sleep(2)
        # shortcut: un serveur ≤ 1.4.3 ne donne pas son pid, il reste jusqu'au prochain redémarrage du PC
        if not server_running():
            start_background_server()

    @staticmethod
    def host_target():
        """PC serveur : si un AUTRE PC serveur est déjà actif, on le rejoint (sinon on serait seuls chacun de son côté).
        Un téléphone serveur, lui, laisse la place à ce PC (le tunnel de ce PC va publier son adresse)."""
        try:
            addr = lookup_address()
            info = server_info(*addr)
            if info and not is_phone_server(info) and str(info.get("id")) != server_id("127.0.0.1", PORT, timeout=2):
                return addr, "un autre PC est le serveur"
        except (OSError, ValueError):
            pass
        return ("127.0.0.1", PORT), "ce PC est le serveur"

    def recheck_host(self):
        """Le serveur actif peut changer (tunnel renouvelé, autre appareil qui prend le relais) : tout le monde suit."""
        def look():
            if self.cfg.get("host"):
                to = self.host_target()[0]
            elif self.cfg["server"].strip().lower() == "auto":
                try:
                    to = lookup_address()
                except (OSError, ValueError):
                    return
                if not server_id(*to):  # adresse publiée morte : on ne lâche pas une connexion qui marche
                    return
            else:
                return
            self.q.put({"t": "retarget", "to": to})
        threading.Thread(target=look, daemon=True).start()
        self.root.after(DIRECTORY_WATCH_MS, self.recheck_host)

    def connect(self):
        try:
            note = ""
            if self.cfg.get("host"):
                (host, port), note = self.host_target()
            elif self.cfg["server"].strip().lower() == "auto":
                host, port = lookup_address()
            else:
                host, port = parse_addr(self.cfg["server"])
            if not ID_RE.fullmatch(self.cfg.get("dev", "")):  # identifiant secret de cet appareil (reconnexion = même personne)
                self.cfg["dev"] = uuid.uuid4().hex
                self.save_config()
            self.client = Client(host, port, self.cfg["nick"], self.q.put, self.cfg["dev"])
            self.target = (host, port)
            self.set_status("Connecté" + (f" ({note})" if note else ""), "ok")
        except (OSError, ValueError) as e:
            self.client = None
            self.set_status(f"Serveur injoignable ({e}) — nouvel essai…", "err")
            self.root.after(RETRY_MS, self.connect)

    def pump(self):
        try:
            while True:
                m = self.q.get_nowait()
                try:
                    self.handle(m)
                except Exception as e:  # un message mal formé ne doit jamais figer la fenêtre
                    print("message ignoré :", type(e).__name__, e)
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
                if self.avatar_b64.get(m["nick"]) != m["avatar"]:
                    self.avatar_b64[m["nick"]] = m["avatar"]
                    store.save(store.AVATARS, self.avatar_b64)
                self.refresh_users()
        elif t in ("show", "tray_open"):
            self.show_window()
        elif t == "quit":
            self.quit_app()
        elif t == "users":
            me = self.client.nick if self.client else None
            self.names = [n for n in m["list"] if n != me]
            for oid in list(self.awaiting):  # offre envoyée à quelqu'un qui est parti : elle est perdue, on la refera
                fid = self.job_of.get(oid)
                if fid in self.jobs and self.jobs[fid]["to"] not in self.names:
                    self.job_stopped(oid, f"{self.jobs[fid]['to']} n'est pas en ligne")
            self.refresh_users()
            self.resume_jobs()  # quelqu'un revient en ligne : ses envois en pause repartent
        elif t == "chat":
            self.add_msg(m["from"], False, str(m["text"]))
            if isinstance(m.get("mid"), str):
                self.unseen.setdefault(m["from"], []).append(m["mid"])
                self.flush_seen()
            self.notify_msg(m["from"], str(m["text"]))
        elif t == "seen":
            ids = set(m.get("ids", []))
            for msg in self.chats.get(m["from"], []):
                if msg[0] is True and len(msg) > 4 and msg[3] in ids:
                    msg[4] = "seen"
            self.save_chats_soon()
            if m["from"] == self.current:
                self.show_chat()
        elif t == "shares_get":
            self.answer_shares(m)
        elif t == "shares":
            w = self.share_wins.pop(m.get("rid"), None)
            if w:
                w(m.get("list", []))
        elif t == "share_dl":
            self.serve_share(m)
        elif t == "chat_gone":
            self.add_msg(m["who"], None, f"{m['who']} n'est plus connecté : message non remis")
        elif t == "offer":
            self.incoming(m)
        elif t == "decline":
            fid = self.job_of.get(m["id"])
            if fid:
                self.drop_job(fid)
            self.active.discard(fid or m["id"])
            self.set_row(fid or m["id"], None, f"refusé par {m['from']}", "err")
        elif t == "accept":
            self.awaiting.discard(m.get("id"))
        elif t == "gone":
            # l'offre n'a pas pu arriver, ou le destinataire est parti avant d'accepter : pause, puis nouvel envoi
            # dès qu'il revient (avant, l'envoi restait « en attente d'acceptation » pour toujours)
            self.job_stopped(m["id"], f"{m.get('who', '?')} n'est pas en ligne")
        elif t == "progress":
            self.progress(m)
        elif t == "retarget":
            if self.client and tuple(m["to"]) != self.target:
                self.client.close()  # le thread lecteur déclenche la reconnexion vers le bon serveur
        elif t == "update":
            self.apply_update(m)
        elif t == "disconnected":
            self.names = []  # les photos restent : on ne perd plus les profils à chaque coupure
            for oid in list(self.awaiting):  # offres en attente : mortes avec la connexion, refaites à la reconnexion
                self.job_stopped(oid, "connexion perdue")
            self.refresh_users()
            self.set_status("Déconnecté — reconnexion…", "err")
            self.client = None
            self.root.after(RETRY_MS, self.connect)

    # -- messagerie
    # -- amis
    def friends(self):
        return self.cfg.setdefault("friends", [])

    def save_config(self):
        try:
            CONFIG.write_text(json.dumps(self.cfg), encoding="utf-8")
        except OSError:
            pass  # on garde le réglage en mémoire pour cette session

    def set_view(self, view):
        self.cfg["view"] = view
        self.save_config()
        self.refresh_users()

    def toggle_friend(self, nick):
        f = self.friends()
        f.remove(nick) if nick in f else f.append(nick)
        self.save_config()
        self.refresh_users()

    def visible_names(self):
        """Vue « Amis » : seulement les amis (+ qui nous écrit, + la discussion ouverte). Sans amis : tout le monde."""
        f = self.friends()
        only_friends = self.cfg.get("view", "friends") == "friends" and bool(f)
        q = self.search.get().strip().lower()
        talked = [k for k, v in self.chats.items() if any(x[0] is not None for x in v)]
        # amis et gens avec qui on a discuté restent dans la liste, même hors ligne (l'historique est gardé)
        offline = [n for n in dict.fromkeys(f + talked) if n not in self.names and n != self.my_nick]
        return [n for n in self.names + offline
                if (not only_friends or n in f or self.unread.get(n) or n == self.current)
                and (not q or q in n.lower())]

    def refresh_users(self):
        """Une ligne par personne : photo, pseudo, étoile ami, bulle rouge des messages non lus."""
        for w in self.people.inner.winfo_children():
            w.destroy()
        f = self.friends()
        view = self.cfg.get("view", "friends") if f else "all"
        for key, b in self.view_btns.items():
            on = key == view
            b.config(bg=C["accent"] if on else C["card"], fg="#FFFFFF" if on else C["muted"])
        names = self.visible_names()
        if not names:
            if self.search.get().strip():
                msg = "Aucun surnom ne correspond."
            elif view == "friends":
                msg = "Aucun ami en ligne. Passez sur « Tout le monde » et touchez ☆ pour ajouter un ami."
            else:
                msg = "Personne d'autre en ligne pour l'instant."
            label(self.people.inner, msg, bg="panel", fg="muted", size=9,
                  wraplength=190, justify="left").pack(anchor="w", pady=4)
        elif not f:
            label(self.people.inner, "Astuce : ☆ ajoute un ami.", bg="panel", fg="muted", size=8).pack(anchor="w")
        for n in names:
            sel = n == self.current
            bg = C["card"] if sel else C["panel"]
            row = tk.Frame(self.people.inner, bg=bg, padx=8, pady=6, cursor="hand2")
            row.pack(fill="x", pady=1)
            tk.Frame(row, bg=C["accent"] if sel else bg, width=3).pack(side="left", fill="y", padx=(0, 8))
            cv = tk.Canvas(row, width=40, height=40, bg=bg, highlightthickness=0)
            cv.pack(side="left")
            on = n in self.names
            draw_avatar(cv, n, self.photos.get(n), 40, online=on, bg="card" if sel else "panel")
            u = self.unread.get(n, 0)
            name = tk.Label(row, text=n if on else f"{n} (hors ligne)", bg=bg, fg=C["text"] if on else C["muted"], font=(FONT, 10, "bold" if u else "normal"), anchor="w")
            star = tk.Label(row, text="★" if n in f else "☆", bg=bg, fg=C["accent"] if n in f else C["muted"],
                            font=(FONT, 13), cursor="hand2")
            star.pack(side="right")
            star.bind("<Button-1>", lambda _, n=n: self.toggle_friend(n))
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

    # -- accusé de lecture, actualiser, vider
    def flush_seen(self):
        """« Vu » seulement si la fenêtre est au premier plan sur cette discussion."""
        who = self.current
        if not who or not self.client or not self.unseen.get(who) or not self.window_active():
            return
        ids, self.unseen[who] = self.unseen[who], []
        try:
            self.client.seen(who, ids)
        except OSError:
            pass

    def reconnect_now(self):
        """Bouton Actualiser : nouvelle connexion au serveur (et donc nouvelle liste des gens en ligne)."""
        self.set_status("Actualisation…", "muted")
        if self.client:
            self.client.close()  # le lecteur signale la coupure -> reconnexion automatique
        else:
            self.connect()

    def clear_transfers(self):
        """Retire de la liste les transferts terminés ou échoués (ceux en cours restent)."""
        for oid in [o for o in self.rows if o not in self.active and o not in self.jobs]:
            bar, _ = self.rows.pop(oid)
            bar.master.destroy()

    def select_user(self, nick):
        self.current = nick
        self.unread[nick] = 0
        self.root.after(10, self.flush_seen)
        self.refresh_users()
        self.show_chat()
        self.entry.focus()

    def show_chat(self, redraw=True):
        n = self.current
        draw_avatar(self.chat_cv, n or "", self.photos.get(n), 40, bg="bg") if n else self.chat_cv.delete("all")
        if n:
            self.chat_btns.pack(side="right")
        else:
            self.chat_btns.pack_forget()
        if not n:
            self.chat_title.config(text="Discussion")
            self.chat.show([], "Choisissez une personne à gauche pour discuter ou lui envoyer un fichier.")
            return
        self.chat_title.config(text=n + ("" if n in self.names else "  (hors ligne)"))
        if redraw:
            self.chat.show(self.chats.setdefault(n, []), f"Écrivez votre premier message à {n}.")

    def add_msg(self, who, mine, text, mid=None):
        self.chats.setdefault(who, []).append([mine, text, time.strftime("%d/%m %H:%M"), mid, "sent" if mine else ""])
        self.save_chats_soon()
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
            mid = self.client.chat(self.current, text)
        except OSError as e:
            messagebox.showerror(APP, f"Message non envoyé : {e}")
            return
        self.entry.delete(0, "end")
        self.add_msg(self.current, True, text, mid)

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
        self.save_chats()
        if self.tray:
            self.tray.stop()
        if self.client:
            self.client.close()
        self.root.destroy()

    # -- transferts
    def add_row(self, oid, title, cancel=False):
        if oid in self.rows:  # ligne déjà là (reprise) : on la réutilise
            self.active.add(oid)
            return self.rows[oid]
        f = tk.Frame(self.transfers.inner, bg=C["card"], padx=10, pady=8)
        f.pack(fill="x", pady=(0, 8))
        head = tk.Frame(f, bg=C["card"])
        head.pack(fill="x")
        label(head, title, bg="card", size=9, bold=True, anchor="w", justify="left", wraplength=210).pack(side="left", fill="x")
        if cancel:
            x = label(head, "✕", bg="card", fg="muted", size=10, bold=True)
            x.config(cursor="hand2")
            x.pack(side="right")
            x.bind("<Button-1>", lambda _: self.cancel_job(oid))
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

    def rate_text(self, key, done, total):
        """Vitesse et temps restant (mis à jour toutes les 2 s) : rapide si la connexion l'est, lent sinon."""
        now = time.monotonic()
        t0, d0, txt = self.rates.get(key, (now, done, ""))
        if key not in self.rates:
            self.rates[key] = (now, done, "")
        elif now - t0 >= 2 and done >= d0:
            speed = (done - d0) / (now - t0)
            left = (total - done) / speed if speed > 0 else 0
            eta = (f"{left:.0f} s" if left < 60 else f"{left / 60:.0f} min" if left < 3600
                   else f"{left // 3600:.0f} h {left % 3600 / 60:.0f} min")
            txt = f" — {human(speed)}/s, reste {eta}" if speed > 0 else ""
            self.rates[key] = (now, done, txt)
        return txt

    def progress(self, m):
        oid = m["id"]
        self.awaiting.discard(oid)
        key = self.job_of.get(oid) or self.recv_key.get(oid, oid)  # la ligne suit le fichier (fid), pas l'essai
        pct = 100 * m["done"] / m["total"] if m["total"] else 100
        if m["state"] == "run":
            self.active.add(key)
            via = f" — {m['info']}" if m["info"].startswith("direct") else " — via le serveur"
            self.set_row(key, pct, f"{pct:.0f} % — {human(m['done'])} / {human(m['total'])}{via}"
                                   f"{self.rate_text(key, m['done'], m['total'])}")
        elif m["state"] == "done":
            self.set_row(key, 100, "terminé ✔" + (f" → {m['info']}" if m["info"] else ""), "ok")
            if oid in self.job_of:
                self.drop_job(self.job_of[oid])
            self.resume = {k: v for k, v in self.resume.items() if v != m["info"]}
            self.inbox = {k: v for k, v in self.inbox.items() if v.get("path") != m["info"]}
            store.save(store.INBOX, self.inbox)
        elif self.job_stopped(oid, f"coupé à {pct:.0f} %"):
            pass
        else:
            self.set_row(key, pct, f"Interrompu à {pct:.0f} % — reprendra tout seul quand l'expéditeur renverra")
            self.active.discard(key)

    # -- envois : file gardée sur le disque. Absent ou coupure -> pause ; retour -> reprise à l'octet près.
    def load_jobs(self):
        for fid, job in self.jobs.items():
            self.add_row(fid, f"→ {job['to']} : {job['name']} ({human(job['size'])})", cancel=True)
            self.pause_row(fid, f"en attente de {job['to']}")

    def load_inbox(self):
        """Réceptions pas finies la dernière fois : visibles tout de suite, elles reprendront toutes seules."""
        for fid, e in list(self.inbox.items()):
            part = str(e.get("path", "")) + ".part"
            if not os.path.exists(part):
                continue
            size = e.get("size") or 0
            pct = 100 * os.path.getsize(part) / size if size else 0
            self.add_row("r:" + fid, f"← {e.get('from', '?')} : {e.get('name', '?')} ({human(size)})", cancel=True)
            self.set_row("r:" + fid, pct, f"En pause à {pct:.0f} % — reprendra tout seul quand "
                                          f"{e.get('from', 'l’expéditeur')} sera en ligne")
            self.active.discard("r:" + fid)

    def send(self):
        if not self.current:
            messagebox.showinfo(APP, "Choisissez d'abord une personne.")
            return
        to = self.current
        path = filedialog.askopenfilename(title=f"Fichier à envoyer à {to}")
        if not path:
            return
        fid, name, size = uuid.uuid4().hex, os.path.basename(path), os.path.getsize(path)
        self.jobs[fid] = {"to": to, "path": path, "name": name, "size": size}
        store.save(store.OUTBOX, self.jobs)
        self.add_row(fid, f"→ {to} : {name} ({human(size)})", cancel=True)
        self.add_msg(to, None, f"📎 {name} proposé")
        self.start_job(fid)

    def start_job(self, fid):
        job = self.jobs.get(fid)
        if not job or fid in self.oid_of:
            return
        if not os.path.exists(job["path"]) or os.path.getsize(job["path"]) != job["size"]:
            self.drop_job(fid)
            self.set_row(fid, None, f"fichier déplacé ou modifié : {job['path']}", "err")
            return
        if not self.client or job["to"] not in self.names:
            self.pause_row(fid, f"{job['to']} n'est pas en ligne")
            return
        try:
            oid = self.client.offer(job["to"], job["path"], fid, job.get("rid"), job.get("name"))
        except OSError:
            self.pause_row(fid, "connexion perdue")
            return
        self.oid_of[fid], self.job_of[oid] = oid, fid
        self.awaiting.add(oid)
        self.set_row(fid, None, "en attente d'acceptation…")

    def pause_row(self, fid, why):
        self.active.discard(fid)  # une pause ne bloque pas les mises à jour
        self.set_row(fid, None, f"En pause — {why}. Reprise automatique dès que possible.")

    def job_stopped(self, oid, why):
        """Coupure ou absence : pause, puis nouvel essai (tout de suite si l'autre est toujours là)."""
        self.awaiting.discard(oid)
        fid = self.job_of.pop(oid, None)
        if fid is None:
            return False
        self.oid_of.pop(fid, None)
        if fid in self.jobs:
            self.pause_row(fid, why)
            self.root.after(RETRY_SEND_MS, lambda: self.start_job(fid))
        return True

    def resume_jobs(self):
        for fid in list(self.jobs):
            if fid not in self.oid_of and self.jobs[fid]["to"] in self.names:
                self.start_job(fid)

    def drop_job(self, fid):
        self.jobs.pop(fid, None)
        store.save(store.OUTBOX, self.jobs)
        oid = self.oid_of.pop(fid, None)
        if oid:
            self.job_of.pop(oid, None)

    def cancel_job(self, fid):
        if fid.startswith("r:"):
            self.cancel_reception(fid[2:])
            return
        if fid in self.jobs:
            self.drop_job(fid)
            self.active.discard(fid)
            self.set_row(fid, None, "annulé", "err")

    def cancel_reception(self, fid):
        """✕ sur une réception : arrêtée, morceau déjà reçu effacé, et elle ne revient plus (même après redémarrage)."""
        e = self.inbox.get(fid) or {}
        if not messagebox.askyesno(APP, f"Supprimer « {e.get('name', 'ce fichier')} » ?\n\n"
                                        "La partie déjà reçue sera effacée et l'envoi ne reprendra plus."):
            return
        path = e.get("path")
        if path and self.client:
            self.client.stop_receiving(path)
        for oid, k in list(self.recv_key.items()):  # envoi en cours : l'expéditeur est prévenu et l'oublie
            if k == "r:" + fid:
                if self.client and e.get("from"):
                    try:
                        self.client.decline(oid, e["from"])
                    except OSError:
                        pass
                self.recv_key.pop(oid, None)
        self.inbox[fid] = {"cancelled": True, "from": e.get("from")}
        store.save(store.INBOX, self.inbox)
        if path:
            self.root.after(1500, lambda: self.remove_part(path))  # la réception s'arrête en moins d'une seconde
        row = self.rows.pop("r:" + fid, None)
        self.active.discard("r:" + fid)
        if row:
            row[0].master.destroy()

    @staticmethod
    def remove_part(path):
        try:
            os.remove(path + ".part")
        except OSError:
            pass

    def incoming(self, m):
        name = safe_file_name(m.get("name", "fichier"))  # nom venant du réseau : jamais de chemin ni de caractère caché
        size = m.get("size")
        if not isinstance(size, int) or size < 0:
            return
        fid = m.get("fid") if isinstance(m.get("fid"), str) and ID_RE.fullmatch(m["fid"]) else None
        entry = self.inbox.get(fid) if fid else None
        if entry and entry.get("cancelled"):  # réception supprimée avec ✕ : on ne la reprend jamais
            self.client.decline(m["id"], m["from"])
            return
        if entry and entry.get("size") == size and os.path.exists(entry["path"] + ".part"):
            # l'identifiant secret suffit : le pseudo de l'expéditeur peut changer (« Mon phone (2) »)
            # même fichier (identifiant secret), déjà accepté : reprise sans redemander, même des jours après
            self.recv_key[m["id"]] = "r:" + fid  # on continue sur la même ligne, pas une nouvelle en bas
            self.add_row("r:" + fid, f"← {m['from']} : {name} ({human(size)})", cancel=True)
            self.set_row("r:" + fid, None, "reprise…")
            try:
                self.client.accept(dict(m, name=name, size=size), entry["path"])
            except OSError as e:
                self.set_row(m["id"], None, f"échec : {e}", "err")
            return
        rid = m.get("rid") if isinstance(m.get("rid"), str) and ID_RE.fullmatch(m["rid"]) else None
        if rid and self.dl_reqs.get(rid) == m["from"]:
            # fichier partagé que j'ai demandé moi-même : pas de question, il va dans Téléchargements/BUAKELA NGAI
            self.dl_reqs.pop(rid, None)
            try:
                DOWNLOADS.mkdir(parents=True, exist_ok=True)
                save = self.free_name(DOWNLOADS / name)
            except OSError as e:
                self.client.decline(m["id"], m["from"])
                messagebox.showerror(APP, f"Téléchargement impossible : {e}")
                return
            self.add_msg(m["from"], None, f"⬇ {name} ({human(size)}) — téléchargement vers {DOWNLOADS}")
            self.accept_into(m, name, size, fid, save)
            return
        key = (m["from"], name, size)
        recent = time.monotonic() - self.resume_at.get(key, -1e9) < RESUME_WINDOW
        if key in self.resume and recent and os.path.exists(self.resume[key] + ".part"):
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
        warn = ("\n\n⚠ C'est un PROGRAMME. Ne l'ouvrez que si vous connaissez et attendiez ce fichier :"
                " un programme peut prendre le contrôle de l'ordinateur.") if is_dangerous(name) else ""
        if not messagebox.askyesno(APP, f"{m['from']} veut vous envoyer :\n\n{name} ({human(size)}){warn}\n\nAccepter ?",
                                   icon="warning" if warn else "question"):
            self.client.decline(m["id"], m["from"])
            return
        save = filedialog.asksaveasfilename(title="Enregistrer sous", initialfile=name)
        if save:
            try:
                free = shutil.disk_usage(os.path.dirname(save) or ".").free
            except OSError:
                free = size
            if free < size and not messagebox.askyesno(
                    APP, f"Pas assez de place sur ce disque : {human(free)} libres pour {human(size)}.\n\n"
                         "Continuer quand même ? (le transfert se mettra en pause quand le disque sera plein)",
                    icon="warning"):
                save = ""
        if not save or not self.client:
            if self.client:
                self.client.decline(m["id"], m["from"])
            return
        self.resume[key] = save
        self.resume_at[key] = time.monotonic()
        self.accept_into(m, name, size, fid, save)

    def accept_into(self, m, name, size, fid, save):
        rkey = "r:" + fid if fid else m["id"]
        self.recv_key[m["id"]] = rkey
        self.add_row(rkey, f"← {m['from']} : {name} ({human(size)})", cancel=bool(fid))
        if fid:
            self.inbox[fid] = {"from": m["from"], "path": save, "name": name, "size": size}
            store.save(store.INBOX, self.inbox)
        try:
            self.client.accept(dict(m, name=name, size=size), save)
        except OSError as e:
            self.set_row(rkey, None, f"échec : {e}", "err")

    @staticmethod
    def free_name(path):
        """Jamais d'écrasement : « film (2).iso » si « film.iso » existe déjà (ou est en cours)."""
        path, n = Path(path), 2
        out = path
        while out.exists() or Path(str(out) + ".part").exists():
            out = path.with_name(f"{path.stem} ({n}){path.suffix}")
            n += 1
        return str(out)

    # -- discussions gardées sur le disque, retirées vers les archives (jamais perdues sans le vouloir)
    def save_chats_soon(self):
        if not self.chats_dirty:
            self.chats_dirty = True
            self.root.after(SAVE_CHATS_MS, self.save_chats)

    def save_chats(self):
        self.chats_dirty = False
        store.save(store.CHATS, self.chats)

    def archive_chat(self):
        who = self.current
        msgs = [m for m in self.chats.get(who, []) if m[0] is not None] if who else []
        if not msgs:
            messagebox.showinfo(APP, "Cette discussion est vide.")
            return
        if not messagebox.askyesno(APP, f"Retirer la discussion avec {who} ?\n\nElle disparaît de la liste, mais une copie "
                                        "est gardée dans « Archives » (en bas à gauche), au cas où vous en auriez besoin "
                                        "plus tard (menaces, preuves). Vous pourrez l'y supprimer définitivement."):
            return
        self.archive[uuid.uuid4().hex] = {"who": who, "at": time.strftime("%d/%m/%Y %H:%M"), "msgs": self.chats.pop(who)}
        store.save(store.ARCHIVE, self.archive)
        self.save_chats()
        self.unread.pop(who, None)
        self.show_chat()

    def show_archives(self):
        win = tk.Toplevel(self.root)
        win.title(f"{APP} — archives")
        win.configure(bg=C["bg"], padx=16, pady=14)
        win.geometry("520x460")
        label(win, "Discussions archivées", size=12, bold=True).pack(anchor="w")
        label(win, "Gardées sur ce PC seulement. Ici, « Supprimer » efface pour de bon.", fg="muted", size=8).pack(anchor="w", pady=(0, 8))
        lst = ScrollList(win, "bg")
        lst.pack(fill="both", expand=True)

        def fill():
            for w in lst.inner.winfo_children():
                w.destroy()
            if not self.archive:
                label(lst.inner, "Aucune discussion archivée.", fg="muted").pack(anchor="w")
            for aid, a in sorted(self.archive.items(), key=lambda kv: kv[1].get("at", ""), reverse=True):
                row = tk.Frame(lst.inner, bg=C["card"], padx=10, pady=8)
                row.pack(fill="x", pady=(0, 6))
                label(row, f"{a.get('who', '?')} — {len(a.get('msgs', []))} messages, archivée le {a.get('at', '?')}",
                      bg="card", size=9).pack(side="left")
                ttk.Button(row, text="Supprimer", command=lambda i=aid: delete(i)).pack(side="right")
                ttk.Button(row, text="Restaurer", command=lambda i=aid: restore(i)).pack(side="right", padx=4)
                ttk.Button(row, text="Lire", command=lambda i=aid: read(i)).pack(side="right")

        def read(aid):
            a = self.archive[aid]
            r = tk.Toplevel(win)
            r.title(f"{APP} — {a.get('who')} ({a.get('at')})")
            r.geometry("560x520")
            v = ChatView(r)
            v.pack(fill="both", expand=True)
            r.after(50, lambda: v.show(a.get("msgs", []), ""))

        def restore(aid):
            a = self.archive.pop(aid)
            self.chats[a["who"]] = a.get("msgs", []) + self.chats.get(a["who"], [])
            store.save(store.ARCHIVE, self.archive)
            self.save_chats()
            self.show_chat()
            fill()

        def delete(aid):
            a = self.archive[aid]
            if messagebox.askyesno(APP, f"Supprimer définitivement la discussion avec {a.get('who')} ?\n\n"
                                        "Elle ne pourra plus être récupérée.", icon="warning", parent=win):
                self.archive.pop(aid, None)
                store.save(store.ARCHIVE, self.archive)
                fill()
        fill()

    # -- fichiers partagés sur le profil : qui connaît mon pseudo les télécharge, tant que ce PC est allumé
    def share_items(self):
        out = []
        for sid, e in list(self.my_shares.items()):
            try:
                out.append({"sid": sid, "name": e["name"], "size": os.path.getsize(e["path"])})
            except (OSError, KeyError, TypeError):
                continue  # fichier déplacé ou supprimé : plus proposé
        return out

    def answer_shares(self, m):
        if self.client:
            try:
                self.client.shares(m["from"], m["rid"], self.share_items())
            except OSError:
                pass

    def serve_share(self, m):
        """Quelqu'un télécharge un de mes fichiers partagés : envoi normal (pause, reprise…), sans question."""
        e = self.my_shares.get(m.get("sid"))
        if not e or not os.path.isfile(e.get("path", "")):
            return  # jamais un autre fichier que ceux partagés
        fid, size = uuid.uuid4().hex, os.path.getsize(e["path"])
        self.jobs[fid] = {"to": m["from"], "path": e["path"], "name": e["name"], "size": size, "rid": m["rid"]}
        store.save(store.OUTBOX, self.jobs)
        self.add_row(fid, f"→ {m['from']} : {e['name']} ({human(size)}) — partagé", cancel=True)
        self.start_job(fid)

    def manage_shares(self):
        win = tk.Toplevel(self.root)
        win.title(f"{APP} — mes fichiers partagés")
        win.configure(bg=C["bg"], padx=16, pady=14)
        win.geometry("520x460")
        label(win, "Mes fichiers partagés", size=12, bold=True).pack(anchor="w")
        label(win, "Toute personne connectée qui ouvre votre profil peut les télécharger, sans vous demander. "
                   "Ils restent sur ce PC : PC éteint = pas de téléchargement (il reprendra au rallumage).",
              fg="muted", size=8, wraplength=480, justify="left").pack(anchor="w", pady=(0, 8))
        lst = ScrollList(win, "bg")
        lst.pack(fill="both", expand=True)

        def fill():
            for w in lst.inner.winfo_children():
                w.destroy()
            items = {i["sid"]: i for i in self.share_items()}
            if not self.my_shares:
                label(lst.inner, "Aucun fichier partagé.", fg="muted").pack(anchor="w")
            for sid, e in list(self.my_shares.items()):
                row = tk.Frame(lst.inner, bg=C["card"], padx=10, pady=8)
                row.pack(fill="x", pady=(0, 6))
                info = human(items[sid]["size"]) if sid in items else "introuvable (déplacé ou supprimé)"
                label(row, f"{e.get('name')} — {info}", bg="card", size=9, wraplength=330, justify="left").pack(side="left")
                ttk.Button(row, text="Retirer", command=lambda i=sid: remove(i)).pack(side="right")

        def add():
            for path in filedialog.askopenfilenames(parent=win, title="Fichiers à partager"):
                if path not in [e.get("path") for e in self.my_shares.values()] and len(self.my_shares) < 200:
                    self.my_shares[uuid.uuid4().hex] = {"path": path, "name": os.path.basename(path)}
            store.save(store.SHARES, self.my_shares)
            fill()

        def remove(sid):
            self.my_shares.pop(sid, None)
            store.save(store.SHARES, self.my_shares)
            fill()
        ttk.Button(win, text="➕  Ajouter des fichiers…", style="Accent.TButton", command=add).pack(fill="x", pady=(8, 0))
        fill()

    def open_profile(self, who=None):
        """Profil d'une personne : ses fichiers partagés, un clic = téléchargement."""
        who = who or self.current
        if not who:
            messagebox.showinfo(APP, "Choisissez d'abord une personne.")
            return
        win = tk.Toplevel(self.root)
        win.title(f"{APP} — profil de {who}")
        win.configure(bg=C["bg"], padx=16, pady=14)
        win.geometry("520x460")
        head = tk.Frame(win, bg=C["bg"])
        head.pack(fill="x", pady=(0, 8))
        cv = tk.Canvas(head, width=56, height=56, bg=C["bg"], highlightthickness=0)
        cv.pack(side="left")
        draw_avatar(cv, who, photo_from_b64(self.avatar_b64[who], 56) if who in self.avatar_b64 else None, 56,
                    online=who in self.names, bg="bg")
        win._img = cv  # garde la photo en vie
        label(head, who, size=13, bold=True).pack(side="left", padx=10)
        state = label(win, "Recherche de ses fichiers partagés…", fg="muted", size=9)
        state.pack(anchor="w")
        lst = ScrollList(win, "bg")
        lst.pack(fill="both", expand=True, pady=(6, 0))
        if who not in self.names or not self.client:
            state.config(text=f"{who} n'est pas en ligne : ses fichiers partagés sont sur son appareil, éteint ou déconnecté.")
            return
        try:
            rid = self.client.shares_get(who)
        except OSError as e:
            state.config(text=f"Connexion perdue : {e}")
            return

        def got(items):
            if not win.winfo_exists():
                return
            for w in lst.inner.winfo_children():
                w.destroy()
            state.config(text=f"{len(items)} fichier(s) partagé(s). Un clic sur « Télécharger » suffit." if items
                         else f"{who} ne partage aucun fichier.")
            for it in items:
                row = tk.Frame(lst.inner, bg=C["card"], padx=10, pady=8)
                row.pack(fill="x", pady=(0, 6))
                label(row, f"{safe_file_name(it['name'])} — {human(it['size'])}", bg="card", size=9,
                      wraplength=330, justify="left").pack(side="left")
                ttk.Button(row, text="⬇ Télécharger", command=lambda i=it: self.download_share(who, i, win)).pack(side="right")

        def too_late():
            if self.share_wins.pop(rid, None) and win.winfo_exists():
                state.config(text=f"Pas de réponse de {who} (appareil sans cette fonction, ou version trop ancienne).")
        self.share_wins[rid] = got
        self.root.after(SHARES_TIMEOUT_MS, too_late)

    def download_share(self, who, item, parent):
        name = safe_file_name(item["name"])
        if is_dangerous(name) and not messagebox.askyesno(
                APP, f"{name} est un PROGRAMME. Ne l'ouvrez que si vous connaissez et faites confiance à {who} :"
                     " un programme peut prendre le contrôle de l'ordinateur.\n\nTélécharger quand même ?",
                icon="warning", parent=parent):
            return
        if not self.client or who not in self.names:
            messagebox.showinfo(APP, f"{who} n'est plus en ligne.", parent=parent)
            return
        try:
            self.dl_reqs[self.client.share_dl(who, item["sid"])] = who
        except OSError as e:
            messagebox.showerror(APP, f"Demande non envoyée : {e}", parent=parent)
            return
        self.add_msg(who, None, f"⬇ demande de {name} envoyée…")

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
                if update.INSTALLED:  # l'installateur va remplacer les fichiers : le serveur de ce PC doit s'arrêter
                    info = local_server_info()
                    if info and isinstance(info.get("pid"), int):
                        try:
                            os.kill(info["pid"], signal.SIGTERM)
                        except OSError:
                            pass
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
