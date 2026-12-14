"""Mise à jour automatique : compare VERSION à la dernière release GitHub et installe la nouvelle version.

Windows (version installée) : on télécharge l'installateur officiel et on le lance en silencieux. Plus d'exe qui se
remplace lui-même par un script caché : c'est ce genre de comportement que les antivirus (Kaspersky…) bloquent."""
import json
import os
import shlex
import time
import subprocess
import sys
import tempfile
import urllib.request

VERSION = "1.7.0"
REPO = "triskel1990/buakela-ngai"  # "compte/depot" GitHub ; vide = mises à jour désactivées
TRUSTED_PREFIX = f"https://github.com/{REPO}/releases/download/"
# Nom du fichier dans la Release. Volontairement différent de celui de la v1.1.0 : l'installateur de la v1.1.0
# ne remplace pas bien l'exe, il ne doit donc jamais trouver de mise à jour (installer la v1.2.0 à la main une fois).
SETUP_ASSET = "BUAKELA-NGAI-Setup.exe"  # installateur Windows (Inno Setup), construit par GitHub Actions


def _installed():
    """Version Windows installée (dossier, PyInstaller --onedir) et non l'ancien exe unique qui se décompressait
    dans le dossier Temp à chaque lancement."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return False
    base = os.path.normcase(os.path.dirname(os.path.abspath(sys.executable)))
    return os.path.normcase(os.path.abspath(getattr(sys, "_MEIPASS", ""))).startswith(base)


INSTALLED = _installed()
# Les anciennes versions (exe unique) cherchent « BUAKELA-NGAI.exe » : la Release y met aussi l'installateur,
# qu'elles lancent à la place de l'ancien exe -> passage à la version installée.
ASSETS = (SETUP_ASSET,) if INSTALLED else ("BUAKELA-NGAI.exe",) if sys.platform == "win32" else ("BUAKELA-NGAI-linux",)
ATTEMPT_FILE = os.path.join(os.path.expanduser("~"), ".buakela_ngai_update.json")
RETRY_SAME_AFTER = 6 * 3600  # une version déjà tentée n'est pas retéléchargée avant 6 h (pas de boucle)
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
    if _ver(tag) <= _ver(VERSION) or _recently_tried(tag):
        return None
    for a in rel.get("assets", []):
        if a.get("name") in ASSETS and str(a.get("browser_download_url", "")).startswith("https://github.com/"):
            return tag, a["browser_download_url"]
    return None


def _recently_tried(tag):
    try:
        with open(ATTEMPT_FILE, encoding="utf-8") as f:
            last = json.load(f)
        return last.get("tag") == tag and time.time() - float(last.get("time", 0)) < RETRY_SAME_AFTER
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def _remember_try(tag):
    try:
        with open(ATTEMPT_FILE, "w", encoding="utf-8") as f:
            json.dump({"tag": tag, "time": time.time()}, f)
    except OSError:
        pass


def install(url, tag=""):
    """Télécharge la nouvelle version puis la met en place via un petit script (l'exe ouvert est verrouillé).
    Le script ferme toutes les copies (interface + serveur), remplace l'exe et relance l'interface,
    qui relance elle-même le serveur sur le PC serveur. L'appelant doit quitter juste après."""
    if not str(url).startswith(TRUSTED_PREFIX):  # seule source acceptée : les Releases officielles, en https
        raise OSError("adresse de mise à jour refusée")
    _remember_try(tag)
    if INSTALLED:
        _install_setup(url, tag)
        return
    exe = sys.executable
    new = exe + ".new"
    with urllib.request.urlopen(url, timeout=60) as r, open(new, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    magic = b"MZ" if sys.platform == "win32" else b"\x7fELF"
    with open(new, "rb") as f:
        if not f.read(len(magic)) == magic or os.path.getsize(new) < 1_000_000:  # pas un programme : on n'installe rien
            os.remove(new)
            raise OSError("fichier de mise à jour invalide")
    if sys.platform != "win32":
        _install_linux(exe, new)
        return
    bat = os.path.join(tempfile.gettempdir(), "buakela_update.bat")
    name = os.path.basename(exe)
    with open(bat, "w", encoding="mbcs") as f:
        f.write(f"""@echo off
ping -n 3 127.0.0.1 >nul
taskkill /f /im "{name}" >nul 2>&1
set n=0
:retry
ping -n 2 127.0.0.1 >nul
move /y "{new}" "{exe}" >nul 2>&1 && goto ok
set /a n+=1
if %n% lss 30 goto retry
del "{new}" >nul 2>&1
:ok
start "" "{exe}"
del "%~f0"
""")
    subprocess.Popen(["cmd", "/c", bat], creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS,
                     close_fds=True)


def _download_program(url, dest):
    with urllib.request.urlopen(url, timeout=60) as r, open(dest, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    with open(dest, "rb") as f:
        if not f.read(2) == b"MZ" or os.path.getsize(dest) < 1_000_000:  # pas un programme : on n'installe rien
            os.remove(dest)
            raise OSError("fichier de mise à jour invalide")


def _install_setup(url, tag):
    """Windows installé : l'installateur officiel ferme l'app (fenêtre + serveur de ce dossier), remplace les fichiers
    et relance l'app. L'appelant doit quitter juste après."""
    safe_tag = "".join(c for c in str(tag) if c.isalnum() or c in ".-") or "maj"
    setup = os.path.join(tempfile.gettempdir(), f"BUAKELA-NGAI-Setup-{safe_tag}.exe")
    _download_program(url, setup)
    subprocess.Popen([setup, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS",
                      "/FORCECLOSEAPPLICATIONS"], creationflags=subprocess.DETACHED_PROCESS, close_fds=True)


def _install_linux(exe, new):
    """Linux : on peut remplacer un programme en cours d'exécution. On ferme ensuite toutes les copies
    (fenêtre + serveur) et on relance la fenêtre, qui relance le serveur sur le PC serveur."""
    os.chmod(new, 0o755)
    os.replace(new, exe)
    fd, script = tempfile.mkstemp(prefix="buakela_update_", suffix=".sh")  # nom imprévisible, créé pour nous seuls
    q = shlex.quote(exe)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(f"""#!/bin/sh
sleep 2
pkill -f {q}
sleep 1
nohup {q} >/dev/null 2>&1 &
rm -f "$0"
""")
    subprocess.Popen(["/bin/sh", script], start_new_session=True, close_fds=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
