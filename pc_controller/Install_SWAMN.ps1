param(
    [string]$InstallDir = "",
    [switch]$Silent,
    [switch]$NoLaunch,
    [switch]$SkipShortcuts
)

$ErrorActionPreference = "Stop"
$SourceDir = Split-Path -Parent $MyInvocation.MyCommand.Path

if (-not $InstallDir) {
    $LocalPrograms = Join-Path $env:LOCALAPPDATA "Programs"
    $InstallDir = Join-Path $LocalPrograms "SWAMN Control Center"
}

$SourceExe = Join-Path $SourceDir "SWAMN_Control_Center.exe"
if (-not (Test-Path $SourceExe)) {
    throw "SWAMN_Control_Center.exe not found in $SourceDir"
}

Write-Host "Installing SWAMN Control Center to: $InstallDir"
New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null

# Preserve user's existing swamn_config.json on upgrade if present
$ExistingConfig = Join-Path $InstallDir "swamn_config.json"
$SavedConfig = $null
if (Test-Path $ExistingConfig) {
    $SavedConfig = Get-Content -Raw -Path $ExistingConfig -Encoding UTF8
}

$ExcludeFiles = @("Install_SWAMN.bat", "Install_SWAMN.ps1")
Get-ChildItem -Path $SourceDir -Force | Where-Object { $ExcludeFiles -notcontains $_.Name } | ForEach-Object {
    $Dest = Join-Path $InstallDir $_.Name
    if ($_.PSIsContainer) {
        if (Test-Path $Dest) { Remove-Item -Path $Dest -Recurse -Force }
        Copy-Item -Path $_.FullName -Destination $Dest -Recurse -Force
    } else {
        Copy-Item -Path $_.FullName -Destination $Dest -Force
    }
}

if ($null -ne $SavedConfig) {
    # Write UTF-8 without BOM so Python json.loads(..., encoding='utf-8') always parses cleanly
    [System.IO.File]::WriteAllText($ExistingConfig, $SavedConfig, (New-Object System.Text.UTF8Encoding($false)))
}

$InstalledExe = Join-Path $InstallDir "SWAMN_Control_Center.exe"
$InstalledIcon = Join-Path $InstallDir "_internal\swamn_icon.ico"
if (-not (Test-Path $InstalledIcon)) { $InstalledIcon = $InstalledExe }

if (-not $SkipShortcuts) {
    # Create Desktop & Start Menu shortcuts
    $WshShell = New-Object -ComObject WScript.Shell
    $DesktopDir = [Environment]::GetFolderPath("Desktop")
    if (-not $DesktopDir) { $DesktopDir = Join-Path $env:USERPROFILE "Desktop" }
    $StartMenuDir = [Environment]::GetFolderPath("Programs")
    if (-not $StartMenuDir) { $StartMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs" }

    foreach ($ShortcutPath in @(
        (Join-Path $DesktopDir "SWAMN Control Center.lnk"),
        (Join-Path $StartMenuDir "SWAMN Control Center.lnk")
    )) {
        try {
            $Shortcut = $WshShell.CreateShortcut($ShortcutPath)
            $Shortcut.TargetPath = $InstalledExe
            $Shortcut.WorkingDirectory = $InstallDir
            $Shortcut.IconLocation = "$InstalledIcon,0"
            $Shortcut.Description = "Launch SWAMN Control Center"
            $Shortcut.Save()
            Write-Host "Shortcut created: $ShortcutPath"
        } catch {
            Write-Warning "Could not create shortcut ${ShortcutPath}: $_"
        }
    }
}

# Register per-user uninstaller in Windows Apps & Features
$UninstallScript = Join-Path $InstallDir "Uninstall_SWAMN.ps1"
if (Test-Path $UninstallScript) {
    try {
        $RegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\SWAMNControlCenter"
        New-Item -Path $RegPath -Force | Out-Null
        Set-ItemProperty -Path $RegPath -Name "DisplayName" -Value "SWAMN Control Center"
        Set-ItemProperty -Path $RegPath -Name "DisplayVersion" -Value "4.1"
        Set-ItemProperty -Path $RegPath -Name "Publisher" -Value "SWAMN"
        Set-ItemProperty -Path $RegPath -Name "InstallLocation" -Value $InstallDir
        Set-ItemProperty -Path $RegPath -Name "DisplayIcon" -Value $InstalledIcon
        Set-ItemProperty -Path $RegPath -Name "UninstallString" -Value "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$UninstallScript`""
        Set-ItemProperty -Path $RegPath -Name "NoModify" -Value 1 -Type DWord
        Set-ItemProperty -Path $RegPath -Name "NoRepair" -Value 1 -Type DWord
    } catch {
        Write-Warning "Could not register Apps & Features entry: $_"
    }
}

Write-Host "SWAMN Control Center installed successfully!" -ForegroundColor Green

if (-not $Silent -and -not $NoLaunch) {
    $Reply = Read-Host "Launch SWAMN Control Center now? (Y/n)"
    if ($Reply -eq "" -or $Reply -match "^[Yy]") {
        Start-Process -FilePath $InstalledExe -WorkingDirectory $InstallDir
    }
}
