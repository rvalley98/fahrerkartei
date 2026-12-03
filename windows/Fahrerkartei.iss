; Inno Setup script - built by windows\build_windows.ps1 (ISCC /DAppVersion=x.y.z /DRoot=<repo>)
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef Root
  #define Root ".."
#endif

[Setup]
; own AppId - must differ from Dotationslisten, or the setups would replace each other
AppId={{59BFA17A-9CCE-4EBF-A5EE-85FE76DFC3B3}
AppName=Fahrerkartei
AppVersion={#AppVersion}
AppVerName=Fahrerkartei {#AppVersion}
AppPublisher=Robin Valley
AppCopyright=Copyright (c) Robin Valley. Alle Rechte vorbehalten.
AppPublisherURL=https://buymeacoffee.com/rvalley98
; per user, no administrator rights needed
PrivilegesRequired=lowest
DefaultDirName={autopf}\Fahrerkartei
DefaultGroupName=Fahrerkartei
DisableProgramGroupPage=yes
OutputBaseFilename=Fahrerkartei-Setup-{#AppVersion}
SetupIconFile={#Root}\windows\build\Fahrerkartei.ico
UninstallDisplayIcon={app}\Fahrerkartei.exe
LicenseFile={#Root}\windows\build\LICENSE.txt
InfoAfterFile={#Root}\windows\build\INSTALLATION.txt
Compression=lzma2/max
SolidCompression=yes
; Ollama with the Nvidia libraries is >1 GB: compress in parallel
LZMAUseSeparateProcess=yes
LZMANumBlockThreads=4
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
CloseApplications=yes

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "Verknüpfung auf dem Desktop"; Flags: unchecked
Name: "autostart"; Description: "Beim Anmelden automatisch starten"; Flags: unchecked

[Files]
Source: "{#Root}\windows\dist\Fahrerkartei\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Root}\windows\build\INSTALLATION.txt"; DestDir: "{app}"; DestName: "Installation.txt"
Source: "{#Root}\windows\build\THIRD_PARTY_LICENSES.txt"; DestDir: "{app}"; DestName: "Lizenzen Dritter.txt"

[Icons]
Name: "{group}\Fahrerkartei"; Filename: "{app}\Fahrerkartei.exe"
Name: "{group}\Fahrerkartei deinstallieren"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Fahrerkartei"; Filename: "{app}\Fahrerkartei.exe"; Tasks: desktopicon
Name: "{userstartup}\Fahrerkartei"; Filename: "{app}\Fahrerkartei.exe"; Tasks: autostart

[Run]
Filename: "{app}\Fahrerkartei.exe"; Description: "Fahrerkartei jetzt starten"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{cmd}"; Parameters: "/C taskkill /IM Fahrerkartei.exe /F"; Flags: runhidden; RunOnceId: "StopApp"
; the bundled Ollama normally ends with the app; only ours (in {app}), never an Ollama the user installed
Filename: "powershell.exe"; Parameters: "-NoProfile -Command ""Get-Process ollama -ErrorAction SilentlyContinue | Where-Object {{ $_.Path -like '{app}\*' } | Stop-Process -Force"""; Flags: runhidden; RunOnceId: "StopOllama"
; the data folder (Dokumente\Fahrerkartei) and the downloaded model (%USERPROFILE%\.ollama) are never
; touched by the uninstaller
