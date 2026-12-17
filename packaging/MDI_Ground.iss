; Inno Setup script for MDI Ground Station + Non-GPL SDR + GPL UHD Shim
#define MyAppName "MDI Ground Station"
#define MyAppVersion "2.0.0"
#define MyAppPublisher "POLBAN - PT Len Industri"
#define MyAppExeName "MDI_Ground.exe"
#define PortableDir "..\dist\MDI_Ground_Portable"

[Setup]
AppId={{7B6F1B52-91B8-4E63-9C4D-94D90C4C2026}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\MDI_Ground
DefaultGroupName={#MyAppName}
OutputDir=..\dist
OutputBaseFilename=MDI_Ground_Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "usrpdriver"; Description: "Install USRP B210 WinUSB Driver (if bundled)"; GroupDescription: "Hardware Drivers:"

[Dirs]
; Allow operator to edit config/.env, config/ground_config_override.json, and save recordings
Name: "{app}"; Permissions: users-modify
Name: "{app}\config"; Permissions: users-modify
Name: "{app}\drone_recordings"; Permissions: users-modify

[Files]
Source: "{#PortableDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\install_usrp_driver.bat"; StatusMsg: "Installing USRP B210 WinUSB driver..."; Flags: runhidden waituntilterminated; Tasks: usrpdriver
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
