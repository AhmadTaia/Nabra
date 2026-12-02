@echo off
rem Double-click to open Nabra settings (API key, shortcut keys, where notes go).
cd /d "%~dp0"
start "" ".venv\Scripts\pythonw.exe" settings.py
