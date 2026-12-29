@echo off
REM Construit Eventail.exe et EventailGeo.exe (Windows) avec PyInstaller. Prerequis : Python 3 installe.
cd /d "%~dp0"
python -m pip install --upgrade pip >nul
python -m pip install reportlab pypdf pyinstaller
python -m PyInstaller --noconfirm --onefile --windowed --name Eventail --collect-all reportlab eventail_gui.py
python -m PyInstaller --noconfirm --onefile --windowed --name EventailGeo --collect-all reportlab --add-data "data;data" eventail_geo_gui.py
python -m PyInstaller --noconfirm --onefile --windowed --name ArbreTriangle --collect-all reportlab arbre_triangle_gui.py
echo.
echo Executables : %~dp0dist\Eventail.exe, %~dp0dist\EventailGeo.exe et %~dp0dist\ArbreTriangle.exe
pause
