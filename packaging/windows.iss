; One double-click: it installs for this user with no questions, puts DJ Intake on the desktop and opens it.
; build.py gives Version and Built, the folder PyInstaller made.

[Setup]
AppId={{6E0C9E1B-6E43-4C55-9B7B-5E0B8E0C2D17}
AppName=DJ Intake
AppVersion={#Version}
AppPublisher=DJ Intake
DefaultDirName={localappdata}\Programs\DJ Intake
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DisableWelcomePage=yes
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
DisableFinishedPage=yes
CloseApplications=force
OutputBaseFilename=DJ-Intake-Windows
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\DJ Intake.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern

[InstallDelete]
; an older version's packages must not stay beside the new ones
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\app"

[Files]
Source: "{#Built}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autodesktop}\DJ Intake"; Filename: "{app}\DJ Intake.exe"
Name: "{autoprograms}\DJ Intake"; Filename: "{app}\DJ Intake.exe"

[Run]
Filename: "{app}\DJ Intake.exe"; Flags: nowait
