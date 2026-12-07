@echo off
rem Builds build\Nabra-Setup.exe for a release: build.bat 1.7.0
rem Needs (once): .venv\Scripts\pip install pyinstaller, and Inno Setup 6 (winget install JRSoftware.InnoSetup)
cd /d "%~dp0"
if "%~1"=="" (echo Usage: build.bat VERSION & exit /b 1)
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --windowed --name Nabra --icon "%CD%\logo.ico" ^
  --add-data "%CD%\fonts;fonts" --add-data "%CD%\logo.png;." --add-data "%CD%\logo.ico;." ^
  --collect-data soundcard --hidden-import settings --hidden-import comtypes.stream ^
  --distpath build\dist --workpath build\work --specpath build app.py || exit /b 1
set ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe
if not exist "%ISCC%" set ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe
"%ISCC%" /Q /DAppVersion=%~1 installer.iss || exit /b 1
echo Built build\Nabra-Setup.exe
