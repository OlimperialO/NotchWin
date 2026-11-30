; Notch kurulum sihirbazi (Inno Setup 6). build.bat tarafindan otomatik derlenir.
; Kullanici basina kurar, yonetici izni istemez.

#define AppName "Çentik"
#define AppExe "Notch.exe"

[Setup]
AppId={{7C3E5B1A-4D52-4C0A-9B1E-3F6A2D8E91C4}
AppName={#AppName}
AppVersion=2.0
AppPublisher={#AppName}
DefaultDirName={autopf}\Notch
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=.
OutputBaseFilename=NotchKurulum
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#AppExe}
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Languages]
Name: "turkish"; MessagesFile: "compiler:Languages\Turkish.isl"

[Tasks]
Name: "autostart"; Description: "Windows ile birlikte başlat"; Flags: checkedonce
Name: "desktopicon"; Description: "Masaüstüne kısayol oluştur"; Flags: unchecked

[Files]
Source: "Notch.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "WindowsNotch"; ValueData: """{app}\{#AppExe}"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#AppExe}"; Description: "Çentiği şimdi başlat"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/f /im {#AppExe}"; Flags: runhidden; RunOnceId: "StopNotch"
; dock açıkken kaldırılırsa görev çubuğu gizli kalmasın
Filename: "{app}\{#AppExe}"; Parameters: "--restore-taskbar"; Flags: runhidden waituntilterminated; RunOnceId: "RestoreTaskbar"
