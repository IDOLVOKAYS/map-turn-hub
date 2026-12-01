@echo off
cd /d "%~dp0"
powershell -NoProfile -Command "Start-Process pythonw -ArgumentList 'app.py' -Verb RunAs"
