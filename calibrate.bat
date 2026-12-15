@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment not found. Please run setup.bat first.
    pause
    exit /b 1
)

if /I "%~1"=="--stop" (
    ".venv\Scripts\python.exe" app.py --calibrate-stop
    echo.
    pause
    exit /b %errorlevel%
)

".venv\Scripts\python.exe" app.py --calibrate
echo.
set /p "DO_STOP=Also calibrate the 'Stop Voice mode' button for 'Stop Gemini'? [Y/n]: "
if /I "%DO_STOP%"=="n" goto :done
if /I "%DO_STOP%"=="no" goto :done

echo.
echo Start Voice Mode in Antigravity now, then press any key when ready to calibrate the Stop button...
pause >nul
".venv\Scripts\python.exe" app.py --calibrate-stop

:done
echo.
pause
