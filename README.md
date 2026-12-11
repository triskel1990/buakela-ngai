<img src="assets/logo.png" width="96" alt="Logo BUAKELA NGAI">

# BUAKELA NGAI

*« Envoie-moi » en lingala.*

Envoi de fichiers (toutes tailles) et messagerie entre PC Windows, par internet.

**Créé par The King 3** · 2026

## Ce que fait l'application
- **Liste des personnes en ligne** : chaque PC qui a l'application voit les autres.
- **Profil avec photo** : « Profil et paramètres », puis « Choisir une photo… ». Les autres voient ta photo dans la liste.
- **Messagerie en bulles** : clique sur une personne, écris, puis appuie sur Entrée. Une bulle rouge à côté du nom indique les messages non lus.
- **Notifications** : son, et petite fenêtre en bas à droite de l'écran quand quelqu'un t'écrit. Un clic ouvre la discussion.
- **Près de l'horloge** : la croix cache la fenêtre, et l'app reste active près de l'horloge. Clic sur l'icône pour l'ouvrir ; clic droit puis « Quitter complètement » pour la fermer.
- **Envoi de fichiers** avec une barre de progression. Le destinataire accepte ou refuse.
  - **Mode direct** entre les deux PC (QUIC) quand le réseau le permet ; sinon le transfert passe par le serveur.
  - **Reprise automatique** si la connexion coupe.
- **Mise à jour automatique** : au démarrage, l'application cherche une nouvelle version dans les *Releases* de ce dépôt et l'installe toute seule.

## Installation
Télécharge `BUAKELA-NGAI.exe` dans la dernière *Release* et lance-le. Choisis un pseudo et laisse l'adresse sur « auto ».
Un seul PC du groupe coche « Ce PC est le serveur ».

## Publier une mise à jour
1. Augmente `VERSION` dans `update.py` (par exemple `1.2.0` → `1.3.0`).
2. Construis l'exe :
   ```
   python -m PyInstaller --noconfirm --onefile --windowed --name "BUAKELA NGAI" --icon assets/logo.ico --add-data "assets;assets" --hidden-import pystray._win32 --collect-binaries aioquic --collect-binaries pylsqpack --add-binary "C:/Python315/abi3t-compat/python3t.dll;." transfert.py
   ```
3. Sur GitHub, crée une *Release* avec le tag `v1.3.0`, et joins l'exe sous le nom exact `BUAKELA-NGAI.exe` (c'est ce nom que l'app cherche).

Toutes les copies installées se mettent à jour au prochain démarrage, ou dans les 6 heures si l'application est déjà ouverte.

## Tests
`python test_buakela.py`
