@echo off
REM Construit Eventail.exe (Windows) avec PyInstaller. Prérequis : Python 3 installé.
cd /d "%~dp0"
python -m pip install --upgrade pip >nul
python -m pip install reportlab pypdf pyinstaller
python -m PyInstaller --noconfirm --onefile --windowed --name Eventail --collect-all reportlab eventail_gui.py
echo.
echo Executable : %~dp0dist\Eventail.exe
pause
