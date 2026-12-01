@echo off
chcp 65001 >nul
setlocal
echo === Установка Jarvis Ultra ===
echo.
set "SRC=%~dp0"
set /p DEST="Путь к папке Джарвиса (например C:\Jarvis): "
if not exist "%DEST%\assistant.py" (
    echo Похоже, это не папка Джарвиса: нет assistant.py
    pause
    exit /b 1
)
xcopy /E /Y "%SRC%plugins\*" "%DEST%plugins\" >nul
xcopy /E /Y "%SRC%instagram-bridge\*" "%DEST%instagram-bridge\" >nul
if not exist "%DEST%prime\tests" mkdir "%DEST%prime\tests"
copy /Y "%SRC%prime\tests\test_stage40_ultra.py" "%DEST%prime\tests\" >nul
copy /Y "%SRC%README_ULTRA.md" "%DEST%README_ULTRA.md" >nul
copy /Y "%SRC%QA_REPORT.md" "%DEST%QA_REPORT.md" >nul
copy /Y "%SRC%ultra_console.py" "%DEST%ultra_console.py" >nul
copy /Y "%SRC%Ultra Console.bat" "%DEST%Ultra Console.bat" >nul
if not exist "%DEST%web" mkdir "%DEST%web"
copy /Y "%SRC%web\ultra.html" "%DEST%web\" >nul
copy /Y "%SRC%web\ultra.js" "%DEST%web\" >nul
copy /Y "%SRC%web\ultra.css" "%DEST%web\" >nul
echo.
echo Файлы скопированы.
set /p IG="Установить мост Инстаграма сейчас? Понадобится Node.js ^(д/н^): "
if /i "%IG%"=="д" (
    where node >nul 2>nul
    if errorlevel 1 (
        echo Node.js не найден. Установите с nodejs.org и потом запустите:
        echo     cd instagram-bridge ^&^& npm install
    ) else (
        cd /d "%DEST%instagram-bridge"
        call npm install
        cd /d "%SRC%"
        echo Мост установлен: node bridge.js в папке instagram-bridge.
    )
)
echo.
echo Готово! Скажите Джарвису: перезагрузи навыки
echo Первым делом: "что задали" и "что важного я пропустил"
pause
