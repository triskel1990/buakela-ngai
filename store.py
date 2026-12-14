"""Petites listes gardées sur le disque : envois à terminer (expéditeur) et réceptions à reprendre (destinataire).
Elles survivent à la fermeture de l'app et au redémarrage du PC."""
import json
import os
from pathlib import Path

OUTBOX = Path.home() / ".buakela_ngai_outbox.json"  # fid -> {to, path, name, size}
INBOX = Path.home() / ".buakela_ngai_inbox.json"    # fid -> {from, path, name, size}
AVATARS = Path.home() / ".buakela_ngai_avatars.json"  # pseudo -> photo de profil (PNG base64), gardée hors ligne
CHATS = Path.home() / ".buakela_ngai_chats.json"      # pseudo -> messages de la discussion
ARCHIVE = Path.home() / ".buakela_ngai_archive.json"  # id -> {who, at, msgs} : discussions retirées, gardées comme preuve
SHARES = Path.home() / ".buakela_ngai_shares.json"    # sid -> {path, name} : fichiers partagés sur mon profil


def load(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(path, data):
    tmp = str(path) + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, path)  # écriture d'un bloc : jamais de liste à moitié écrite
    except OSError:
        pass
