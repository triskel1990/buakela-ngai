# BUAKELA NGAI

Envoi de fichiers (toutes tailles) et messagerie entre PC Windows, par internet.

**Créé par The King 3** · 2026

## Ce que fait l'application
- **Liste des personnes en ligne** : chaque PC qui a l'application voit les autres.
- **Messagerie en bulles** : clique sur une personne, écris, puis appuie sur Entrée.
- **Envoi de fichiers** avec une barre de progression. Le destinataire accepte ou refuse.
  - **Mode direct** entre les deux PC (QUIC) quand le réseau le permet ; sinon le transfert passe par le serveur.
  - **Reprise automatique** si la connexion coupe.
- **Mise à jour automatique** : au démarrage, l'application cherche une nouvelle version dans les *Releases* de ce dépôt et l'installe toute seule.

## Installation
Télécharge `BUAKELA.NGAI.exe` dans la dernière *Release* et lance-le. Choisis un pseudo et laisse l'adresse sur « auto ».
Un seul PC du groupe coche « Ce PC est le serveur ».

## Publier une mise à jour
1. Augmente `VERSION` dans `update.py` (par exemple `1.1.0` → `1.2.0`).
2. Construis l'exe :
   ```
   python -m PyInstaller --noconfirm --onefile --windowed --name "BUAKELA NGAI" --collect-binaries aioquic --collect-binaries pylsqpack --add-binary "C:/Python315/abi3t-compat/python3t.dll;." transfert.py
   ```
3. Sur GitHub, crée une *Release* avec le tag `v1.2.0` et joins `dist/BUAKELA NGAI.exe` (GitHub le renomme `BUAKELA.NGAI.exe`).

Toutes les copies installées se mettent à jour au prochain démarrage, ou dans les 6 heures si l'application est déjà ouverte.

## Tests
`python test_buakela.py`
