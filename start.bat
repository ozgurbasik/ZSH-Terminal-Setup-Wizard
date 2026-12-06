@echo off
setlocal
set "HERE=%~dp0"
set "HERE=%HERE:~0,-1%"
wsl.exe --status >nul 2>&1
if errorlevel 1 goto nowsl
wsl.exe -e true >nul 2>&1
if errorlevel 1 goto nowsl
wsl.exe --cd "%HERE%" -- bash ./start.sh
set "RC=%errorlevel%"
if not "%RC%"=="0" pause
exit /b %RC%

:nowsl
echo WSL (Windows Subsystem for Linux) with a Linux distribution is required to run the wizard.
echo If WSL is installed but has no Linux distribution, run: wsl --install -d Ubuntu
set /p ANSWER="Install WSL now? (needs admin, then a restart) [y/N] "
if /i "%ANSWER%"=="y" (
  powershell -Command "Start-Process wsl -ArgumentList '--install' -Verb RunAs"
  echo After the installation finishes, restart your computer and run start.bat again.
  pause
  exit /b 0
)
echo Install WSL later with "wsl --install" and run start.bat again.
pause
exit /b 1
