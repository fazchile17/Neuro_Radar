# Demo web NeuroRadar 0.2.0

Desde esta carpeta en PowerShell, con Python 3.14 disponible:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -e .
.\INICIAR_DEMO.cmd
```

Abre la URL impresa (preferentemente http://127.0.0.1:8090). La app busca otro puerto hasta 8100 si corresponde. Prueba primero **limpio**, luego calidad insuficiente y dominio no validado. Pulsa **Ctrl+C** para cerrar el servidor.

Carga masiva: `/analisis_eeg.html`. Usa solo archivos autorizados y recuerda que la demo guarda los datos **localmente**. Ver [operación](../docs/OPERACION.md) y [esquema del importador](docs/ANALISIS_EEG_CARGA_MASIVA.md).
