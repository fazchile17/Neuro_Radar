# Operación y verificación

## Demo y pruebas

Instala la demo según [su README](../prototipo/README.md). Desde `prototipo/`:

```powershell
.\.venv\Scripts\python.exe -m neuroradar.envcheck
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe scripts\validar_sesion_trl4.py --autoprueba
```

La autoprueba verifica el validador con entradas sintéticas. Para revisar una captura autorizada, usa `--sesion RUTA_DE_LA_SESION` en lugar de `--autoprueba`. Una prueba con archivos no demuestra que tu puerto físico funcione ni que el registro tenga validez clínica.

La web ofrece `/api/config`, `POST /api/ejecutar`, `POST /api/importar` y reportes de ejecuciones. La pantalla masiva usa `/api/masivo/`. La tarea experimental usa `/api/tarea`. No expongas esta demo local como servicio público. Si cambió el puerto, usa el que el servidor imprime.

Puedes regenerar el modelo sintético con `.\.venv\Scripts\python.exe scripts\exportar_resultados_demo.py --entrenar --salida salidas\demo`; escribe archivos **en tu copia local** y puede reemplazar el JSON del baseline. Hazlo en una rama o copia de trabajo si quieres preservar la referencia distribuida.

## Captura Windows

Sigue el [inicio del visor](../proto/NeuroRadar_Visor_EEG_Windows/README.md). Si COM aparece pero no se reciben paquetes, verifica el puerto al desconectar/reconectar el adaptador, el estado de emparejamiento y que no lo esté usando otro proceso. Un COM visible no prueba recepción EEG. Si solo ves RAW, verifica contacto estable y deja que se complete una ventana; después de pausar o con mala señal se vuelve a llenar. Usa **Detener** antes de cambiar de puerto o cerrar.
