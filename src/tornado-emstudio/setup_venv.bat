@echo off
setlocal
cd /d "%~dp0"
set "PYVER=3.13"
if "%OPENEMS_PATH%"=="" set "OPENEMS_PATH=C:\opt\openEMS"
set "PY=.venv\Scripts\python.exe"
echo === Tornado EMStudio: creazione del venv in %~dp0.venv ===
echo Log: %~dp0setup.log
echo. > setup.log
echo [1/4] Creo il venv (Python %PYVER%)
if not exist "%PY%" (
  py -%PYVER% -m venv .venv >> setup.log 2>&1
  if errorlevel 1 goto :err
)
echo [2/4] Aggiorno pip
"%PY%" -m pip install --upgrade pip >> setup.log 2>&1
echo [3/4] Installo le dipendenze da requirements.txt
"%PY%" -m pip install -r requirements.txt >> setup.log 2>&1
if errorlevel 1 goto :err
echo [4/4] Collego openEMS da %OPENEMS_PATH%
for %%F in ("%OPENEMS_PATH%\python\CSXCAD*.whl") do "%PY%" -m pip install --force-reinstall --no-deps "%%~F" >> setup.log 2>&1
for %%F in ("%OPENEMS_PATH%\python\openEMS*.whl") do "%PY%" -m pip install --force-reinstall --no-deps "%%~F" >> setup.log 2>&1
echo.
"%PY%" tools\check_env.py
echo.
echo Fatto. Per provare il tema: .venv\Scripts\python.exe tools\theme_demo.py
if "%1"=="" pause
exit /b 0
:err
echo.
echo ERRORE: vedi setup.log (ultime righe sotto)
powershell -NoProfile -Command "Get-Content setup.log -Tail 20"
if "%1"=="" pause
exit /b 1
