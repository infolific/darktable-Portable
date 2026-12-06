@echo off
rem Updates darktable Portable from a newer darktable Portable zip and keeps your settings.
rem Drag the zip onto this file, or double-click it and pick the zip.
rem Everything below is on one line on purpose: the update replaces this file while it runs.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0App\Update.ps1" -Zip "%~1" & echo. & pause & exit /b
