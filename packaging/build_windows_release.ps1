param(
    [string]$MdiPython = ".\darat\.venv\Scripts\python.exe",
    [string]$RadiocondaPython = "$env:USERPROFILE\radioconda\python.exe",
    [string]$SdrNonGplDir = "..\..\sdr\sdr-mdi-non-gpl",
    [string]$SdrShimsGplDir = "..\..\sdr\sdr-shims-gpl",
    [string]$UsrpDriverDir = "",
    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"

$MdiRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$NonGplPath = (Resolve-Path (Join-Path $MdiRoot $SdrNonGplDir)).Path
$ShimsPath = (Resolve-Path (Join-Path $MdiRoot $SdrShimsGplDir)).Path
$OutPortable = Join-Path $MdiRoot "dist\MDI_Ground_Portable"

Write-Host "=== 1. Building Non-GPL MDI_Ground (--onedir) ==="
$env:SDR_NON_GPL_PATH = $NonGplPath
Push-Location $MdiRoot
try {
    & $MdiPython -m PyInstaller --noconfirm --clean "MDI_Ground.spec"
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller MDI_Ground failed" }
} finally {
    Pop-Location
}

Write-Host "=== 2. Building GPL uhd_fdd_shim (--onedir) ==="
Push-Location $ShimsPath
try {
    & $RadiocondaPython -m PyInstaller --noconfirm --clean "uhd_fdd_shim.spec"
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller uhd_fdd_shim failed" }
} finally {
    Pop-Location
}

Write-Host "=== 3. Assembling Portable Bundle ==="
if (Test-Path $OutPortable) { Remove-Item -Recurse -Force $OutPortable }
New-Item -ItemType Directory -Path $OutPortable | Out-Null

# Copy MDI_Ground output
Copy-Item -Recurse -Force (Join-Path $MdiRoot "dist\MDI_Ground\*") $OutPortable

# Copy mutable default configs (into config/) & writable recordings directory
$CfgOut = Join-Path $OutPortable "config"
New-Item -ItemType Directory -Force -Path $CfgOut | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $OutPortable "drone_recordings") | Out-Null
$EnvSrc = Join-Path $NonGplPath ".env"
if (-not (Test-Path $EnvSrc)) { $EnvSrc = Join-Path $NonGplPath ".env.example" }
Copy-Item -Force $EnvSrc (Join-Path $CfgOut ".env")
$GroundCfgSrc = Join-Path $MdiRoot "darat\core\config\ground_config_override.json"
if (Test-Path $GroundCfgSrc) {
    Copy-Item -Force $GroundCfgSrc (Join-Path $CfgOut "ground_config_override.json")
}
Copy-Item -Force (Join-Path $PSScriptRoot "install_usrp_driver.bat") (Join-Path $OutPortable "install_usrp_driver.bat")

# Optionally bundle WinUSB driver INF folder
if ($UsrpDriverDir -and (Test-Path $UsrpDriverDir)) {
    $DstDrv = Join-Path $OutPortable "drivers\usrp_winusb"
    New-Item -ItemType Directory -Force -Path $DstDrv | Out-Null
    Copy-Item -Recurse -Force (Join-Path $UsrpDriverDir "*") $DstDrv
}

# Copy isolated GPL shims/ folder
$ShimOut = Join-Path $OutPortable "shims"
New-Item -ItemType Directory -Force -Path $ShimOut | Out-Null
Copy-Item -Recurse -Force (Join-Path $ShimsPath "dist\uhd_fdd_shim\*") $ShimOut

# Copy ONLY B2xx firmware/FPGA images from radioconda UHD share dir
$RadioRoot = Split-Path -Parent $RadiocondaPython
$ImgCandidates = @(
    (Join-Path $RadioRoot "Library\share\uhd\images"),
    (Join-Path $RadioRoot "share\uhd\images")
)
$UhdImgsOut = Join-Path $ShimOut "uhd_images"
New-Item -ItemType Directory -Force -Path $UhdImgsOut | Out-Null
foreach ($ImgDir in $ImgCandidates) {
    if (Test-Path $ImgDir) {
        foreach ($Pattern in @("usrp_b200_fw.hex", "usrp_b210_fpga.*", "usrp_b200_bl.*", "usrp_b205mini_*")) {
            Get-ChildItem -Path $ImgDir -Filter $Pattern -ErrorAction SilentlyContinue |
                Copy-Item -Destination $UhdImgsOut -Force
        }
        break
    }
}

# Copy GPL-3.0 compliance files & Corresponding Source (Section 6a)
Copy-Item -Force (Join-Path $ShimsPath "LICENSE") (Join-Path $ShimOut "LICENSE")
Copy-Item -Force (Join-Path $PSScriptRoot "THIRD_PARTY_LICENSES.txt") (Join-Path $ShimOut "THIRD_PARTY_LICENSES.txt")
$ShimSrcOut = Join-Path $ShimOut "src"
New-Item -ItemType Directory -Force -Path $ShimSrcOut | Out-Null
foreach ($f in @("uhd_fdd_shim.py", "uhd_fdd_shim.spec", "requirements.txt", "README.md", "LICENSE")) {
    $fp = Join-Path $ShimsPath $f
    if (Test-Path $fp) { Copy-Item -Force $fp (Join-Path $ShimSrcOut $f) }
}

Write-Host "=== 4. Verifying GPL Isolation (no UHD DLL outside shims/) ==="
$Leaked = Get-ChildItem -Path $OutPortable -Recurse -Filter "*uhd*.dll" |
    Where-Object { $_.FullName -notlike "$ShimOut*" }
if ($Leaked) {
    throw "GPL isolation check failed! Found UHD DLLs outside shims/: $($Leaked.FullName -join ', ')"
}
Write-Host "[OK] Portable bundle ready at: $OutPortable"

if (-not $SkipInstaller) {
    $Iscc = Get-Command "ISCC.exe" -ErrorAction SilentlyContinue
    if (-not $Iscc -and (Test-Path "C:\Program Files (x86)\Inno Setup 6\ISCC.exe")) {
        $Iscc = "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
    }
    if ($Iscc) {
        Write-Host "=== 5. Building Inno Setup Installer ==="
        & $Iscc (Join-Path $PSScriptRoot "MDI_Ground.iss")
        if ($LASTEXITCODE -ne 0) { throw "ISCC failed" }
        Write-Host "[OK] Installer created in $(Join-Path $MdiRoot 'dist\MDI_Ground_Setup.exe')"
    } else {
        Write-Host "[SKIP] Inno Setup (ISCC.exe) not found; portable bundle only."
    }
}
