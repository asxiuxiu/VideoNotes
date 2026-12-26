@echo off
cd /d "%~dp0\.."
where pythonw.exe >nul 2>nul
if %errorlevel%==0 (
  start "VideoNotes" pythonw.exe "%~dp0..\run.py" --minimized
) else (
  start "VideoNotes" pyw "%~dp0..\run.py" --minimized
)
