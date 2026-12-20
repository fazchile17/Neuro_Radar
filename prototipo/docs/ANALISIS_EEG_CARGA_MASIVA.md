# Neuro Radar / Análisis EEG / Carga masiva

Módulo integrado en el prototipo FastAPI + HTML local (versión 0.2.0). Análisis exploratorio de CSV con esquema tipo NeuroSky/ThinkGear. No diagnostica.

## Arranque

```bat
cd prototipo
INICIAR_DEMO.cmd
```

Abrir `http://127.0.0.1:8090/analisis_eeg.html` (también hay un enlace en la página principal).

## Cargar CSV

1. Arrastre o seleccione hasta 100 archivos `.csv`.
2. Asigne `SUJETO_XXX` y `SESION_XXX` (sin nombres reales como ID público).
3. Pulse **Validar selección** y luego **Procesar lote**.
4. Alternativa: **Importar carpeta DATOS del repositorio** (lee `DATOS/*.csv` en la raiz del repositorio, si existe; no se incluye en esta distribucion).

Los originales se conservan en:

`prototipo/datos/neuro_radar_data/sujetos/<SUJETO>/SESION_xxx/original/`

## Patrones y dot plot

En la misma página, pestaña **5. Patrones y dot plot**. Muestra las ocho subbandas como puntos reales frente al tiempo transcurrido, con leyenda para activar o desactivar bandas, zoom con la rueda, desplazamiento y tooltip. La duración sale de los timestamps (inicio, fin, minutos y segundos). Si no hay marcas válidas, la duración queda desconocida. Los patrones (pico, descenso, estabilidad, tendencia, co-variación) son estadísticos y no diagnósticos. La exportación queda en `analisis_temporal/` de cada sesión.

## Visualizar y exportar

- Pestaña **Análisis individual**: estadísticas, advertencias y gráficos.
- Pestaña **Comparación**: barras/boxplots/heatmap tabular (sin mapas cerebrales).
- Pestaña **Exportación**: JSON, Excel, CSV y PNG.
- Matriz para IA futura: `GET /api/masivo/matriz-ia`.

## API principal

| Método | Ruta | Uso |
|---|---|---|
| GET | `/api/masivo/estado` | Estado del módulo |
| POST | `/api/masivo/validar` | Validar un CSV |
| POST | `/api/masivo/importar` | Importar uno |
| POST | `/api/masivo/importar-lote` | Lote multipart |
| POST | `/api/masivo/importar-carpeta` | `{"carpeta":"DATOS"}` |
| GET | `/api/masivo/registros` | Listado |
| GET | `/api/masivo/registros/{sujeto}/{sesion}` | Perfil |
| POST | `/api/masivo/comparar` | Comparación |
| POST | `/api/masivo/reanalizar` | Recalcular |
| GET | `/api/masivo/export/...` | Descargas |

## Supuestos explícitos

- No se asume modelo de hardware, fs de `rawValue` ni unidades físicas de bandas.
- Sin fs y unidades validadas **no** se ejecuta Welch/FFT sobre `rawValue`.
- `attention`/`meditation` son índices propietarios.
- Bandas = métricas del dispositivo, no µV² reconstruidos.
- Procesamiento local; no se envían EEG a servicios externos.

## Pruebas

```bat
.venv\Scripts\python.exe -m pytest
```
