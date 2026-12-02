@echo off
rem Double-click to start Sawt in the background (no console). Log: sawt.log
cd /d "%~dp0"
start "" ".venv\Scripts\pythonw.exe" sawt.py
