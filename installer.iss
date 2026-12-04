; ClipForge installer (Inno Setup 6). Built by CI:  iscc /DMyAppVersion=1.0.N installer.iss
; Asks whether to install for everyone (C:\Program Files, needs admin) or just for you (no admin rights).
; Updates keep the choice made the first time.

#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif
#ifndef Comp
  #define Comp "lzma2/ultra64"   ; smallest download (CI builds its throwaway test copy with /DComp=lzma2/fast)
#endif
#define MyAppName "ClipForge"
#define MyAppExe "ClipForge.exe"

[Setup]
AppId={{6A1D3C1E-4E0B-4C59-9E0A-C1F0F0A9E7B2}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher=ClipForge
AppPublisherURL=https://github.com/Alfajoose/ClipForge
AppUpdatesURL=https://github.com/Alfajoose/ClipForge/releases
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=Output
OutputBaseFilename=ClipForge-Setup-{#MyAppVersion}
Compression={#Comp}
LZMAUseSeparateProcess=yes
LZMANumBlockThreads=2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=assets\clipforge.ico
UninstallDisplayIcon={app}\{#MyAppExe}
UninstallDisplayName={#MyAppName}
CloseApplications=yes
RestartApplications=no
ChangesAssociations=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[InstallDelete]
; remove files from the previous version (libraries change between builds)
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\ClipForge\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; Tasks: desktopicon

[Registry]
; double-click a .cfproj project to open it in ClipForge
Root: HKA; Subkey: "Software\Classes\.cfproj"; ValueType: string; ValueName: ""; ValueData: "ClipForge.Project"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\ClipForge.Project"; ValueType: string; ValueName: ""; ValueData: "ClipForge project"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\ClipForge.Project\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExe},0"
Root: HKA; Subkey: "Software\Classes\ClipForge.Project\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExe}"" ""%1"""
; double-click a .cfpack content pack to install it
Root: HKA; Subkey: "Software\Classes\.cfpack"; ValueType: string; ValueName: ""; ValueData: "ClipForge.Pack"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\ClipForge.Pack"; ValueType: string; ValueName: ""; ValueData: "ClipForge content pack"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\ClipForge.Pack\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExe},0"
Root: HKA; Subkey: "Software\Classes\ClipForge.Pack\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExe}"" ""%1"""

[Run]
; shown as a "Launch ClipForge" tick box; also runs after a silent update so the app comes back
Filename: "{app}\{#MyAppExe}"; Description: "Launch ClipForge"; Flags: nowait postinstall
