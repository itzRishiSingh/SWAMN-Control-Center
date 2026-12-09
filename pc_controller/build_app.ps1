param(
    [switch]$SkipShortcuts,
    [switch]$PackageZip,
    [switch]$PackageOnly
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Push-Location $ScriptDir

try {
    if (-not (Test-Path "swamn_icon.ico")) {
        Write-Host "Generating swamn_icon.ico from swamn_logo.jpg..."
        python -c "from PIL import Image; img = Image.open('swamn_logo.jpg'); img.save('swamn_icon.ico', format='ICO', sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])"
        if ($LASTEXITCODE -ne 0) { throw "Icon conversion failed." }
    }

    if (-not $PackageOnly) {
        Write-Host "Building SWAMN Control Center with PyInstaller (--onedir)..."
        python -m PyInstaller --noconfirm --clean SWAMN_Control_Center.spec
        if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed." }
    }

    $DistDir = Join-Path $ScriptDir "dist\SWAMN_Control_Center"
    $ExePath = Join-Path $DistDir "SWAMN_Control_Center.exe"
    if (-not (Test-Path $ExePath)) {
        throw "Build succeeded but executable not found at $ExePath"
    }

    # Ensure writable default config exists beside the executable if not already present
    $DistConfig = Join-Path $DistDir "swamn_config.json"
    if (-not (Test-Path $DistConfig) -and (Test-Path "swamn_config.json")) {
        Copy-Item "swamn_config.json" $DistConfig
    }

    if (-not $SkipShortcuts) {
        & (Join-Path $ScriptDir "create_shortcuts.ps1") -ExePath $ExePath -IconPath (Join-Path $ScriptDir "swamn_icon.ico")
    }

    if ($PackageZip) {
        foreach ($InstallerFile in @("Install_SWAMN.bat", "Install_SWAMN.ps1", "Uninstall_SWAMN.ps1")) {
            if (Test-Path $InstallerFile) {
                Copy-Item $InstallerFile (Join-Path $DistDir $InstallerFile) -Force
            }
        }
        $ZipPath = Join-Path $ScriptDir "SWAMN_Control_Center_Windows.zip"
        if (Test-Path $ZipPath) { Remove-Item $ZipPath -Force }
        Write-Host "Packaging release archive: $ZipPath..."
        python -c "import os, zipfile; src=r'$DistDir'; dst=r'$ZipPath'; zf=zipfile.ZipFile(dst,'w',zipfile.ZIP_DEFLATED); [zf.write(os.path.join(r,f), os.path.relpath(os.path.join(r,f), src)) for r,_,fs in os.walk(src) for f in fs]; zf.close()"
        if ($LASTEXITCODE -ne 0) { throw "Release ZIP creation failed." }
        Write-Host "Release ZIP created: $ZipPath"
    }

    Write-Host "Build complete: $ExePath"
}
finally {
    Pop-Location
}
