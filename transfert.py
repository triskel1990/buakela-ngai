"""BUAKELA NGAI — transfert de fichiers : relais TCP + client + interface tkinter.

Lancement :
  "BUAKELA NGAI.exe"            -> interface (1er lancement : pseudo + adresse du serveur)
  "BUAKELA NGAI.exe" --server   -> relais seul, sans fenêtre (port 5050 par défaut)
"""
import json
import os
import queue
import re
import socket
import struct
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.request

from update import VERSION
import uuid
from pathlib import Path

import p2p

PORT = 5050
CHUNK = 256 * 1024
PAIR_TIMEOUT = 60
ACK_TIMEOUT = 120  # s : attente du OK du destinataire une fois tout envoyé
# --- sécurité : tout ce qui arrive du réseau est borné et filtré
MAX_LINE = 256 * 1024     # octets par message de contrôle (photo de profil comprise)
MAX_CONNS = 300           # connexions simultanées au relais
MAX_OFFERS = 2000         # offres en attente gardées par le relais
HELLO_TIMEOUT = 15        # s pour se présenter, sinon on ferme
SEND_TIMEOUT = 20         # s : un client qui ne lit plus est déconnecté (il ne bloque plus les autres)
DATA_IDLE = 300           # s sans données de l'expéditeur : tuyau fermé
KA_EVERY = 25             # s : petit signal « toujours là » (garde aussi la ligne ouverte à travers box et tunnel)
KA_DEAD = 80              # s sans rien recevoir : connexion morte, on se reconnecte
READ_POLL = 2             # s : le lecteur du client vérifie régulièrement si la connexion a été déclarée morte
NAME_MAX = 255
ID_RE = re.compile(r"[0-9a-f]{32}")
# Types qu'un client accepte depuis le réseau. Les ordres locaux (update, retarget, quit…) n'en font pas partie :
# un faux serveur ne peut donc pas déclencher de mise à jour ni rien lancer sur la machine.
NET_TYPES = {"welcome", "users", "chat", "chat_gone", "profile", "offer", "accept", "decline", "cancel", "gone",
             "p2p", "relay", "ka", "seen", "shares_get", "shares", "share_dl"}
SHARES_MAX = 200  # fichiers partagés annoncés au plus (la liste tient dans un message de contrôle)
CONFIG = Path.home() / ".buakela_ngai.json"
# Annuaire : le serveur y publie son adresse du moment, les clients la lisent ("auto").
DIRECTORY = "https://ntfy.sh/buakela-ngai-3112fcbcaf9aa8e4"
ADDR_RE = re.compile(r"^[\w.-]+:\d{1,5}$")
TUNNEL_RETRY = 5
CHAT_MAX = 4000  # caractères par message
AVATAR_MAX = 60_000  # photo de profil : PNG en base64 (80 px ≈ 10 Ko)
INSTANCE = uuid.uuid4().hex  # identité de ce serveur : un vieux tunnel qui pointe encore ici ne compte pas comme "autre serveur"
RESERVE_CHECK = 30  # s : serveur en réserve, vérifie que le serveur actif répond toujours
REPUBLISH_EVERY = 300  # s : l'annuaire garde les messages 12 h, et le réseau peut ne pas être prêt au démarrage
SERVER_LOG = Path.home() / ".buakela_ngai_server.log"
P2P = os.environ.get("BUAKELA_NO_P2P") != "1"  # mode direct pair-à-pair (repli automatique sur le serveur)
LAN = P2P  # direct sur le même réseau local (TCP), essayé avant tout le reste


def send_json(sock, obj, lock=None):
    data = (json.dumps(obj) + "\n").encode()
    if lock:
        with lock:
            sock.sendall(data)
    else:
        sock.sendall(data)


def read_line_raw(sock):
    """Lit une ligne octet par octet, pour ne rien avaler du flux binaire qui suit."""
    buf = bytearray()
    while len(buf) < 4096:
        b = sock.recv(1)
        if not b:
            raise ConnectionError("connexion fermée")
        if b == b"\n":
            obj = json.loads(buf)
            if not isinstance(obj, dict):
                raise ValueError("message invalide")
            return obj
        buf += b
    raise ValueError("ligne trop longue")


def read_lines(sock, stop=None):
    """Messages JSON d'une connexion de contrôle, chacun limité à MAX_LINE octets.
    Avec stop : la socket a un délai de lecture, et on s'arrête dès que stop() est vrai (sous Windows,
    fermer une socket ne réveille pas un lecteur bloqué : il doit vérifier lui-même)."""
    buf = b""
    while True:
        try:
            d = sock.recv(65536)
        except socket.timeout:
            if stop is None or stop():
                raise
            continue
        if not d:
            return
        buf += d
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            obj = json.loads(line)
            if isinstance(obj, dict):
                yield obj
        if len(buf) > MAX_LINE:
            raise ValueError("message trop long")


def clean_text(s, limit):
    """Retire les caractères invisibles ou de contrôle (dont les inversions de sens d'écriture qui
    déguisent « photo‮gpj.exe » en « photoexe.jpg »)."""
    s = "".join(ch for ch in str(s) if unicodedata.category(ch)[0] != "C")
    return s.strip()[:limit]


def safe_file_name(name):
    """Nom de fichier venu du réseau : jamais de chemin, jamais de caractère caché."""
    return clean_text(os.path.basename(str(name).replace("\\", "/")), NAME_MAX) or "fichier"


DANGEROUS_EXT = {".exe", ".bat", ".cmd", ".com", ".scr", ".pif", ".msi", ".lnk", ".ps1", ".vbs", ".js", ".jar",
                 ".apk", ".hta", ".reg", ".dll", ".sh", ".appimage", ".deb"}


def is_dangerous(name):
    return os.path.splitext(name.lower())[1] in DANGEROUS_EXT


def set_send_timeout(sock, seconds):
    """Délai d'envoi au niveau du système, sans toucher à la lecture (qui peut rester longtemps muette)."""
    val = struct.pack("I", seconds * 1000) if sys.platform == "win32" else struct.pack("ll", seconds, 0)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, val)
    except OSError:
        pass


# ---------------------------------------------------------------- relais
class Relay:
    def __init__(self, port=PORT, host="0.0.0.0"):
        self.srv = socket.create_server((host, port), reuse_port=False)
        self.port = self.srv.getsockname()[1]
        self.lock = threading.Lock()
        self.users = {}       # pseudo -> (socket, verrou d'écriture)
        self.offers = {}      # id -> (expéditeur, destinataire)
        self.accepted = set()  # offres acceptées : leur coupure est gérée par le transfert lui-même
        self.waiting = {}     # id -> (rôle, socket, Event)
        self.avatars = {}     # pseudo -> photo de profil (PNG base64)
        self.devs = {}        # pseudo -> identifiant secret de l'appareil (reconnexion = même personne)
        self.conns = 0        # connexions ouvertes

    def serve_forever(self):
        while True:
            try:
                conn, _ = self.srv.accept()
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:  # connexion coupée pendant l'accueil : on ignore, le serveur continue
                time.sleep(0.05)
                continue
            with self.lock:
                full = self.conns >= MAX_CONNS
                if not full:
                    self.conns += 1
            if full:
                conn.close()
                continue
            threading.Thread(target=self._handle_counted, args=(conn,), daemon=True).start()

    def _handle_counted(self, conn):
        try:
            self._handle(conn)
        finally:
            with self.lock:
                self.conns -= 1

    def start(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def _send_to(self, nick, obj):
        with self.lock:
            u = self.users.get(nick)
        if not u:
            return False
        try:
            send_json(u[0], obj, u[1])
            return True
        except OSError:
            try:
                u[0].close()  # client qui ne lit plus : on le déconnecte
            except OSError:
                pass
            return False

    def _broadcast_users(self):
        with self.lock:
            names = sorted(self.users)
            targets = list(self.users.values())
        for s, l in targets:
            try:
                send_json(s, {"t": "users", "list": names}, l)
            except OSError:
                pass

    def _handle(self, conn):
        try:
            conn.settimeout(HELLO_TIMEOUT)
            first = read_line_raw(conn)
            conn.settimeout(None)
        except (OSError, ValueError):
            conn.close()
            return
        if first.get("t") == "hello":
            self._control(conn, first)
        elif first.get("t") == "data":
            self._data(conn, first)
        elif first.get("t") == "ping":  # "un serveur BUAKELA tourne-t-il ici ?"
            try:
                send_json(conn, {"t": "pong", "id": INSTANCE, "v": VERSION, "pid": os.getpid(), "kind": "pc"})
            except OSError:
                pass
            conn.close()
        else:
            conn.close()

    def _control(self, conn, hello):
        base = clean_text(hello.get("nick", ""), 32) or "anonyme"
        dev = hello.get("dev")
        dev = dev if isinstance(dev, str) and ID_RE.fullmatch(dev) else None
        set_send_timeout(conn, SEND_TIMEOUT)
        wlock = threading.Lock()
        stale, dropped = None, []
        with self.lock:
            if dev and base in self.users and self.devs.get(base) == dev:
                # le même appareil revient (réseau coupé) avant que l'ancienne liaison soit morte : il reprend sa place
                stale = self.users.pop(base)[0]
                dropped = self._drop_offers(base)
            nick, n = base, 2
            while nick in self.users:
                nick, n = f"{base} ({n})", n + 1
            self.users[nick] = (conn, wlock)
            self.devs[nick] = dev
        if stale is not None:
            try:
                stale.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self._tell_gone(dropped)
        try:
            send_json(conn, {"t": "welcome", "nick": nick}, wlock)
            threading.Thread(target=self._pinger, args=(conn, wlock), daemon=True).start()
            self._broadcast_users()
            with self.lock:
                profiles = list(self.avatars.items())
            for who, av in profiles:
                send_json(conn, {"t": "profile", "nick": who, "avatar": av}, wlock)
            ka_seen = False
            for msg in read_lines(conn):
                if msg.get("t") == "ka":  # battement de cœur : on répond, et un client muet trop longtemps sera fermé
                    if not ka_seen:
                        ka_seen = True
                        conn.settimeout(KA_DEAD)
                    send_json(conn, {"t": "ka"}, wlock)
                    continue
                self._route(nick, msg)
        except (OSError, ValueError):
            pass
        finally:
            dropped = []
            with self.lock:
                mine = self.users.get(nick, (None,))[0] is conn  # sinon : place déjà reprise par la reconnexion
                if mine:
                    self.users.pop(nick, None)
                    self.avatars.pop(nick, None)
                    self.devs.pop(nick, None)
                    dropped = self._drop_offers(nick)
            conn.close()
            if mine:
                self._broadcast_users()
                self._tell_gone(dropped)

    def _drop_offers(self, nick):
        """Offres où nick est l'un des deux (appelé avec le verrou) -> [(id, celui qui reste, nick)]."""
        out = []
        for k, (a, b) in list(self.offers.items()):
            if nick in (a, b):
                self.offers.pop(k, None)
                if k not in self.accepted:
                    out.append((k, b if a == nick else a, nick))
                self.accepted.discard(k)
        return out

    def _tell_gone(self, dropped):
        """Sans ce message, l'expéditeur restait « en attente d'acceptation » pour toujours et ne renvoyait
        jamais l'offre quand le destinataire revenait."""
        for oid, other, who in dropped:
            self._send_to(other, {"t": "gone", "id": oid, "who": who})

    def _pinger(self, conn, wlock):
        """Le serveur relance chaque client : un téléphone en veille est réveillé par le message et répond."""
        while True:
            time.sleep(KA_EVERY)
            with self.lock:
                if not any(c is conn for c, _ in self.users.values()):
                    return
            try:
                send_json(conn, {"t": "ka", "q": 1}, wlock)
            except OSError:
                return

    def _route(self, nick, msg):
        t, to, oid = msg.get("t"), msg.get("to"), msg.get("id")
        if t == "profile":
            av = msg.get("avatar")
            if isinstance(av, str) and len(av) <= AVATAR_MAX:
                with self.lock:
                    self.avatars[nick] = av
                    targets = [n for n in self.users if n != nick]
                for n in targets:
                    self._send_to(n, {"t": "profile", "nick": nick, "avatar": av})
            return
        if t == "chat":
            text = msg.get("text")
            if isinstance(text, str) and text.strip() and isinstance(to, str):
                out = {"t": "chat", "from": nick, "text": text[:CHAT_MAX]}
                mid = msg.get("mid")
                if isinstance(mid, str) and ID_RE.fullmatch(mid):
                    out["mid"] = mid  # permet l'accusé de lecture
                if not self._send_to(to, out):
                    self._send_to(nick, {"t": "chat_gone", "who": to})
            return
        if t in ("shares_get", "shares", "share_dl"):  # fichiers partagés sur le profil (demande, liste, téléchargement)
            rid = msg.get("rid")
            if not isinstance(to, str) or not isinstance(rid, str) or not ID_RE.fullmatch(rid):
                return
            out = {"t": t, "from": nick, "rid": rid}
            if t == "shares":
                items = msg.get("list")
                if not isinstance(items, list):
                    return
                out["list"] = [{"sid": i["sid"], "name": safe_file_name(i.get("name", "")), "size": i["size"]}
                               for i in items[:SHARES_MAX] if isinstance(i, dict) and isinstance(i.get("sid"), str)
                               and ID_RE.fullmatch(i["sid"]) and isinstance(i.get("size"), int) and i["size"] >= 0]
            elif t == "share_dl":
                sid = msg.get("sid")
                if not isinstance(sid, str) or not ID_RE.fullmatch(sid):
                    return
                out["sid"] = sid
            if not self._send_to(to, out) and t != "shares":
                self._send_to(nick, {"t": "chat_gone", "who": to})
            return
        if t == "seen":  # accusé de lecture : « nick a vu ces messages »
            ids = msg.get("ids")
            if isinstance(to, str) and isinstance(ids, list):
                ids = [i for i in ids[:200] if isinstance(i, str) and ID_RE.fullmatch(i)]
                if ids:
                    self._send_to(to, {"t": "seen", "from": nick, "ids": ids})
            return
        if t not in ("offer", "accept", "decline", "cancel", "p2p", "relay") or not isinstance(oid, str) \
                or not ID_RE.fullmatch(oid) or not isinstance(to, str):
            return
        if t == "offer":
            size = msg.get("size")
            if not isinstance(size, int) or size < 0:
                return
            msg = dict(msg, name=safe_file_name(msg.get("name", "")))
            with self.lock:
                if to not in self.users:  # personne à prévenir : pas de tuyau ouvert pour rien
                    pass
                else:
                    if len(self.offers) >= MAX_OFFERS:
                        old = next(iter(self.offers))
                        self.offers.pop(old)
                        self.accepted.discard(old)
                    self.offers[oid] = (nick, to)
        else:
            with self.lock:
                pair = self.offers.get(oid)
            if not pair or nick not in pair:
                return
        if t in ("decline", "cancel"):
            with self.lock:
                self.offers.pop(oid, None)
                self.accepted.discard(oid)
        elif t == "accept":
            with self.lock:
                self.accepted.add(oid)
        fwd = dict(msg, **{"from": nick})
        if not self._send_to(to, fwd):
            self._send_to(nick, {"t": "gone", "id": oid, "who": to})

    def _data(self, conn, hdr):
        oid, role = hdr.get("id"), hdr.get("role")
        with self.lock:
            # l'id (uuid aléatoire) n'est connu que des deux pairs ; le destinataire ouvre son canal avant même d'accepter
            if oid not in self.offers or role not in ("send", "recv"):
                conn.close()
                return
            other = self.waiting.pop(oid, None)
            if other is None:
                ev = threading.Event()
                self.waiting[oid] = (role, conn, ev)
            else:
                self.offers.pop(oid, None)
                self.accepted.discard(oid)
        if other is None:
            if not ev.wait(PAIR_TIMEOUT):
                with self.lock:
                    self.waiting.pop(oid, None)
                conn.close()
            return  # l'autre thread fait le tuyau
        o_role, o_conn, o_ev = other
        if o_role == role:
            conn.close(); o_conn.close(); o_ev.set()
            return
        o_ev.set()
        a, b = (conn, o_conn) if role == "send" else (o_conn, conn)
        a.settimeout(DATA_IDLE)  # l'expéditeur doit envoyer sans cesse ; le destinataire, lui, attend la fin
        t = threading.Thread(target=pipe, args=(b, a), daemon=True)
        t.start()
        pipe(a, b)
        t.join()
        a.close(); b.close()


def pipe(src, dst):
    try:
        while True:
            d = src.recv(CHUNK)
            if not d:
                break
            dst.sendall(d)  # bloquant : contre-pression, mémoire constante
    except OSError:
        pass
    try:
        dst.shutdown(socket.SHUT_WR)
    except OSError:
        pass


# ---------------------------------------------------------------- client
class Client:
    """on_event(msg) est appelé depuis des threads réseau."""

    def __init__(self, host, port, nick, on_event, dev=None):
        self.host, self.port, self.on_event = host, port, on_event
        self.sock = socket.create_connection((host, port), timeout=10)
        self.sock.settimeout(None)
        self.wlock = threading.Lock()
        self.pending = {}  # id -> chemin du fichier proposé
        self.signals = {}  # id -> file des messages p2p/relay d'un transfert reçu
        self.receiving, self.part_locks = {}, {}  # chemin -> réception en cours / verrou du .part
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        send_json(self.sock, {"t": "hello", "nick": nick, **({"dev": dev} if dev else {})}, self.wlock)
        self.nick = nick
        self.last_rx = time.monotonic()
        self.ka_ok = False  # le serveur répond aux battements (serveurs récents)
        self.closed = False
        threading.Thread(target=self._reader, daemon=True).start()
        threading.Thread(target=self._keepalive, daemon=True).start()

    def _keepalive(self):
        """Ligne coupée sans prévenir (tunnel, box, Wi-Fi endormi) : on le détecte et on force la reconnexion."""
        while not self.closed:
            time.sleep(KA_EVERY)
            try:
                send_json(self.sock, {"t": "ka"}, self.wlock)
            except OSError:
                self.close()
                return
            if self.ka_ok and time.monotonic() - self.last_rx > KA_DEAD:
                self.close()
                return

    def _reader(self):
        try:
            self.sock.settimeout(READ_POLL)
            for msg in read_lines(self.sock, stop=lambda: self.closed):
                self.last_rx = time.monotonic()
                if msg.get("t") == "ka":
                    self.ka_ok = True
                    if msg.get("q"):  # relance du serveur : on répond (pas de réponse à une réponse)
                        send_json(self.sock, {"t": "ka"}, self.wlock)
                    continue
                if msg.get("t") not in NET_TYPES:
                    continue  # ordre local (update, retarget…) ou inconnu : jamais accepté du réseau
                if "id" in msg and not (isinstance(msg["id"], str) and ID_RE.fullmatch(msg["id"])):
                    continue
                if msg.get("t") == "welcome":
                    self.nick = clean_text(msg.get("nick", self.nick), 40) or self.nick
                if msg.get("t") == "accept" and msg.get("id") in self.pending:
                    path = self.pending.pop(msg["id"])
                    offset = msg.get("offset", 0)
                    if not isinstance(offset, int) or not 0 <= offset <= os.path.getsize(path):
                        offset = 0  # valeur reçue du réseau : on ne lui fait pas confiance
                    threading.Thread(target=self._send_flow,
                                     args=(msg, path, offset), daemon=True).start()
                if msg.get("t") in ("p2p", "relay"):
                    q = self.signals.get(msg.get("id"))
                    if q:
                        q.put(msg)
                    continue
                if msg.get("t") in ("decline", "gone"):
                    self.pending.pop(msg.get("id"), None)
                self.on_event(msg)
        except (OSError, ValueError):
            pass
        self.on_event({"t": "disconnected"})

    def close(self):
        self.closed = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)  # réveille le lecteur bloqué, même sur une ligne morte
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass

    def offer(self, to, path, fid=None, rid=None, name=None):
        """fid : identifiant secret et stable du fichier, le même à chaque renvoi -> le destinataire reprend
        sans redemander (personne d'autre ne le connaît, donc personne ne peut détourner la reprise).
        rid : réponse à une demande de téléchargement d'un fichier partagé (le destinataire l'accepte tout seul)."""
        oid = uuid.uuid4().hex
        self.pending[oid] = path
        msg = {"t": "offer", "id": oid, "to": to, "name": name or os.path.basename(path), "size": os.path.getsize(path)}
        if fid:
            msg["fid"] = fid
        if rid:
            msg["rid"] = rid
        send_json(self.sock, msg, self.wlock)
        return oid

    def set_avatar(self, b64):
        self._send({"t": "profile", "avatar": b64})

    def chat(self, to, text):
        """Envoie un message ; renvoie son identifiant (pour l'accusé de lecture)."""
        mid = uuid.uuid4().hex
        self._send({"t": "chat", "to": to, "text": text[:CHAT_MAX], "mid": mid})
        return mid

    def shares_get(self, to):
        """Demande la liste des fichiers partagés de quelqu'un ; renvoie l'identifiant de la demande."""
        rid = uuid.uuid4().hex
        self._send({"t": "shares_get", "to": to, "rid": rid})
        return rid

    def shares(self, to, rid, items):
        self._send({"t": "shares", "to": to, "rid": rid, "list": items[:SHARES_MAX]})

    def share_dl(self, to, sid):
        rid = uuid.uuid4().hex
        self._send({"t": "share_dl", "to": to, "sid": sid, "rid": rid})
        return rid

    def seen(self, to, ids):
        self._send({"t": "seen", "to": to, "ids": list(ids)[:200]})

    def decline(self, oid, to):
        send_json(self.sock, {"t": "decline", "id": oid, "to": to}, self.wlock)

    def _send(self, obj):
        send_json(self.sock, obj, self.wlock)

    def accept(self, offer, save_path):
        """Reçoit dans un thread. Si un .part d'un envoi coupé existe, on reprend à sa taille."""
        q = queue.Queue()
        self.signals[offer["id"]] = q
        threading.Thread(target=self._recv_flow, args=(offer, save_path, q), daemon=True).start()

    def stop_receiving(self, save_path):
        """Arrête la réception vers ce fichier (bouton ✕) : la boucle le voit en moins d'une seconde."""
        d = self.receiving.pop(save_path, None)
        if d is not None:
            try:
                d.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def _recv_flow(self, offer, save_path, q):
        """Annonce nos adresses directes ; l'expéditeur répond "p2p" (direct) ou "relay" (serveur)."""
        old = self.receiving.get(save_path)
        if old is not None:  # coupure sans fermeture (Wi-Fi coupé) : l'ancienne réception attend encore, on l'arrête
            self.receiving.pop(save_path, None)  # sous Windows, shutdown ne réveille pas toujours recv : elle le verra ici
            try:
                old.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        with self.part_locks.setdefault(save_path, threading.Lock()):  # jamais deux écritures dans le même .part
            self._recv_locked(offer, save_path, q)

    def _recv_locked(self, offer, save_path, q):
        part = save_path + ".part"
        offset = os.path.getsize(part) if os.path.exists(part) else 0
        if offset > int(offer["size"]):
            offset = 0
        oid, total, sock, lan = offer["id"], int(offer["size"]), None, None
        try:
            cands = []
            if P2P:
                sock = p2p.make_socket()
                cands = p2p.candidates(sock)
            acc = {"t": "accept", "id": oid, "to": offer["from"], "offset": offset, "cands": cands}
            lan, tcp = lan_listen(oid, q)
            if tcp:
                acc["tcp"] = tcp  # même Wi-Fi : l'expéditeur se connecte directement ici (vitesse du réseau local)
            self._send(acc)
            msg = q.get(timeout=PAIR_TIMEOUT)
            if msg["t"] == "p2p" and sock:
                try:
                    self._recv_direct(sock, msg, offer, save_path, offset, q)
                    return
                except p2p.DirectUnavailable:
                    msg = q.get(timeout=PAIR_TIMEOUT)  # l'expéditeur va annoncer le repli
            if msg["t"] == "tcp":
                d, how = msg["sock"], "direct (Wi-Fi)"
            elif msg["t"] == "relay":
                d, how = self._data_sock(oid, "recv"), ""
            else:
                raise ConnectionError("négociation impossible")
            self.receiving[save_path] = d
            try:
                self._recv_file(d, offer, save_path, offset, how)
            finally:
                if self.receiving.get(save_path) is d:
                    self.receiving.pop(save_path, None)
        except (OSError, queue.Empty) as e:
            self._progress(oid, offset, total, "fail", str(e) or "délai dépassé")
        finally:
            self.signals.pop(oid, None)
            if sock:
                sock.close()
            if lan:
                lan.close()

    def _recv_direct(self, sock, msg, offer, save_path, offset, q):
        oid, total = offer["id"], int(offer["size"])
        part = save_path + ".part"
        with open(part, "ab" if offset else "wb") as f:
            p2p.recv_direct(sock, p2p.valid_cands(msg.get("cands")), oid, f, offset, total,
                            lambda n: self._progress(oid, n, total, "run", "direct"),
                            stop=lambda: not q.empty())
        os.replace(part, save_path)
        self._progress(oid, total, total, "done", save_path)

    def _send_flow(self, msg, path, offset):
        """Essaie le direct si le destinataire a donné ses adresses, sinon (ou en cas d'échec) le serveur."""
        oid, peer, total = msg["id"], msg["from"], os.path.getsize(path)
        d = lan_connect(oid, msg.get("tcp"))
        if d:
            self._send_file(oid, path, offset, d, "direct (Wi-Fi)")
            return
        cands = p2p.valid_cands(msg.get("cands"))
        if P2P and cands:
            sock = p2p.make_socket()
            try:
                self._send({"t": "p2p", "id": oid, "to": peer, "cands": p2p.candidates(sock)})
                with open(path, "rb") as f:
                    f.seek(offset)
                    p2p.send_direct(sock, cands, oid, f, offset,
                                    lambda n: self._progress(oid, n, total, "run", "direct"))
                self._progress(oid, total, total, "done")
                return
            except p2p.DirectUnavailable:
                pass  # repli sur le serveur ci-dessous
            except OSError as e:
                self._progress(oid, offset, total, "fail", str(e))  # coupure en cours : reprise via l'interface
                return
            finally:
                sock.close()
        try:
            self._send({"t": "relay", "id": oid, "to": peer})
        except OSError as e:
            self._progress(oid, offset, total, "fail", str(e))
            return
        self._send_file(oid, path, offset)

    def _data_sock(self, oid, role):
        d = socket.create_connection((self.host, self.port), timeout=PAIR_TIMEOUT)
        send_json(d, {"t": "data", "id": oid, "role": role})
        return d

    def _progress(self, oid, done, total, state, extra=""):
        self.on_event({"t": "progress", "id": oid, "done": done,
                       "total": total, "state": state, "info": extra})

    def _send_file(self, oid, path, offset=0, d=None, how=""):
        total = os.path.getsize(path)
        sent, last = offset, 0.0
        try:
            d = d or self._data_sock(oid, "send")
            with d, open(path, "rb") as f:
                f.seek(offset)
                while chunk := f.read(CHUNK):
                    d.sendall(chunk)
                    sent += len(chunk)
                    if time.monotonic() - last > 0.1:
                        last = time.monotonic()
                        self._progress(oid, sent, total, "run", how)
                # Pas de demi-fermeture : à travers le tunnel, la « fin » pouvait doubler les derniers octets
                # (fichier reçu incomplet de 4 octets). Le destinataire compte les octets et répond OK.
                d.settimeout(ACK_TIMEOUT)
                ok = d.recv(16)  # accusé de réception du destinataire
            if ok.startswith(b"OK"):
                self._progress(oid, sent, total, "done")
            else:
                self._progress(oid, sent, total, "fail", "le destinataire n'a pas tout reçu")
        except OSError as e:
            self._progress(oid, sent, total, "fail", str(e))

    def _recv_file(self, d, offer, save_path, offset=0, how=""):
        oid, total = offer["id"], int(offer["size"])
        part = save_path + ".part"
        got, last, idle = offset, 0.0, 0
        try:
            with d, open(part, "ab" if offset else "wb") as f:
                d.settimeout(1)  # on vérifie chaque seconde qu'une reprise ne nous a pas remplacés
                while got < total:
                    try:
                        chunk = d.recv(min(CHUNK, total - got))
                    except socket.timeout:
                        idle += 1
                        if idle >= PAIR_TIMEOUT or self.receiving.get(save_path) is not d:
                            break
                        continue
                    idle = 0
                    if not chunk:
                        break
                    f.write(chunk)
                    got += len(chunk)
                    if time.monotonic() - last > 0.1:
                        last = time.monotonic()
                        self._progress(oid, got, total, "run", how)
                if got == total:
                    d.settimeout(PAIR_TIMEOUT)
                    d.sendall(b"OK")
            if got != total:
                raise ConnectionError("transfert interrompu")
            os.replace(part, save_path)
            self._progress(oid, got, total, "done", save_path)
        except OSError as e:
            # le .part est gardé : le prochain envoi du même fichier reprendra ici
            self._progress(oid, got, total, "fail", str(e))


LAN_CONNECT = 2  # s pour joindre l'autre appareil sur le réseau local, sinon on passe par internet


def lan_listen(oid, q):
    """Destinataire : écoute une connexion directe du même réseau local. La socket validée arrive dans q ({"t": "tcp"})."""
    if not LAN:
        return None, []
    try:
        ip = p2p.local_ip()
        srv = socket.create_server(("0.0.0.0", 0))
    except OSError:
        return None, []
    srv.settimeout(PAIR_TIMEOUT)

    def wait():
        with srv:
            for _ in range(8):  # quelques essais : un inconnu du réseau ne bloque pas l'attente
                try:
                    c, _ = srv.accept()
                except OSError:
                    return  # délai dépassé, ou fermé : le transfert passe par un autre chemin
                try:
                    c.settimeout(5)
                    h = read_line_raw(c)
                    if h.get("t") == "data" and h.get("id") == oid:  # seul l'expéditeur connaît cet id secret
                        send_json(c, {"t": "go", "id": oid})
                        c.settimeout(PAIR_TIMEOUT)
                        q.put({"t": "tcp", "sock": c})
                        return
                except (OSError, ValueError):
                    pass
                c.close()

    threading.Thread(target=wait, daemon=True).start()
    return srv, [[ip, srv.getsockname()[1]]]


def lan_connect(oid, raw):
    """Expéditeur : socket directe vers le destinataire s'il est sur le même réseau local, sinon None."""
    for addr in p2p.valid_cands(raw):
        try:
            d = socket.create_connection(addr, timeout=LAN_CONNECT)
        except OSError:
            continue
        try:
            d.settimeout(5)
            send_json(d, {"t": "data", "id": oid, "role": "send"})
            r = read_line_raw(d)  # on attend sa réponse : même adresse privée chez un autre appareil -> pas d'envoi
            if r.get("t") == "go" and r.get("id") == oid:
                d.settimeout(PAIR_TIMEOUT)
                return d
        except (OSError, ValueError):
            pass
        d.close()
    return None


def human(n):
    for unit in ("o", "Ko", "Mo", "Go"):
        if n < 1024 or unit == "Go":
            return f"{n:.0f} {unit}" if unit == "o" else f"{n:.1f} {unit}"
        n /= 1024


def parse_addr(text):
    host, _, port = text.strip().rpartition(":")
    if not host:
        return text.strip(), PORT
    return host, int(port)


# ---------------------------------------------------------------- annuaire + tunnel
def publish_address(addr):
    urllib.request.urlopen(urllib.request.Request(DIRECTORY, addr.encode(), method="POST"), timeout=10).read()


def lookup_address():
    """Dernière adresse publiée par le serveur (validée : elle vient d'internet)."""
    with urllib.request.urlopen(DIRECTORY + "/json?poll=1&since=12h", timeout=10) as r:
        lines = r.read().decode(errors="replace").splitlines()
    msgs = [json.loads(l).get("message", "").strip() for l in lines if l.strip()]
    msgs = [m for m in msgs if ADDR_RE.match(m)]
    if not msgs:
        raise OSError("serveur éteint (aucune adresse publiée)")
    return parse_addr(msgs[-1])


def _tunnel_key(log):
    """Le tunnel gratuit exige une clé SSH (n'importe laquelle) : on en crée une, sans mot de passe."""
    key = Path.home() / ".buakela_ngai_key"
    if not key.exists():
        r = subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)],
                           capture_output=True, text=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        log("Clé du tunnel créée" if key.exists() else f"ssh-keygen a échoué : {r.stdout}{r.stderr}")
    return key


def run_tunnel(port, log):
    # shortcut: tunnel gratuit pinggy = adresse qui change toutes les 60 min (coupe les envois en cours) ; passer à un VPS pour une vraie adresse fixe
    key = _tunnel_key(log)
    cmd = ["ssh", "-T", "-i", str(key), "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
           "-o", "StrictHostKeyChecking=accept-new", "-o", "ServerAliveInterval=30",
           "-o", "ExitOnForwardFailure=yes", "-p", "443", f"-R0:127.0.0.1:{port}", "tcp@a.pinggy.io"]
    while True:
        try:
            p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True, errors="replace",
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            for line in p.stdout:
                log("tunnel:", line.strip()[:200])
                m = re.search(r"tcp://([\w.-]+:\d+)", line)
                if m:
                    threading.Thread(target=_keep_published, args=(p, m.group(1), log), daemon=True).start()
            p.wait()
            log("Tunnel fermé, relance…")
        except OSError as e:
            log(f"Tunnel impossible (OpenSSH installé ?) : {e}")
        time.sleep(TUNNEL_RETRY)


def local_server_info(port=PORT):
    """Version et processus du serveur de CE PC (pour le relancer après une mise à jour)."""
    return server_info("127.0.0.1", port, 3)


def server_info(host, port, timeout=8):
    """Réponse du serveur BUAKELA à cette adresse (id, version, sorte d'appareil), ou None si aucun ne répond."""
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            s.settimeout(timeout)
            send_json(s, {"t": "ping"})
            r = read_line_raw(s)
            return r if r.get("t") == "pong" else None
    except (OSError, ValueError):
        return None


def is_phone_server(info):
    """Serveur sur téléphone ? (Android 1.5.0 ne le disait pas, mais seul un PC donne son « pid »)."""
    return info.get("kind") == "phone" or "pid" not in info


def server_id(host, port, timeout=8):
    """Identité du serveur BUAKELA qui répond à cette adresse, ou None si aucun ne répond."""
    r = server_info(host, port, timeout)
    return str(r.get("id")) if r else None


def _other_server(addr):
    """Adresse d'un AUTRE serveur actif publié dans l'annuaire, sinon None."""
    try:
        other = lookup_address()
    except (OSError, ValueError):
        return None
    info = server_info(*other)
    # un téléphone serveur laisse la place à un PC : on peut le tuer à tout moment (mémoire effacée, batterie)
    return other if info and str(info.get("id")) != INSTANCE and not is_phone_server(info) else None


def _keep_published(p, addr, log):
    """Republie l'adresse tant que le tunnel vit, et réessaie si l'annuaire est injoignable.
    Si un autre PC serveur est déjà actif, on ne publie pas : tout le monde reste sur le même serveur."""
    while p.poll() is None:
        try:
            other = _other_server(addr)
            if other:
                log(f"Un autre serveur est déjà actif ({other[0]}:{other[1]}) : ce PC reste en réserve")
                wait = RESERVE_CHECK  # en réserve : on vérifie souvent, pour prendre le relais vite s'il s'éteint
            else:
                publish_address(addr)
                log(f"Adresse publiée : {addr}")
                wait = REPUBLISH_EVERY
        except OSError as e:
            log(f"Annuaire injoignable ({e}), nouvel essai dans 10 s")
            wait = 10
        for _ in range(wait):
            if p.poll() is not None:
                return
            time.sleep(1)


def _server_log():
    """Console si présente, sinon fichier (l'exe fenêtré n'a pas de console)."""
    if sys.stdout and not getattr(sys, "frozen", False):  # l'exe (lancé par l'app ou par Windows) écrit toujours dans le fichier
        return lambda *a: print(*a, flush=True)
    SERVER_LOG.write_text("", encoding="utf-8")
    lock = threading.Lock()

    def log(*a):
        with lock, open(SERVER_LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + " ".join(map(str, a)) + "\n")
    return log


def server_running(port=PORT):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
        return True
    except OSError:
        return False


def _self_cmd():
    if getattr(sys, "frozen", False):
        return [sys.executable, "--server"]
    return [sys.executable, os.path.abspath(__file__), "--server"]


def start_background_server():
    kw = ({"creationflags": subprocess.DETACHED_PROCESS} if sys.platform == "win32"
          else {"start_new_session": True})  # Linux : le serveur survit à la fermeture de la fenêtre
    subprocess.Popen(_self_cmd(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, close_fds=True, **kw)


def register_startup(name="BUAKELA NGAI", args=("--server",)):
    """Lancement à chaque démarrage de Windows (seulement pour le .exe) : le serveur, ou la fenêtre cachée."""
    if not getattr(sys, "frozen", False):
        return
    if sys.platform != "win32":  # Linux : démarrage automatique de la session graphique
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        d = Path.home() / ".config" / "autostart"
        d.mkdir(parents=True, exist_ok=True)
        cmd = " ".join(f'"{a}"' for a in [sys.executable, *args])
        (d / f"{slug}.desktop").write_text(
            f"[Desktop Entry]\nType=Application\nName={name}\nExec={cmd}\nX-GNOME-Autostart-enabled=true\n",
            encoding="utf-8")
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run",
                        0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, name, 0, winreg.REG_SZ, subprocess.list2cmdline([sys.executable, *args]))


if __name__ == "__main__":
    if "--server" in sys.argv:
        port = next((int(a) for a in sys.argv[1:] if a.isdigit()), PORT)  # ordre des options libre
        try:
            r = Relay(port, "127.0.0.1")
        except OSError:  # un serveur tourne déjà (lancé par Windows ou par la fenêtre) : on s'arrête sans message
            sys.exit(0)  # (et sans vider le journal du serveur qui tourne)
        log = _server_log()
        sys.excepthook = lambda *e: log("ERREUR :", "".join(__import__("traceback").format_exception(*e)))
        threading.excepthook = lambda a: log("ERREUR (thread) :", "".join(
            __import__("traceback").format_exception(a.exc_type, a.exc_value, a.exc_traceback)))
        log(f"Relais en écoute sur le port {r.port}")
        if "--no-tunnel" not in sys.argv:
            threading.Thread(target=run_tunnel, args=(port, log), daemon=True).start()
        r.serve_forever()
    else:
        from gui import main
        main()
