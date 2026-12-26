@echo off
cd /d "%~dp0\.."
start "VideoNotes Desktop" "%~dp0..\node_modules\electron\dist\electron.exe" "%~dp0\.."
