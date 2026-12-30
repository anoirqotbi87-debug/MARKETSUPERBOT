; Script Inno Setup 6 de l'installeur Windows MarketSuperBot.
;
; Prerequis : PyInstaller a produit ..\dist\MarketSuperBot\MarketSuperBot.exe
; Compilation : ISCC.exe desktop\installer.iss /DMyAppVersion=1.1.1
; Sortie      : release\MarketSuperBot-Setup.exe (installation par utilisateur, sans droits admin)
;
; Langue : l'installeur est traduit en francais et en anglais (choix a l'ouverture de
; l'installation). La langue choisie est ecrite dans %LOCALAPPDATA%\MarketSuperBot\language.txt
; (uniquement si ce fichier n'existe pas encore) ; le lanceur et le dashboard la lisent.

#ifndef MyAppVersion
  #define MyAppVersion "1.1.1"
#endif

#define MyAppName "MarketSuperBot"
#define MyAppPublisher "MarketSuperBot"
#define MyAppExeName "MarketSuperBot.exe"

[Setup]
AppId={{8F3C2B7A-5D4E-4C9B-9A61-2E7D4F1B6C90}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
VersionInfoVersion={#MyAppVersion}
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\release
OutputBaseFilename=MarketSuperBot-Setup
SetupIconFile=assets\logo.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupLogging=yes
UninstallDisplayName={#MyAppName}
DisableWelcomePage=no
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
french.UninstallShortcut=Desinstaller {#MyAppName}
english.UninstallShortcut=Uninstall {#MyAppName}

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\{#MyAppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{group}\{cm:UninstallShortcut}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Les donnees utilisateur (.env, logs, runtime) restent dans %LOCALAPPDATA%\MarketSuperBot
; pour ne pas effacer les journaux ni la configuration en cas de simple mise a jour.

[Code]
function ActiveLanguage(): String;
begin
  Result := ExpandConstant('{language}');
  if CompareText(Result, 'french') = 0 then
    Result := 'fr'
  else
    Result := 'en';
end;

procedure WriteLanguagePreference();
var
  LangDir: String;
  LangFile: String;
begin
  LangDir := ExpandConstant('{localappdata}\MarketSuperBot');
  LangFile := LangDir + '\language.txt';
  // Ne jamais ecraser un choix deja fait dans le lanceur : on n'ecrit que si absent.
  if FileExists(LangFile) then
    Exit;
  if not ForceDirectories(LangDir) then
    Exit;
  SaveStringToFile(LangFile, ActiveLanguage() + #13#10, False);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    WriteLanguagePreference();
end;
