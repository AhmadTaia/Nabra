@echo off
rem Double-click to open Sawt settings (API key, shortcut keys, where notes go).
cd /d "%~dp0"
start "" ".venv\Scripts\pythonw.exe" settings.py
