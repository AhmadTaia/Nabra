@echo off
rem One-click install (and update) of Nabra: download this file from github.com/AhmadTaia/Nabra/releases and
rem double-click it. Gets Python if needed, the latest Nabra into %LOCALAPPDATA%\Programs\Nabra, its parts, and starts
rem it. Running it again updates Nabra and keeps your settings.
setlocal
title Installing Nabra
set "DEST=%LOCALAPPDATA%\Programs\Nabra"
echo.
echo  Installing Nabra. The first time takes a few minutes.
echo.

rem 1. Python 3.11 or newer (python.org's, signed, so Smart App Control allows it)
set "PY="
for /f "delims=" %%p in ('py -3 -c "import sys; print(sys.executable if sys.version_info >= (3, 11) else '')" 2^>nul') do set "PY=%%p"
if not defined PY for /d %%d in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if exist "%%d\python.exe" set "PY=%%d\python.exe"
if defined PY "%PY%" -c "import sys; sys.exit(sys.version_info < (3, 11))" 2>nul || set "PY="
if not defined PY (
  echo  [1/4] Getting Python...
  winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements >nul 2>&1
  set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
) else echo  [1/4] Python found.
if not exist "%PY%" (
  echo.
  echo  Python could not be installed automatically. Install it from python.org ^(tick "Add python.exe to PATH"^),
  echo  then run this file again.
  start "" https://www.python.org/downloads/
  pause
  exit /b 1
)

rem 2. The latest release of Nabra (stops an older copy first; your config.json is kept)
echo  [2/4] Downloading Nabra...
set "SRC="
for /f "delims=" %%s in ('powershell -NoProfile -Command "$ErrorActionPreference='Stop'; [Net.ServicePointManager]::SecurityProtocol='Tls12'; $t=Join-Path $env:TEMP 'nabra-install'; Remove-Item $t -Recurse -Force -ErrorAction SilentlyContinue; New-Item -ItemType Directory $t | Out-Null; $r=Invoke-RestMethod 'https://api.github.com/repos/AhmadTaia/Nabra/releases/latest'; $z=Join-Path $t 'nabra.zip'; Invoke-WebRequest $r.zipball_url -OutFile $z -UseBasicParsing; Expand-Archive $z $t; Get-CimInstance Win32_Process -Filter 'Name like ''python%%''' | Where-Object { $_.CommandLine -like ('*' + $env:DEST + '*') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }; (Get-ChildItem $t -Directory)[0].FullName"') do set "SRC=%%s"
if not defined SRC goto :fail
robocopy "%SRC%" "%DEST%" /E /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 goto :fail

rem 3. Its parts, in its own Python environment
echo  [3/4] Setting up (a minute or two)...
if not exist "%DEST%\.venv\Scripts\python.exe" "%PY%" -m venv "%DEST%\.venv" || goto :fail
"%DEST%\.venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r "%DEST%\requirements.txt" || goto :fail

rem 4. Start it: the first time, its settings window opens and asks for your free Gemini key
echo  [4/4] Starting Nabra...
start "" /D "%DEST%" "%DEST%\.venv\Scripts\pythonw.exe" nabra.py
echo.
echo  Done! Nabra is running. Pressing Save in its settings adds Nabra to your Start menu.
timeout /t 8 >nul
exit /b 0

:fail
echo.
echo  Something went wrong (no internet?). Run this file again, or see github.com/AhmadTaia/Nabra.
pause
exit /b 1
