@echo off
chcp 65001 >nul
title Jarvis Ultra Console
cd /d "%~dp0"
echo Запускаю Джарвис Ultra Console...
echo.
python ultra_console.py
if errorlevel 1 (
  echo.
  echo Не получилось. Проверьте, что Python установлен и запущен install_ultra.bat
  pause
)
