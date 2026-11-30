; NotchWin kurulum sihirbazi (Inno Setup 6). build.bat tarafindan otomatik derlenir.
; Kullanici basina kurar, yonetici izni istemez.

#define AppName "NotchWin"
#define AppExe "NotchWin.exe"

[Setup]
AppId={{7C3E5B1A-4D52-4C0A-9B1E-3F6A2D8E91C4}
AppName={#AppName}
AppVersion=1.1
AppPublisher={#AppName}
DefaultDirName={autopf}\NotchWin
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=.
OutputBaseFilename=NotchWinKurulum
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
Source: "NotchWin.exe"; DestDir: "{app}"; Flags: ignoreversion

[InstallDelete]
; eski sürümden (Çentik / Notch.exe) kalanları temizle
Type: files; Name: "{app}\Notch.exe"
Type: files; Name: "{autoprograms}\Çentik.lnk"
Type: files; Name: "{autodesktop}\Çentik.lnk"

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "WindowsNotch"; ValueData: """{app}\{#AppExe}"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#AppExe}"; Description: "NotchWin'i şimdi başlat"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/f /im Notch.exe"; Flags: runhidden; RunOnceId: "StopOldNotch"
Filename: "{sys}\taskkill.exe"; Parameters: "/f /im {#AppExe}"; Flags: runhidden; RunOnceId: "StopNotch"
; dock açıkken kaldırılırsa görev çubuğu gizli kalmasın
Filename: "{app}\{#AppExe}"; Parameters: "--restore-taskbar"; Flags: runhidden waituntilterminated; RunOnceId: "RestoreTaskbar"

[Code]
// Eski sürüm (Notch.exe) açıksa kapat ve görev çubuğunu geri getir; yoksa yeni sürüm açılamaz.
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  R: Integer;
  OldExe: String;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/f /im Notch.exe', '', SW_HIDE, ewWaitUntilTerminated, R);
  OldExe := ExpandConstant('{app}\Notch.exe');
  if FileExists(OldExe) then
    Exec(OldExe, '--restore-taskbar', '', SW_HIDE, ewWaitUntilTerminated, R);
  Result := '';
end;
