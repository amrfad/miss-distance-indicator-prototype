@echo off
setlocal
set "SCRIPT_DIR=%~dp0"
set "DRIVER_DIR=%SCRIPT_DIR%drivers\usrp_winusb"

echo === USRP B210 WinUSB Driver Installer ===
dir /s /b "%DRIVER_DIR%\*.inf" >nul 2>&1
if %errorlevel% equ 0 (
    echo Installing Ettus USRP WinUSB driver from "%DRIVER_DIR%"...
    pnputil /add-driver "%DRIVER_DIR%\*.inf" /subdirs /install
    if %errorlevel% neq 0 (
        echo [WARN] pnputil returned code %errorlevel%. Try running as Administrator.
        exit /b %errorlevel%
    )
    echo [OK] USRP WinUSB driver installation completed.
    exit /b 0
) else (
    echo [INFO] Driver folder not found at "%DRIVER_DIR%".
    echo Please install the Ettus USRP WinUSB driver via:
    echo   https://files.ettus.com/manual/page_transport.html#transport_usb_installwin
    echo or place erllc_uhd_winusb_driver files in "%DRIVER_DIR%" and re-run this script.
    exit /b 0
)
