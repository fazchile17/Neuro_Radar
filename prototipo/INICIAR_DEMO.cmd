@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Falta el entorno virtual de NeuroRadar.
  echo Creelo en esta carpeta, sin tocar otros proyectos:
  echo   py -3 -m venv .venv
  echo   .venv\Scripts\python.exe -m pip install -r requirements.txt
  exit /b 1
)
".venv\Scripts\python.exe" -c "import neuroradar"
if errorlevel 1 (
  echo El paquete neuroradar no esta instalado en este entorno.
  echo Desde esta carpeta, ejecute una sola vez:
  echo   .venv\Scripts\python.exe -m pip install -e .
  echo El arranque no instala dependencias por si solo.
  exit /b 1
)
".venv\Scripts\python.exe" -m neuroradar.envcheck
if errorlevel 1 (
  echo El entorno no supero la comprobacion. No se reinstalaron paquetes.
  exit /b 1
)
echo Si el puerto 8090 esta ocupado, el programa buscara otro entre 8090 y 8100.
echo No se detiene ningun proceso ajeno.
".venv\Scripts\python.exe" -m neuroradar servir
exit /b %ERRORLEVEL%
