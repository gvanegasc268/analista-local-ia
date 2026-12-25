@echo off
rem Primera vez: crea el entorno, descarga el motor, el modelo y los datos. Despues solo abre la aplicacion.
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3 -m venv .venv || python -m venv .venv || goto error
  ".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -e . || goto error
)
".venv\Scripts\python.exe" -m analista preparar || goto error
".venv\Scripts\python.exe" -m analista abrir
exit /b 0

:error
echo.
echo No se pudo completar. Revisa el mensaje anterior.
pause
exit /b 1
