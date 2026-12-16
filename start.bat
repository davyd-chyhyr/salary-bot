@echo off
rem Запуск бота «Грошовик»: активуємо venv і стартуємо bot.py
chcp 65001 >nul
cd /d "%~dp0"
call venv\Scripts\activate.bat
python bot.py
pause
