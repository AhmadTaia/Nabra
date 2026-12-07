@echo off
rem One-click install (and update) of Nabra: download this file from github.com/AhmadTaia/Nabra/releases and
rem double-click it. It downloads Nabra-Windows.zip from the same release (Nabra with its own Python and every part
rem it needs, nothing else to install), puts it in %LOCALAPPDATA%\Programs\Nabra, adds it to the Start menu and
rem starts it. Running it again updates Nabra and keeps your settings.
setlocal
title Installing Nabra
set "DEST=%LOCALAPPDATA%\Programs\Nabra"
echo.
echo  Installing Nabra...
echo.
echo  [1/3] Downloading (about 35 MB)...
powershell -NoProfile -Command "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol='Tls12'; $t=Join-Path $env:TEMP 'nabra-install'; Remove-Item $t -Recurse -Force -ErrorAction SilentlyContinue; New-Item -ItemType Directory $t | Out-Null; $z=Join-Path $t 'Nabra-Windows.zip'; Invoke-WebRequest 'https://github.com/AhmadTaia/Nabra/releases/latest/download/Nabra-Windows.zip' -OutFile $z -UseBasicParsing; Expand-Archive $z (Join-Path $t 'app')" || goto :fail

echo  [2/3] Installing...
rem an older copy that is running is stopped first, so its files can be replaced
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter 'Name like ''python%%''' | Where-Object { $_.CommandLine -like ('*' + $env:DEST + '*') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
robocopy "%TEMP%\nabra-install\app" "%DEST%" /E /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 goto :fail
powershell -NoProfile -Command "$s=New-Object -ComObject WScript.Shell; $m=Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'; foreach ($p in @(@('Nabra','nabra.py'), @('Nabra Settings','settings.py'))) { $l=$s.CreateShortcut((Join-Path $m ($p[0] + '.lnk'))); $l.TargetPath=Join-Path $env:DEST 'python\pythonw.exe'; $l.Arguments=$p[1]; $l.WorkingDirectory=$env:DEST; $l.IconLocation=(Join-Path $env:DEST 'logo.ico') + ',0'; $l.Save() }" || goto :fail
rmdir /s /q "%TEMP%\nabra-install" 2>nul

echo  [3/3] Starting Nabra...
start "" /D "%DEST%" "%DEST%\python\pythonw.exe" nabra.py
echo.
echo  Done! Nabra is in your Start menu. The first time, its settings ask for your free Gemini key.
timeout /t 8 >nul
exit /b 0

:fail
echo.
echo  Something went wrong (no internet?). Run this file again, or see github.com/AhmadTaia/Nabra.
pause
exit /b 1
