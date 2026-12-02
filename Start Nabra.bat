@echo off
rem Double-click to start Nabra in the background (no console). Log: nabra.log
cd /d "%~dp0"
start "" ".venv\Scripts\pythonw.exe" nabra.py
