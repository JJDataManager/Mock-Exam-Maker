@echo off
setlocal
cd /d "%~dp0"

set "PYTHON_CMD=python"
py -3.12 --version >nul 2>&1
if not errorlevel 1 set "PYTHON_CMD=py -3.12"

echo [1/3] Collecting third-party licenses cleanly (no local PC paths)...
%PYTHON_CMD% generate_licenses.py "THIRD_PARTY_LICENSES.txt"
if errorlevel 1 (
    echo Failed to generate THIRD_PARTY_LICENSES.txt
    pause
    exit /b 1
)

echo [2/3] Compiling MockExamMaker with PyInstaller...
%PYTHON_CMD% -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name MockExamMaker ^
    --icon "Icon.ico" ^
    --add-data "Icon.ico;." ^
    --add-data "EULA.txt;." ^
    --add-data "LICENSE.txt;." ^
    --add-data "README.txt;." ^
    --add-data "THIRD_PARTY_LICENSES.txt;." ^
    --add-data "templates\boards.json;templates" ^
    --add-data "templates\covers;templates\covers" ^
    main.py
if errorlevel 1 (
    echo PyInstaller build failed.
    pause
    exit /b 1
)

echo [3/3] Copying EULA.txt, LICENSE.txt, README.txt, and THIRD_PARTY_LICENSES.txt into dist folder...
copy /Y "EULA.txt" "dist\EULA.txt" >nul
copy /Y "LICENSE.txt" "dist\LICENSE.txt" >nul
copy /Y "README.txt" "dist\README.txt" >nul
copy /Y "THIRD_PARTY_LICENSES.txt" "dist\THIRD_PARTY_LICENSES.txt" >nul

echo Done! Files in dist:
dir /b "dist"
pause
endlocal
