"""Auto-test sans interface : relais + 2 clients, 50 Mo avec SHA256, refus, coupure en plein envoi."""
import hashlib
import os
import queue
import tempfile
import time

import p2p
import transfert
from transfert import Client, Relay

transfert.P2P = False  # tests 1-4 : passage par le serveur


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def wait(q, pred, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        try:
            m = q.get(timeout=0.5)
        except queue.Empty:
            continue
        if pred(m):
            return m
    raise AssertionError("délai dépassé")


relay = Relay(0, "127.0.0.1").start()
qa, qb = queue.Queue(), queue.Queue()
a = Client("127.0.0.1", relay.port, "Alice", qa.put)
b = Client("127.0.0.1", relay.port, "Bob", qb.put)
dup = Client("127.0.0.1", relay.port, "Alice", lambda m: None)
wait(qa, lambda m: m["t"] == "users" and "Bob" in m["list"] and "Alice (2)" in m["list"])
dup.close()
wait(qb, lambda m: m["t"] == "users" and m["list"] == ["Alice", "Bob"])
print("liste des connectés + pseudo en double : OK")

# messagerie : aller, retour, destinataire absent
a.chat("Bob", "salut Bob 👋")
m = wait(qb, lambda m: m["t"] == "chat")
assert m["from"] == "Alice" and m["text"] == "salut Bob 👋", m
b.chat("Alice", "x" * 10000)
m = wait(qa, lambda m: m["t"] == "chat")
assert m["from"] == "Bob" and len(m["text"]) == transfert.CHAT_MAX
a.chat("Personne", "allo ?")
assert wait(qa, lambda m: m["t"] == "chat_gone")["who"] == "Personne"
assert transfert.server_id("127.0.0.1", relay.port) == transfert.INSTANCE
assert transfert.server_id("127.0.0.1", 9, timeout=1) is None
print("messagerie + ping serveur : OK")

import update
assert update._ver("v1.10.0") > update._ver("1.9.9") > update._ver("") and update.check() is None
print("comparaison des versions : OK")

tmp = tempfile.mkdtemp()
src = os.path.join(tmp, "gros.bin")
with open(src, "wb") as f:
    f.write(os.urandom(50 * 1024 * 1024))

# 1. accepté
oid = a.offer("Bob", src)
off = wait(qb, lambda m: m["t"] == "offer")
assert off["from"] == "Alice" and off["name"] == "gros.bin" and off["id"] == oid
dst = os.path.join(tmp, "recu.bin")
t0 = time.time()
b.accept(off, dst)
wait(qa, lambda m: m["t"] == "progress" and m["state"] == "done")
wait(qb, lambda m: m["t"] == "progress" and m["state"] == "done")
assert sha(src) == sha(dst) and not os.path.exists(dst + ".part")
print(f"50 Mo transférés, SHA256 identique : OK ({time.time() - t0:.1f} s)")

# 2. refusé
oid = a.offer("Bob", src)
off = wait(qb, lambda m: m["t"] == "offer")
b.decline(off["id"], "Alice")
m = wait(qa, lambda m: m["t"] == "decline")
assert m["id"] == oid and oid not in a.pending
print("refus : OK")

# 3. dans l'autre sens (Bob -> Alice)
small = os.path.join(tmp, "petit.txt")
with open(small, "w") as f:
    f.write("salut")
b.offer("Alice", small)
off = wait(qa, lambda m: m["t"] == "offer")
a.accept(off, os.path.join(tmp, "petit_recu.txt"))
wait(qa, lambda m: m["t"] == "progress" and m["state"] == "done")
print("sens inverse : OK")

# 4. coupure en plein envoi -> .part gardé ; renvoi -> reprise à l'octet près
import json, socket
from transfert import send_json
data = os.urandom(10_000_000)
fake = socket.create_connection(("127.0.0.1", relay.port))
send_json(fake, {"t": "hello", "nick": "Coupeur"})
rf = fake.makefile("rb")
cut = os.path.join(tmp, "coupe.bin")


def fake_send(oid, stop=None):
    send_json(fake, {"t": "offer", "id": oid, "to": "Bob", "name": "coupe.bin", "size": len(data)})
    off = wait(qb, lambda m: m["t"] == "offer" and m["id"] == oid)
    b.accept(off, cut)
    while (m := json.loads(rf.readline())).get("t") != "accept":
        pass
    send_json(fake, {"t": "relay", "id": oid, "to": "Bob"})
    d = socket.create_connection(("127.0.0.1", relay.port))
    send_json(d, {"t": "data", "id": oid, "role": "send"})
    d.sendall(data[m["offset"]:stop])
    if stop is None:
        d.shutdown(socket.SHUT_WR)
        d.recv(16)
    d.close()
    return m["offset"], wait(qb, lambda m: m["t"] == "progress" and m["id"] == oid and m["state"] in ("fail", "done"))


off1, m = fake_send("cut1", stop=3_000_000)
assert off1 == 0 and m["state"] == "fail" and os.path.getsize(cut + ".part") == 3_000_000
off2, m = fake_send("cut2")
assert off2 == 3_000_000 and m["state"] == "done", (off2, m)
assert open(cut, "rb").read() == data and not os.path.exists(cut + ".part")
print("coupure à 30 % puis reprise à l'octet 3 000 000, fichier identique : OK")
# 5. mode direct pair-à-pair (QUIC)
transfert.P2P = True
big = os.path.join(tmp, "direct.bin")
with open(big, "wb") as f:
    f.write(os.urandom(50 * 1024 * 1024))
a.offer("Bob", big)
off = wait(qb, lambda m: m["t"] == "offer" and m["name"] == "direct.bin")
dst = os.path.join(tmp, "direct_recu.bin")
t0 = time.time()
b.accept(off, dst)
modes = set()
m = wait(qb, lambda m: (m["t"] == "progress" and modes.add(m["info"])) or (m["t"] == "progress" and m["state"] in ("done", "fail")), 120)
assert m["state"] == "done", m
wait(qa, lambda m: m["t"] == "progress" and m["state"] == "done")
assert "direct" in modes and sha(big) == sha(dst), modes
print(f"50 Mo en direct (QUIC), SHA256 identique : OK ({time.time() - t0:.1f} s)")

# 6. direct impossible -> repli automatique sur le serveur
p2p.HANDSHAKE_TIMEOUT = 2
real = p2p.candidates
p2p.candidates = lambda sock: [["192.0.2.1", 9]]  # adresse injoignable
a.offer("Bob", src)
off = wait(qb, lambda m: m["t"] == "offer" and m["name"] == "gros.bin")
dst2 = os.path.join(tmp, "repli.bin")
b.accept(off, dst2)
m = wait(qb, lambda m: m["t"] == "progress" and m["state"] in ("done", "fail"), 120)
assert m["state"] == "done" and sha(src) == sha(dst2), m
p2p.candidates = real
print("direct impossible -> repli sur le serveur : OK")
print("Tous les tests passent.")
