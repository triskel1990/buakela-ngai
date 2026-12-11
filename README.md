<img src="assets/logo.png" width="96" alt="Logo BUAKELA NGAI">

# BUAKELA NGAI

*« Envoie-moi » en lingala.*

Envoi de fichiers (toutes tailles) et messagerie entre **Windows, Linux et Android**, par internet.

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
Dans la dernière *Release* :
- **Windows** : `BUAKELA-NGAI.exe`, puis double-clic.
- **Linux** : `BUAKELA-NGAI-linux`, puis `chmod +x BUAKELA-NGAI-linux && ./BUAKELA-NGAI-linux` (paquet `tk` requis sur certaines distributions).
- **Android** : `BUAKELA-NGAI.apk`, à ouvrir sur le téléphone (autoriser l'installation depuis le navigateur). Android 10 ou plus récent.

Choisis un pseudo. Sur PC, laisse l'adresse sur « auto ». Un seul PC du groupe coche « Ce PC est le serveur ».

Sur Android, les fichiers passent toujours par le serveur (pas encore de mode direct) : c'est plus lent qu'entre deux PC. Les fichiers reçus vont dans **Téléchargements/BUAKELA NGAI**.

## Nouveautés 1.4
- **Recherche** par surnom et bascule **★ Amis / Tout le monde** (☆ pour ajouter un ami ; sans amis, on voit tout le monde).
- **⟳ Actualiser** la liste, **🗑 Vider** les transferts terminés, accusé de lecture **✓✓ Vu**.
- **Aucune taille maximale** (même 100 Go) : si l'autre se déconnecte, l'envoi se met **⏸ en pause** et reprend tout seul, à l'octet près, quand il revient — même après avoir fermé l'app. Vitesse et temps restant affichés.
- Connexion surveillée (battement toutes les 25 s) : plus besoin de relancer l'app quand les gens disparaissent.
- Sécurité : mises à jour acceptées uniquement depuis GitHub, un faux serveur ne peut rien déclencher, noms de fichiers déguisés nettoyés, alerte avant de recevoir un programme (.exe, .apk…), serveur protégé contre la saturation.

## Mise à jour
- Windows et Linux : automatique, au démarrage ou toutes les 6 heures.
- Android : l'app affiche « Nouvelle version » ; un toucher télécharge l'APK, puis Android demande de confirmer l'installation.

## Publier une mise à jour
1. Augmente `VERSION` dans `update.py` (par exemple `1.3.0` → `1.4.0`). Android prend le même numéro.
2. Construis l'exe :
   ```
   python -m PyInstaller --noconfirm --onefile --windowed --name "BUAKELA NGAI" --icon assets/logo.ico --add-data "assets;assets" --hidden-import pystray._win32 --collect-binaries aioquic --collect-binaries pylsqpack --add-binary "C:/Python315/abi3t-compat/python3t.dll;." transfert.py
   ```
3. Construis l'APK signé (clé hors du dépôt, dans `~/.buakela_keys`) : dans `android/`, `ANDROID_KEYSTORE_PATH=… ANDROID_KEYSTORE_PASSWORD=… ./gradlew assembleRelease`.
4. Sur GitHub, crée une *Release* avec le tag `v1.3.0`, et joins `BUAKELA-NGAI.exe` et `BUAKELA-NGAI.apk` (noms exacts). Le programme Linux `BUAKELA-NGAI-linux` est construit et ajouté automatiquement par GitHub.

Toutes les copies installées se mettent à jour au prochain démarrage, ou dans les 6 heures si l'application est déjà ouverte.

## Tests
`python test_buakela.py`
