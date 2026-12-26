@echo off
rem Builds darktablePortable.exe, darktablePortable-ThisFile.exe and
rem darktablePortable-MatchingJPG.exe with Microsoft Visual C++.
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
call :compile darktablePortable || exit /b 1
call :compile darktablePortable-ThisFile /DOPEN_THIS_FILE || exit /b 1
call :compile darktablePortable-MatchingJPG /DOPEN_MATCHING_JPG || exit /b 1
exit /b 0

rem %1 = name of the .exe, %2 = extra define (optional)
:compile
rc /nologo %2 /fo %1.res darktablePortable.rc || exit /b 1
cl /nologo %2 /O2 /W4 /MT /DUNICODE /D_UNICODE /D_CRT_SECURE_NO_WARNINGS ^
   darktablePortable.c %1.res ^
   /Fo:%1.obj /Fe:%1.exe ^
   /link /SUBSYSTEM:WINDOWS /MANIFEST:NO /DYNAMICBASE /NXCOMPAT /guard:cf ^
   shlwapi.lib shell32.lib user32.lib kernel32.lib || exit /b 1
del /q %1.obj %1.res 2>nul
exit /b 0

:novs
echo Visual Studio C++ build tools not found.
exit /b 1
