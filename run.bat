@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ========================================
echo   Text Converter - Setup and Run
echo ========================================
echo.
echo Checking Python...
F:\python\python.exe --version >nul 2>&1
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Python not found: F:\python\python.exe
    pause
    exit /b 1
)
echo Python: F:\python\python.exe
echo.
echo Installing dependencies...
F:\python\python.exe -m pip install keyboard pyperclip pypinyin --disable-pip-version-check -q
echo.
echo   keyboard   - Global keyboard hook
echo   pyperclip  - Clipboard operations
echo   pypinyin   - Chinese to pinyin
echo.
echo Done! Starting program...
echo.
F:\python\python.exe "%~dp0text_converter.py"
pause
