@echo off
call .venv\Scripts\activate
where pyinstaller >nul 2>nul
if errorlevel 1 (
    echo PyInstaller no esta instalado. Instalalo con: pip install pyinstaller
    goto :error
)
pyinstaller build.spec --clean --noconfirm
if errorlevel 1 goto :error
xcopy /E /I /Y engines dist\MusicaDL\engines
xcopy /E /I /Y assets dist\MusicaDL\assets
echo Build completo en dist\MusicaDL\
pause
exit /b 0

:error
echo El build fallo. Revisa la salida de PyInstaller.
pause
exit /b 1
