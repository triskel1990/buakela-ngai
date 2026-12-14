; Installateur Windows de BUAKELA NGAI (Inno Setup 6), construit par GitHub Actions à chaque Release.
; Pourquoi : l'ancien exe unique (PyInstaller --onefile) se décompressait dans le dossier Temp à chaque lancement
; et se remplaçait lui-même par un script caché. Les antivirus (Kaspersky…) prennent ça pour un virus.
; Ici : programme installé normalement dans le dossier de l'utilisateur, désinstallable, sans droits administrateur.
;
; Compilation : iscc /DAppVersion=1.7.0 installer\buakela.iss   (après PyInstaller --onedir, voir build.yml)

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "BUAKELA NGAI"
#define AppExe "BUAKELA NGAI.exe"

[Setup]
AppId={{29A39CD9-26BA-4F3D-9D64-9A695B44FEAC}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=The King 3
AppPublisherURL=https://github.com/triskel1990/buakela-ngai
AppSupportURL=https://github.com/triskel1990/buakela-ngai
VersionInfoVersion={#AppVersion}
VersionInfoCompany=The King 3
VersionInfoDescription=Installateur de {#AppName}
VersionInfoProductName={#AppName}
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=BUAKELA-NGAI-Setup
SetupIconFile=..\assets\logo.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
; mise à jour : ferme la fenêtre et le serveur qui tournent depuis ce dossier (sinon fichiers verrouillés)
CloseApplications=force
RestartApplications=no

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; fichiers de l'ancienne version (bibliothèques renommées entre deux versions)
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
; l'app s'inscrit elle-même au démarrage de Windows ; la désinstallation retire ces entrées
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "{#AppName}"; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "{#AppName} (fenêtre)"; Flags: uninsdeletevalue

[Run]
; relancée aussi après une mise à jour silencieuse (pas de skipifsilent)
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall
