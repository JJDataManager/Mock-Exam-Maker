@echo off
setlocal
cd /d "%~dp0"

echo [1/3] Generating third-party license file for this app's libraries...
py -3.12 -m piplicenses --packages PySide6 shiboken6 PyMuPDF reportlab pillow fonttools --with-authors --with-urls --with-license-file --format=plain-vertical > THIRD_PARTY_LICENSES.txt
if errorlevel 1 (
    echo Failed to generate THIRD_PARTY_LICENSES.txt
    pause
    exit /b 1
)
py -3.12 -c "lines = open('THIRD_PARTY_LICENSES.raw.txt', encoding='utf-8').readlines(); open('THIRD_PARTY_LICENSES.txt', 'w', encoding='utf-8').writelines([l for l in lines if 'C:\\Users\\' not in l])"
del "THIRD_PARTY_LICENSES.raw.txt"

echo [2/3] Compiling ExamBuilderApp with PyInstaller...
py -3.12 -m PyInstaller --noconfirm --onefile --windowed --name MockExamMaker --icon "icon.ico" --add-data "EULA.txt;." --add-data "LICENSE.txt;." --add-data "README.txt;." --add-data "templates;templates" main.py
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