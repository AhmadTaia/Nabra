; Nabra-Setup.exe: installs the bundled Nabra (build/dist/Nabra, made by build.bat) for this Windows user only,
; so no admin prompt. Build with build.bat, which passes the version: ISCC /DAppVersion=1.7.0 installer.iss
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6F1C2D7A-4B8E-4E3A-9C55-2A7D0B3F9E10}
AppName=Nabra
AppVersion={#AppVersion}
AppPublisher=Ahmad Taia
AppPublisherURL=https://github.com/AhmadTaia/Nabra
DefaultDirName={localappdata}\Programs\Nabra
DefaultGroupName=Nabra
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
OutputDir=build
OutputBaseFilename=Nabra-Setup
SetupIconFile=logo.ico
UninstallDisplayIcon={app}\Nabra.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=force

[Files]
Source: "build\dist\Nabra\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{userprograms}\Nabra"; Filename: "{app}\Nabra.exe"
Name: "{userprograms}\Nabra Settings"; Filename: "{app}\Nabra.exe"; Parameters: "--settings"
Name: "{userstartup}\Nabra"; Filename: "{app}\Nabra.exe"; Tasks: startup

[Tasks]
Name: "startup"; Description: "Start Nabra when I sign in to Windows"

[Run]
Filename: "{app}\Nabra.exe"; Description: "Start Nabra now"; Flags: nowait postinstall

[UninstallRun]
Filename: "taskkill.exe"; Parameters: "/f /im Nabra.exe"; Flags: runhidden; RunOnceId: "StopNabra"

[UninstallDelete]
; settings and the log live beside the app
Type: filesandordirs; Name: "{app}"
