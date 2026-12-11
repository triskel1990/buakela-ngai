"""Mise à jour automatique : compare VERSION à la dernière release GitHub et remplace l'exe."""
import json
import os
import subprocess
import sys
import tempfile
import urllib.request

VERSION = "1.1.0"
REPO = "triskel1990/buakela-ngai"  # "compte/depot" GitHub ; vide = mises à jour désactivées
ASSETS = ("BUAKELA.NGAI.exe", "BUAKELA NGAI.exe")  # GitHub remplace souvent les espaces par des points
API = "https://api.github.com/repos/{}/releases/latest"


def _ver(tag):
    try:
        return tuple(int(x) for x in tag.lstrip("vV").split("."))
    except ValueError:
        return ()


def check():
    """(version, url de l'exe) si une version plus récente existe, sinon None. Seulement pour l'exe."""
    if not REPO or not getattr(sys, "frozen", False):
        return None
    req = urllib.request.Request(API.format(REPO), headers={"Accept": "application/vnd.github+json",
                                                            "User-Agent": "buakela-ngai-updater"})
    with urllib.request.urlopen(req, timeout=10) as r:
        rel = json.loads(r.read())
    tag = str(rel.get("tag_name", ""))
    if _ver(tag) <= _ver(VERSION):
        return None
    for a in rel.get("assets", []):
        if a.get("name") in ASSETS and str(a.get("browser_download_url", "")).startswith("https://github.com/"):
            return tag, a["browser_download_url"]
    return None


def install(url):
    """Télécharge la nouvelle version puis la met en place via un petit script (l'exe ouvert est verrouillé).
    Le script ferme toutes les copies (interface + serveur), remplace l'exe et relance l'interface,
    qui relance elle-même le serveur sur le PC serveur. L'appelant doit quitter juste après."""
    exe = sys.executable
    new = exe + ".new"
    with urllib.request.urlopen(url, timeout=60) as r, open(new, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    with open(new, "rb") as f:
        if f.read(2) != b"MZ" or os.path.getsize(new) < 1_000_000:  # pas un exe Windows : on n'installe rien
            os.remove(new)
            raise OSError("fichier de mise à jour invalide")
    bat = os.path.join(tempfile.gettempdir(), "buakela_update.bat")
    name = os.path.basename(exe)
    with open(bat, "w", encoding="mbcs") as f:
        f.write(f"""@echo off
timeout /t 2 /nobreak >nul
taskkill /f /im "{name}" >nul 2>&1
set n=0
:retry
timeout /t 1 /nobreak >nul
move /y "{new}" "{exe}" >nul 2>&1 && goto ok
set /a n+=1
if %n% lss 20 goto retry
:ok
start "" "{exe}"
del "%~f0"
""")
    subprocess.Popen(["cmd", "/c", bat], creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS,
                     close_fds=True)
