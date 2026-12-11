"""Transfert direct pair-à-pair, comme BitTorrent : le serveur ne sert qu'au rendez-vous.

STUN -> adresse publique ; perçage UDP (les deux PC s'envoient des paquets en même temps) ;
puis QUIC (fiable, chiffré, contrôle de congestion) sur la même socket UDP.
"""
import datetime
import ipaddress
import os
import socket
import ssl
import struct
import time

from aioquic.buffer import Buffer
from aioquic.quic.configuration import QuicConfiguration
from aioquic.quic.connection import QuicConnection
from aioquic.quic.events import ConnectionTerminated, HandshakeCompleted, StreamDataReceived
from aioquic.quic.packet import pull_quic_header
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

STUN_SERVERS = [("stun.cloudflare.com", 3478), ("stun1.l.google.com", 19302), ("stun.l.google.com", 19302)]
STUN_TIMEOUT = 1.5
HANDSHAKE_TIMEOUT = 12
PUNCH = b"\x00BKN-PUNCH:"
ALPN = ["buakela"]
WINDOW = 8 * 1024 * 1024   # octets envoyés non acquittés : mémoire bornée même pour 3 Go
CHUNK = 256 * 1024
MAX_CANDS = 4


class DirectUnavailable(OSError):
    """La connexion directe n'a pas pu s'établir : on repasse par le serveur."""


def make_socket():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("0.0.0.0", 0))
    if hasattr(socket, "SIO_UDP_CONNRESET"):
        s.ioctl(socket.SIO_UDP_CONNRESET, False)  # Windows : ignorer les ICMP "port injoignable"
    return s


def stun_mapped(sock):
    """Adresse publique (ip, port) de cette socket vue depuis internet, ou None."""
    for host, port in STUN_SERVERS:
        tid = os.urandom(12)
        try:
            sock.sendto(struct.pack("!HHI", 1, 0, 0x2112A442) + tid, (host, port))
            end = time.time() + STUN_TIMEOUT
            while time.time() < end:
                sock.settimeout(max(0.01, end - time.time()))
                data, _ = sock.recvfrom(2048)
                if data[8:20] == tid:
                    return _xor_mapped(data)
        except OSError:
            continue
    return None


def _xor_mapped(data):
    i = 20
    while i + 4 <= len(data):
        t, n = struct.unpack("!HH", data[i:i + 4])
        v = data[i + 4:i + 4 + n]
        if t == 0x20 and len(v) >= 8 and v[1] == 1:
            port = struct.unpack("!H", v[2:4])[0] ^ 0x2112
            ip = ".".join(str(b ^ m) for b, m in zip(v[4:8], b"\x21\x12\xa4\x42"))
            return ip, port
        i += 4 + n + (-n % 4)
    return None


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    with s:
        s.connect(("192.0.2.1", 80))  # UDP : aucun paquet envoyé, choisit juste l'interface
        return s.getsockname()[0]


def candidates(sock):
    port = sock.getsockname()[1]
    cands = []
    mapped = stun_mapped(sock)
    if mapped:
        cands.append([mapped[0], mapped[1]])
    try:
        cands.append([local_ip(), port])  # même réseau local
    except OSError:
        pass
    return cands


def valid_cands(raw):
    """Les candidats viennent du réseau : IPv4 + port valides seulement."""
    out = []
    for c in (raw if isinstance(raw, list) else [])[:MAX_CANDS]:
        try:
            ip, port = str(ipaddress.IPv4Address(c[0])), int(c[1])
        except (ValueError, TypeError, IndexError):
            continue
        a = ipaddress.IPv4Address(ip)
        if a.is_loopback or a.is_link_local or a.is_multicast or a.is_unspecified or a.is_reserved:
            continue  # jamais vers la machine elle-même ou des adresses spéciales (sondage du réseau local)
        if 0 < port < 65536:
            out.append((ip, port))
    return out


def _punch(sock, cands, oid, deadline, stop):
    """Les deux côtés s'envoient des paquets jusqu'à s'entendre. Renvoie (adresse, 1er paquet QUIC ou None)."""
    tag, last = PUNCH + oid.encode(), 0.0
    peers = {c[0] for c in cands}  # seules les adresses annoncées par le pair sont écoutées
    while time.time() < deadline:
        if stop():
            raise DirectUnavailable("annulé")
        if time.time() - last > 0.2:
            last = time.time()
            for c in cands:
                try:
                    sock.sendto(tag, c)
                except OSError:
                    pass
        sock.settimeout(0.05)
        try:
            data, addr = sock.recvfrom(65536)
        except (socket.timeout, OSError):
            continue
        if addr[0] not in peers:
            continue  # paquet d'un inconnu : ignoré (sinon il pourrait se faire passer pour le pair)
        if data == tag:
            for _ in range(3):
                sock.sendto(tag, addr)
            return addr, None
        if data and data[0] & 0xC0 == 0xC0:  # paquet QUIC initial : l'autre nous a déjà trouvés
            return addr, data
    raise DirectUnavailable("connexion directe impossible (pare-feu / NAT)")


def _pump(sock, conn):
    """Un tour de boucle QUIC : envoie, reçoit tout ce qui est arrivé, gère les minuteries."""
    for data, addr in conn.datagrams_to_send(now=time.time()):
        sock.sendto(data, addr)
    timer = conn.get_timer()
    sock.settimeout(0.02 if timer is None else min(0.02, max(0.001, timer - time.time())))
    try:
        for _ in range(256):
            data, addr = sock.recvfrom(65536)
            if data[:1] != b"\x00":
                conn.receive_datagram(data, addr, now=time.time())
            sock.settimeout(0)
    except (socket.timeout, BlockingIOError, OSError):
        pass
    timer = conn.get_timer()
    if timer is not None and time.time() >= timer:
        conn.handle_timer(now=time.time())
    for data, addr in conn.datagrams_to_send(now=time.time()):
        sock.sendto(data, addr)


def _config(is_client):
    cfg = QuicConfiguration(is_client=is_client, alpn_protocols=ALPN, idle_timeout=30.0,
                            max_data=32 * 1024 * 1024, max_stream_data=32 * 1024 * 1024)
    if is_client:
        cfg.verify_mode = ssl.CERT_NONE  # certificat jetable du pair ; le chiffrement reste actif
    else:
        cfg.certificate, cfg.private_key = _self_signed()
    return cfg


def _self_signed():
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "buakela")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=7)).sign(key, hashes.SHA256()))
    return cert, key


def send_direct(sock, cands, oid, f, offset, progress, stop=lambda: False):
    """Envoie f (déjà positionné à offset) au pair. DirectUnavailable si le direct ne s'établit pas."""
    deadline = time.time() + HANDSHAKE_TIMEOUT
    addr, _ = _punch(sock, cands, oid, deadline, stop)
    conn = QuicConnection(configuration=_config(True))
    conn.connect(addr, now=time.time())
    sid = conn.get_next_available_stream_id()
    ready = eof = False
    last = 0.0
    while True:
        _pump(sock, conn)
        while (ev := conn.next_event()) is not None:
            if isinstance(ev, HandshakeCompleted):
                ready = True
            elif isinstance(ev, StreamDataReceived) and ev.data.startswith(b"OK"):
                conn.close()
                _pump(sock, conn)
                return
            elif isinstance(ev, ConnectionTerminated):
                raise (OSError if ready else DirectUnavailable)(f"connexion directe fermée : {ev.reason_phrase}")
        if not ready:
            if time.time() > deadline:
                raise DirectUnavailable("poignée de main directe trop longue")
            continue
        sender = conn._streams[sid].sender if sid in conn._streams else None  # aioquic 1.9 : octets acquittés
        acked = sender._buffer_start if sender else 0
        inflight = (sender._buffer_stop - acked) if sender else 0
        while not eof and inflight < WINDOW:
            chunk = f.read(CHUNK)
            conn.send_stream_data(sid, chunk, end_stream=not chunk)
            eof = not chunk
            inflight += len(chunk)
        if time.time() - last > 0.1:
            last = time.time()
            progress(offset + acked)


def recv_direct(sock, cands, oid, f, offset, total, progress, stop=lambda: False):
    """Reçoit dans f jusqu'à total octets. DirectUnavailable si le direct ne s'établit pas."""
    deadline = time.time() + HANDSHAKE_TIMEOUT + 3
    addr, pkt = _punch(sock, cands, oid, deadline, stop)
    if pkt is None:
        pkt, addr = _first_quic(sock, deadline, stop)
    cfg = _config(False)
    header = pull_quic_header(Buffer(data=pkt), host_cid_length=cfg.connection_id_length)
    conn = QuicConnection(configuration=cfg, original_destination_connection_id=header.destination_cid)
    conn.receive_datagram(pkt, addr, now=time.time())
    got, done_at, ready, last = offset, None, False, 0.0
    while True:
        _pump(sock, conn)
        while (ev := conn.next_event()) is not None:
            if isinstance(ev, HandshakeCompleted):
                ready = True
            elif isinstance(ev, StreamDataReceived) and done_at is None:
                f.write(ev.data)
                got += len(ev.data)
                if got > total:
                    raise OSError("le pair envoie plus que la taille annoncée")
                if ev.end_stream:
                    if got != total:
                        raise OSError("transfert direct incomplet")
                    conn.send_stream_data(ev.stream_id, b"OK", end_stream=True)
                    done_at = time.time()
            elif isinstance(ev, ConnectionTerminated):
                if done_at:
                    return
                raise (OSError if got > offset else DirectUnavailable)("connexion directe fermée")
        if done_at and time.time() - done_at > 3:
            return  # OK envoyé et retransmis si besoin ; la fermeture du pair a pu se perdre
        if got == offset and (stop() or (not ready and time.time() > deadline)):
            raise DirectUnavailable("poignée de main directe impossible")
        if time.time() - last > 0.1:
            last = time.time()
            progress(got)


def _first_quic(sock, deadline, stop):
    while time.time() < deadline and not stop():
        sock.settimeout(0.05)
        try:
            data, addr = sock.recvfrom(65536)
        except (socket.timeout, OSError):
            continue
        if data and data[0] & 0xC0 == 0xC0:
            return data, addr
    raise DirectUnavailable("aucun paquet direct reçu")
