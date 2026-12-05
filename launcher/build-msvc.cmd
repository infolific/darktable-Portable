@echo off
rem Builds DarktablePortable.exe with Microsoft Visual C++.
rem Run from a "Developer Command Prompt for VS" (or after vcvars64.bat).
setlocal
cd /d "%~dp0"
rc /nologo /fo DarktablePortable.res DarktablePortable.rc || exit /b 1
cl /nologo /O2 /W4 /MT /DUNICODE /D_UNICODE /D_CRT_SECURE_NO_WARNINGS ^
   DarktablePortable.c DarktablePortable.res ^
   /Fe:DarktablePortable.exe ^
   /link /SUBSYSTEM:WINDOWS /MANIFEST:NO /DYNAMICBASE /NXCOMPAT /guard:cf ^
   shlwapi.lib shell32.lib user32.lib kernel32.lib || exit /b 1
del /q DarktablePortable.obj DarktablePortable.res 2>nul
endlocal
