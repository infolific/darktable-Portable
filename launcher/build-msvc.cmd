@echo off
rem Builds darktablePortable.exe with Microsoft Visual C++.
rem Needs Visual Studio or its Build Tools with the C++ workload.
setlocal
cd /d "%~dp0"

rem Outside a developer prompt, find Visual Studio's build tools with vswhere.
where cl >nul 2>nul
if not errorlevel 1 goto build
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
for /f "usebackq delims=" %%i in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSDIR=%%i"
if not defined VSDIR goto novs
call "%VSDIR%\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
cd /d "%~dp0"

:build
rc /nologo /fo darktablePortable.res darktablePortable.rc || exit /b 1
cl /nologo /O2 /W4 /MT /DUNICODE /D_UNICODE /D_CRT_SECURE_NO_WARNINGS ^
   darktablePortable.c darktablePortable.res ^
   /Fe:darktablePortable.exe ^
   /link /SUBSYSTEM:WINDOWS /MANIFEST:NO /DYNAMICBASE /NXCOMPAT /guard:cf ^
   shlwapi.lib shell32.lib user32.lib kernel32.lib || exit /b 1
del /q darktablePortable.obj darktablePortable.res 2>nul
exit /b 0

:novs
echo Visual Studio C++ build tools not found.
exit /b 1
