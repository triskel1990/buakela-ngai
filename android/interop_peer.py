"""Pair Python pour les tests Android (CI) : vrai client PC qui accepte les fichiers et répond.
Usage : python android/interop_peer.py <port>"""
import hashlib
import os
import queue
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import transfert  # noqa: E402

port = int(sys.argv[1])
q = queue.Queue()
c = transfert.Client("127.0.0.1", port, "py-peer", q.put)
tmp = tempfile.mkdtemp()
back = os.path.join(tmp, "depuis_pc.bin")
with open(back, "wb") as f:
    f.write(bytes(range(256)) * 4000)  # contenu connu, vérifié côté Android
senders = {}
print("py-peer prêt", flush=True)
while True:
    m = q.get()
    if m["t"] == "offer":
        senders[m["id"]] = m["from"]
        c.accept(m, os.path.join(tmp, os.path.basename(m["name"])))
    elif m["t"] == "progress" and m["id"] in senders and m["state"] in ("done", "fail"):
        who = senders.pop(m["id"])
        if m["state"] == "done":
            with open(m["info"], "rb") as f:
                c.chat(who, "reçu " + hashlib.sha256(f.read()).hexdigest())
        else:
            c.chat(who, "échec " + m["info"])
    elif m["t"] == "chat" and m["text"] == "envoie":
        c.offer(m["from"], back)
    elif m["t"] == "disconnected":
        sys.exit(1)
