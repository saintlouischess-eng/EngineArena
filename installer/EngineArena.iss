#ifndef PayloadDir
  #define PayloadDir "..\build\installer-payload"
#endif
#ifndef RuntimeInstaller
  #define RuntimeInstaller "..\optional-components\WebView2\MicrosoftEdgeWebView2RuntimeInstallerX64.exe"
#endif
#ifndef WebViewLoader
  #define WebViewLoader "..\build\installer-tools\ArenaWebViewProbe.dll"
#endif

[Setup]
AppId={{579ABF77-881B-49B9-ACE4-E7D302683E37}
AppName=Engine Arena
AppVersion=2.0.10
AppVerName=Engine Arena 2.0.10
AppPublisher=Engine Arena
AppPublisherURL=https://github.com/saintlouischess-eng/EngineArena
AppSupportURL=https://github.com/saintlouischess-eng/EngineArena/issues
AppUpdatesURL=https://github.com/saintlouischess-eng/EngineArena/releases
DefaultDirName={localappdata}\Programs\Engine Arena
DefaultGroupName=Engine Arena
DisableProgramGroupPage=yes
DisableDirPage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
MinVersion=10.0.22000
AppMutex=Local\EngineArena.Desktop.Active
SetupMutex=Local\EngineArena.Setup.Active
CloseApplications=no
RestartApplications=no
UninstallDisplayIcon={app}\EngineArena.exe
OutputDir=..\release
OutputBaseFilename=EngineArenaSetup-2.0.10-win-x64
VersionInfoVersion=2.0.10.0
Compression=lzma2
SolidCompression=yes
DiskSpanning=no
WizardStyle=modern
DisableWelcomePage=no
SetupIconFile=..\ui\engine-arena.ico
WizardImageFile=arena-portrait.png
WizardSmallImageFile=arena-badge.png
WizardImageStretch=yes
SetupLogging=yes
InfoBeforeFile=release-info.txt
UninstallLogMode=append

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked
Name: "repairwebview"; Description: "Run Microsoft WebView2 setup again (usually unnecessary)"; GroupDescription: "Optional runtime setup:"; Flags: unchecked

[Files]
Source: "{#WebViewLoader}"; Flags: dontcopy
Source: "{#PayloadDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#RuntimeInstaller}"; Flags: dontcopy

[Icons]
Name: "{group}\Engine Arena"; Filename: "{app}\EngineArena.exe"; WorkingDir: "{app}"
Name: "{group}\Engine Arena Workspace Manager"; Filename: "{app}\EngineArena.exe"; Parameters: "--workspaces"; WorkingDir: "{app}"
Name: "{group}\User guide"; Filename: "{app}\docs\USER_GUIDE.html"
Name: "{group}\Uninstall Engine Arena"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Engine Arena"; Filename: "{app}\EngineArena.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\Optional\PawnIO_setup.exe"; Description: "Set up optional CPU temperature and core-clock driver (administrator approval)"; Flags: postinstall unchecked shellexec waituntilterminated skipifsilent
Filename: "{app}\EngineArena.exe"; Parameters: "--workspaces"; Description: "Open Workspace Manager to choose or compact your saved workspace"; WorkingDir: "{app}"; Flags: postinstall nowait skipifsilent; Check: HasSavedWorkspace
Filename: "{app}\EngineArena.exe"; Description: "Launch Engine Arena"; WorkingDir: "{app}"; Flags: postinstall nowait skipifsilent; Check: not HasSavedWorkspace

[Code]
#include "WebView2Probe.iss"

const
  WebViewKey = 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

// Offer an explicit choice before an upgrade opens an existing database.
// Keep the check local. Setup never opens SQLite or follows a saved path.
function HasSavedWorkspace: Boolean;
begin
  Result := FileExists(ExpandConstant('{localappdata}\EngineArena\startup-workspace.json')) or
            FileExists(ExpandConstant('{localappdata}\EngineArena\Data\arena.sqlite3')) or
            DirExists(ExpandConstant('{localappdata}\EngineArena\Data\backups'));
end;

function HasRuntimeVersion(Root: Integer): Boolean;
var
  Version: String;
  Packed: Int64;
begin
  Result := RegQueryStringValue(Root, WebViewKey, 'pv', Version);
  if Result then
    Result := StrToVersion(Version, Packed) and (Packed > 0);
end;

function RuntimeAvailable: Boolean;
begin
  // Registry state is diagnostic only: stale/missing registration must not
  // override the same loader API used by the actual desktop application.
  Log(Format('WebView2 registry versions: machine32=%d machine64=%d user32=%d user64=%d', [
     Ord(HasRuntimeVersion(HKLM32)), Ord(HasRuntimeVersion(HKLM64)),
     Ord(HasRuntimeVersion(HKCU32)), Ord(HasRuntimeVersion(HKCU64))]));
  Result := ProbeWebViewRuntime;
end;

function RunRuntimeInstaller(var Code: Integer): Boolean;
begin
  WizardForm.StatusLabel.Caption := 'Installing Microsoft Edge WebView2 Runtime...';
  ExtractTemporaryFile('MicrosoftEdgeWebView2RuntimeInstallerX64.exe');
  Result := Exec(ExpandConstant('{tmp}\MicrosoftEdgeWebView2RuntimeInstallerX64.exe'),
      '/silent /install', '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

#include "WebView2Policy.iss"

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := EnsureWebView2(WizardIsTaskSelected('repairwebview'), NeedsRestart);
end;

procedure InitializeWizard;
begin
  WizardForm.WelcomeLabel2.Caption := 'Set up Engine Arena 2.0.10 for this Windows account.' + #13#10#13#10 +
    'Pause and drain active games, then close Engine Arena before updating. Keep a backup of the whole workspace.' + #13#10#13#10 +
    'Setup includes the desktop, local worker and offline WebView2 installer. Add your own chess engines and opening books.';
end;
