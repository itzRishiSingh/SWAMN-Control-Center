param(
    [string]$InstallDir = ""
)

$ErrorActionPreference = "SilentlyContinue"
if (-not $InstallDir) {
    $ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
    $InstallDir = $ScriptDir
}

# Remove shortcuts
$DesktopDir = [Environment]::GetFolderPath("Desktop")
if (-not $DesktopDir) { $DesktopDir = Join-Path $env:USERPROFILE "Desktop" }
$StartMenuDir = [Environment]::GetFolderPath("Programs")
if (-not $StartMenuDir) { $StartMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs" }

foreach ($ShortcutPath in @(
    (Join-Path $DesktopDir "SWAMN Control Center.lnk"),
    (Join-Path $StartMenuDir "SWAMN Control Center.lnk")
)) {
    if (Test-Path $ShortcutPath) {
        Remove-Item -Path $ShortcutPath -Force
    }
}

# Remove Uninstall registry key
$RegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\SWAMNControlCenter"
if (Test-Path $RegPath) {
    Remove-Item -Path $RegPath -Recurse -Force
}

# Remove install folder (deferred if running from inside it)
if (Test-Path $InstallDir) {
    Start-Process -FilePath "cmd.exe" -ArgumentList "/c timeout /t 2 /nobreak >nul & rmdir /s /q `"$InstallDir`"" -WindowStyle Hidden
}

Write-Host "SWAMN Control Center uninstalled." -ForegroundColor Green
