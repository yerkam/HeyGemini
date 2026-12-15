@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

echo === Hey Gemini Setup ===
echo.

set "PYTHON_CMD="
where python >nul 2>&1
if %errorlevel%==0 (
    set "PYTHON_CMD=python"
) else (
    where py >nul 2>&1
    if %errorlevel%==0 (
        set "PYTHON_CMD=py -3"
    )
)

if "%PYTHON_CMD%"=="" (
    echo [ERROR] Python 3 was not found in PATH.
    echo Please install Python 3.10+ from https://www.python.org/downloads/ and re-run setup.bat.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/4] Creating virtual environment ^(.venv^)...
    %PYTHON_CMD% -m venv .venv
    if %errorlevel% neq 0 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
) else (
    echo [1/4] Virtual environment ^(.venv^) already exists.
)

echo [2/4] Installing Python dependencies...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>&1
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo [ERROR] Failed to install dependencies.
    pause
    exit /b 1
)

if not exist "config.json" (
    echo [3/4] Creating config.json from config.example.json...
    copy /Y "config.example.json" "config.json" >nul
) else (
    echo [3/4] config.json already exists ^(kept existing settings^).
)

set "MODEL_DIR=models\vosk-model-small-en-us-0.15"
set "MODEL_URL=https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"
set "MODEL_ZIP=models\vosk-model-small-en-us-0.15.zip"

if not exist "%MODEL_DIR%\am\final.mdl" (
    echo [4/4] Downloading offline Vosk speech model ^(~40 MB^)...
    if not exist "models" mkdir models
    powershell -NoProfile -ExecutionPolicy Bypass -Command "try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri '%MODEL_URL%' -OutFile '%MODEL_ZIP%' -UseBasicParsing; Expand-Archive -Path '%MODEL_ZIP%' -DestinationPath 'models' -Force; Remove-Item '%MODEL_ZIP%' -Force } catch { Write-Error $_; exit 1 }"
    if %errorlevel% neq 0 (
        echo [ERROR] Failed to download or extract the Vosk model.
        echo You can download it manually from %MODEL_URL% and extract it into the models\ folder.
        pause
        exit /b 1
    )
) else (
    echo [4/4] Vosk model already present.
)

echo.
echo === Setup Complete! ===
echo Next steps:
echo   1. Run calibrate.bat once while Antigravity is open ^(with Voice Mode OFF^).
echo   2. Run start.bat ^(with console logs^) or start_background.vbs ^(silent tray mode^).
echo   3. Optional: run toggle_startup.bat to start automatically with Windows.
echo.
pause
