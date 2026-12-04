@echo off
rem Builds the English Muv-Luv (Xbox 360) from your own 360 and Steam copies.
rem Your 360 game (its disc image or folder) and Steam folder are only read; the
rem result goes to "Muv-Luv English".
rem Opens the builder's window; with arguments (see x360\x360_prepare.py --help)
rem it builds in this console instead.
setlocal
cd /d "%~dp0"

call :findpy
if defined PY goto havepy

echo.
echo The builder needs Python 3.10 or newer. This PC doesn't have it, or only an
echo older version.
echo.
choice /C YN /N /M "Install Python 3.14 now? [Y/N] "
if errorlevel 2 goto nopython
where winget >nul 2>&1 || goto nowinget
echo.
echo Installing Python 3.14 with winget (Windows' own app installer), just for your
echo Windows account, no administrator needed. This takes a minute or two...
winget install --id Python.Python.3.14 --exact --scope user --silent --accept-package-agreements --accept-source-agreements
call :findpy
if defined PY goto havepy
echo.
echo Python was installed, but this window can't see it yet. Close this window and
echo double-click "Build English.bat" again.
pause
exit /b 1

:nowinget
echo.
echo Windows' app installer (winget) isn't available here, so the Python download
echo page opens instead. Install Python 3 from there, tick "Add python.exe to PATH"
echo during setup, then run this again.
start "" https://www.python.org/downloads/
pause
exit /b 1

:nopython
echo.
echo Get Python 3.10 or newer from https://www.python.org/downloads/
echo and tick "Add python.exe to PATH" during setup, then run this again.
pause
exit /b 1

:havepy
echo Installing the Python packages the patcher uses...
%PY% -m pip install --disable-pip-version-check -q -r requirements-x360.txt
if errorlevel 1 (
    echo Installing the packages failed; see the message above.
    pause
    exit /b 1
)

if not "%~1"=="" goto console
%PY% -c "import tkinter" >nul 2>&1 || goto console
rem the window opens under pythonw (no console) and this one closes
%PY% x360\x360_gui.py --detach
exit /b 0

:console
%PY% x360\x360_prepare.py %*
if errorlevel 1 (
    echo.
    echo The build stopped with an error; see the message above.
    pause
    exit /b 1
)
echo.
echo Done. Put the newly created "Muv-Luv English" folder on your Xbox and simply run default.xex.
pause
exit /b 0

rem PY = a Python 3.10 or newer: the py launcher, python on PATH, or where Python
rem installs itself (found even before this window's PATH knows about a new install)
:findpy
set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=py -3"
if defined PY exit /b 0
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=python"
if defined PY exit /b 0
for /d %%d in ("%LOCALAPPDATA%\Programs\Python\Python3*" "%ProgramFiles%\Python3*") do (
    if not defined PY if exist "%%~d\python.exe" (
        "%%~d\python.exe" -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set PY="%%~d\python.exe"
    )
)
exit /b 0
