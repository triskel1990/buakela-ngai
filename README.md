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
- **Windows** : `BUAKELA-NGAI-Setup.exe`, puis double-clic et « Installer » (pas besoin d'être administrateur). L'app s'installe dans le dossier de l'utilisateur, avec un raccourci dans le menu Démarrer, et se désinstalle depuis « Applications » de Windows.
- **Linux** : `BUAKELA-NGAI-linux`, puis `chmod +x BUAKELA-NGAI-linux && ./BUAKELA-NGAI-linux` (paquet `tk` requis sur certaines distributions).
- **Android** : `BUAKELA-NGAI.apk`, à ouvrir sur le téléphone (autoriser l'installation depuis le navigateur). Android 10 ou plus récent.

Choisis un pseudo. Sur PC, laisse l'adresse sur « auto ». Un seul PC du groupe coche « Ce PC est le serveur ».

Sur Android, les fichiers passent toujours par le serveur (pas encore de mode direct) : c'est plus lent qu'entre deux PC. Les fichiers reçus vont dans **Téléchargements/BUAKELA NGAI**.

## Nouveautés 1.7.1
- **Fichiers partagés sur le profil** : « 📁 Mes fichiers partagés » (en bas à gauche) pour choisir des fichiers. Toute personne connectée qui ouvre votre profil (clic sur votre nom, ou « 📁 Ses fichiers partagés ») les voit et les télécharge d'un clic, sans que vous ayez à accepter. Les fichiers restent sur votre PC : PC éteint = pas de téléchargement ; il reprend tout seul au rallumage. Les fichiers téléchargés vont dans **Téléchargements/BUAKELA NGAI**.
- **Discussions gardées** : elles restent après la fermeture de l'app, avec la date.
- **🗑 Retirer une discussion** : elle disparaît de la liste mais une copie est gardée dans **🗄 Archives** (preuve en cas de menace). Dans Archives : lire, restaurer, ou supprimer définitivement.
- Sur Android, ces trois fonctions ne sont pas encore là.

## Nouveautés 1.7
- **Windows : vrai installateur** (`BUAKELA-NGAI-Setup.exe`), l'app n'est plus prise pour un virus.
- Reprise des transferts quand l'autre revient, une seule ligne par fichier, profils et amis gardés hors ligne.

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
1. Augmente `VERSION` dans `update.py` (par exemple `1.7.1` → `1.7.2`). Android prend le même numéro.
2. Construis l'APK signé (clé hors du dépôt, dans `~/.buakela_keys`) : dans `android/`, `ANDROID_KEYSTORE_PATH=… ANDROID_KEYSTORE_PASSWORD=… ./gradlew assembleRelease`.
3. Sur GitHub, crée une *Release* avec le tag `v1.7.2` et joins `BUAKELA-NGAI.apk` (nom exact).
4. GitHub construit et ajoute tout seul :
   - `BUAKELA-NGAI-Setup.exe` : l'installateur Windows (programme en dossier + Inno Setup, `installer/buakela.iss`) ;
   - `BUAKELA-NGAI.exe` : une copie du même installateur, pour les anciennes versions (≤ 1.6) qui cherchent ce nom ;
   - `BUAKELA-NGAI-linux` : le programme Linux.

Pourquoi un installateur : l'ancien exe unique (PyInstaller `--onefile`) se décompressait dans le dossier Temp à chaque lancement et se remplaçait lui-même par un script caché. Kaspersky le prenait pour un virus. Ne publie plus d'exe construit à la main.

Toutes les copies installées se mettent à jour au prochain démarrage, ou dans les 6 heures si l'application est déjà ouverte.

## Tests
`python test_buakela.py`
