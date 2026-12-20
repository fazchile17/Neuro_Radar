# Visor EEG para Windows

Con el equipo y adaptador reconocidos por Windows, instala la dependencia en el entorno del visor y ábrelo:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\Abrir_EEG.bat
```

Elige el **COM que Windows asignó** al dispositivo (COM3 fue un ejemplo), deja **57600** si corresponde al adaptador probado y pulsa **Iniciar**. Si no hay datos, comprueba que no haya otra app leyendo ese puerto. Pausar congela el registro sin liberar el puerto; detener cierra la sesión y el puerto. En **Bandas y feedback** puedes elegir qué curvas se ven.

El visor escribe en `capturas_eeg/` junto al programa: `eeg_crudo.csv`, `resumen_eeg.csv`, `sesion.json`. La demo web no importa automáticamente estos archivos ni se sincroniza con este visor. Consulta [el flujo técnico](../../docs/ARQUITECTURA.md) y [los límites de señal](../../docs/DATOS_Y_VALIDACION.md).
