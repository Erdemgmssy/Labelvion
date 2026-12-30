@echo off
setlocal
set "ROOT=%~dp0"
set "INSTALL_ARGS=%*"
if "%~1"=="" set "INSTALL_ARGS=-CreateShortcut"
where pwsh.exe >nul 2>nul
if %ERRORLEVEL%==0 (
  pwsh.exe -NoProfile -ExecutionPolicy Bypass -File "%ROOT%scripts\install-windows.ps1" %INSTALL_ARGS%
) else (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%ROOT%scripts\install-windows.ps1" %INSTALL_ARGS%
)
if not %ERRORLEVEL%==0 (
  echo.
  echo Labelvion installation failed. Review the error above.
  pause
  exit /b %ERRORLEVEL%
)
echo.
pause
endlocal
