@echo off
chcp 65001 >nul
set "STARTUP_DIR=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "SHORTCUT=%STARTUP_DIR%\HeyGemini.lnk"
set "TARGET=%~dp0start_background.vbs"

if exist "%SHORTCUT%" (
    del "%SHORTCUT%"
    echo Hey Gemini has been REMOVED from Windows Startup.
) else (
    powershell -NoProfile -Command "$ws = New-Object -ComObject WScript.Shell; $sc = $ws.CreateShortcut('%SHORTCUT%'); $sc.TargetPath = 'wscript.exe'; $sc.Arguments = '\"%TARGET%\"'; $sc.WorkingDirectory = '%~dp0'; $sc.Save()"
    echo Hey Gemini has been ADDED to Windows Startup. It will launch automatically when you sign in.
)
echo.
pause
