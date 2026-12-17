@echo off
title University Admission Bot
cd /d "%~dp0"
echo Starting the server... keep this window open. Close it to stop the website.
start "" cmd /c "timeout /t 4 /nobreak >nul & start http://127.0.0.1:8000/"
".venv\Scripts\python.exe" -m uvicorn app:app
echo.
echo The server stopped. If you see an error above, copy it and send it for help.
pause