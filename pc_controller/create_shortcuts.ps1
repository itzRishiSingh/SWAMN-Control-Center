param(
    [string]$ExePath = "",
    [string]$IconPath = ""
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path

if (-not $ExePath) {
    $ExePath = Join-Path $ScriptDir "dist\SWAMN_Control_Center\SWAMN_Control_Center.exe"
}
if (-not $IconPath) {
    $IconPath = Join-Path $ScriptDir "swamn_icon.ico"
}

if (-not (Test-Path $ExePath)) {
    throw "Executable not found at: $ExePath"
}

$ExePath = (Resolve-Path $ExePath).Path
$WorkDir = Split-Path -Parent $ExePath
if (Test-Path $IconPath) {
    $IconPath = (Resolve-Path $IconPath).Path
} else {
    $IconPath = $ExePath
}

$WshShell = New-Object -ComObject WScript.Shell

$DesktopDir = [Environment]::GetFolderPath("Desktop")
if (-not $DesktopDir) { $DesktopDir = Join-Path $env:USERPROFILE "Desktop" }
$StartMenuDir = [Environment]::GetFolderPath("Programs")
if (-not $StartMenuDir) { $StartMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs" }

$Targets = @(
    (Join-Path $DesktopDir "SWAMN Control Center.lnk"),
    (Join-Path $StartMenuDir "SWAMN Control Center.lnk")
)

foreach ($ShortcutPath in $Targets) {
    $Shortcut = $WshShell.CreateShortcut($ShortcutPath)
    $Shortcut.TargetPath = $ExePath
    $Shortcut.WorkingDirectory = $WorkDir
    $Shortcut.IconLocation = "$IconPath,0"
    $Shortcut.Description = "Launch SWAMN Control Center"
    $Shortcut.Save()
    Write-Host "Created shortcut: $ShortcutPath"
}
