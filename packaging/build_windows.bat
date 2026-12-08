@echo off
setlocal
cd /d "%~dp0\.."
python -m pip install --upgrade pip
python -m pip install -r requirements.txt pyinstaller
python -m PyInstaller --noconfirm --clean --distpath . --workpath "%TEMP%\queststudio_build" packaging\QuestStudio.spec
if exist QuestStudio.exe (
    echo Built QuestStudio.exe successfully!
) else (
    echo Build failed.
    exit /b 1
)
endlocal

