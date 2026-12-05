@echo off
rem Imports settings from another darktable into darktable Portable.
rem Double-click this file, or run: ImportSettings.cmd -Source "D:\path\to\settings"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0App\ImportSettings.ps1" %*
echo.
pause
