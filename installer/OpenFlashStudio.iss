; OpenFlash Studio — Inno Setup 安装脚本（按用户安装，无需管理员权限）
; 构建：ISCC.exe installer\OpenFlashStudio.iss
#define MyAppName "OpenFlash Studio"
#define MyAppVersion "9.1.2-r7"
#define MyAppPublisher "ZERO STUDIO"
#define MyAppExeName "OpenFlashStudio.exe"
#define MyAppId "{{B7D6E4A2-2E8C-4C1B-9A4F-3E1D5C7B9A10}"

[Setup]
AppId={#MyAppId}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppCopyright=GPL-3.0-or-later
DefaultDirName={localappdata}\Programs\OpenFlashStudio
DefaultGroupName=OpenFlash Studio
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=OpenFlashStudio-Setup-9.1.2-r7
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupLogging=yes
CloseApplications=yes
RestartApplications=no
UsePreviousAppDir=yes
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
VersionInfoVersion=9.1.2.7
VersionInfoProductVersion=9.1.2.7
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription={#MyAppName} Installer

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务："; Flags: checkedonce

[Files]
Source: "..\dist\OpenFlashStudio.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "installed.flag"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; DestName: "README.md"; Flags: ignoreversion
Source: "..\DISCLAIMER.md"; DestDir: "{app}"; DestName: "DISCLAIMER.md"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; DestName: "LICENSE"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\OpenFlash Studio"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\OpenFlash Studio"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "启动 OpenFlash Studio"; Flags: nowait postinstall skipifsilent
