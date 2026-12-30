@echo off
setlocal
set "ROOT=%~dp0"
where pwsh.exe >nul 2>nul
if %ERRORLEVEL%==0 (
  pwsh.exe -NoProfile -ExecutionPolicy Bypass -File "%ROOT%scripts\install-windows.ps1" %*
) else (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%ROOT%scripts\install-windows.ps1" %*
)
if not %ERRORLEVEL%==0 (
  echo.
  echo OpenLabel installation failed. Review the error above.
  pause
  exit /b %ERRORLEVEL%
)
echo.
pause
endlocal
