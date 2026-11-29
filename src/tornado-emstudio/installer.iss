; Inno Setup 6 - installer di Tornado EMStudio (compilato da build.bat se Inno Setup e' installato)
#define AppName "Tornado EMStudio"
#define AppExe "TornadoEMStudio.exe"
#define AppVer "0.2.0"
[Setup]
AppId={{7B2E5D90-41C6-4A83-9F1D-5E08A3C62B17}
AppName={#AppName}
AppVersion={#AppVer}
AppPublisher=Tornado Laboratori
DefaultDirName={autopf}\TornadoEMStudio
DefaultGroupName={#AppName}
OutputDir=dist\installer
OutputBaseFilename=TornadoEMStudio-Setup-{#AppVer}
SetupIconFile=assets\TornadoEMStudio.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
WizardStyle=modern
[Languages]
Name: "italian"; MessagesFile: "compiler:Languages\Italian.isl"
[Tasks]
Name: "desktopicon"; Description: "Icona sul desktop"; GroupDescription: "Icone:"
[Files]
Source: "dist\TornadoEMStudio\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "tools\install_deps.ps1"; DestDir: "{app}\tools"; Flags: ignoreversion
Source: "installa_dipendenze.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "docs\THIRD_PARTY.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "docs\Manuale_TornadoEMStudio.pdf"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist
[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\Manuale"; Filename: "{app}\Manuale_TornadoEMStudio.pdf"; Check: FileExists(ExpandConstant('{app}\Manuale_TornadoEMStudio.pdf'))
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon
[Run]
Filename: "{app}\{#AppExe}"; Description: "Avvia {#AppName}"; Flags: nowait postinstall skipifsilent
