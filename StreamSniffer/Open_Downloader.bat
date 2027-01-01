@echo off
cd /d "%~dp0"
if exist "%~dp0__pycache__" rmdir /s /q "%~dp0__pycache__"
where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw -B "%~dp0gui_app.py"
) else (
    start "" python -B "%~dp0gui_app.py"
)
