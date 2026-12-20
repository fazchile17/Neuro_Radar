# Contratos de datos, privacidad y validación

| Vía | Entrada | Salida y límite |
| --- | --- | --- |
| Demo base | Sintético o un registro CSV/EDF con metadatos | Reportes de calidad y rasgos; el clasificador A/B/C es exclusivo de señal sintética admisible. El CSV base usa `metadatos.json` y `senal.csv`. |
| Carga masiva | CSV del dispositivo con el [esquema de 14 columnas](../prototipo/docs/ANALISIS_EEG_CARGA_MASIVA.md) | Original, análisis y exportaciones en `prototipo/datos/neuro_radar_data/`. No calcula Welch/FFT de `rawValue` sin frecuencia y unidades validadas. |
| Visor COM | Paquetes ThinkGear | CSV crudo en cuentas ADC, resumen y JSON de sesión. Requiere un mapeo explícito y validado antes de reutilizar sus archivos en otra vía. |

El visor trabaja con 512 Hz nominales y una ventana Hann de 4 segundos (2.048 muestras). Bandas mostradas: Delta **3–4 Hz efectivos** (nominal 0,5–4), Theta 4–8, Alfa 8–12, Beta 12–30 y Gamma 30–100. La exclusión visual opcional de 49–51 Hz no cambia el archivo crudo. Se exige una ventana continua y contacto aceptable antes del feedback. Los porcentajes son potencia relativa, no estados mentales ni indicadores clínicos. La banda útil depende del equipo y del ruido, no solo del filtro.

## Trazabilidad y límites

- Los datos de la demo incluida son sintéticos. Los patrones A/B/C no son subtipos clínicos. El reloj del navegador, del servicio y del EEG no se sincronizan por el mero hecho de registrar timestamps; el Go/NoGo no es TOVA.
- Esta copia no incluye DATOS, grabaciones de personas, salidas, bitácoras, respaldos ni archivos institucionales. La seudonimización no equivale a anonimización. Conserva originales y exportaciones en almacenamiento local autorizado, fuera del repositorio.
- Para validar adquisición física, registra el equipo y su configuración, continuidad de la muestra, calidad de contacto y tiempos; verifica que se pueda rastrear una sesión desde el archivo crudo al informe. Para concluir utilidad profesional hace falta revisión y evidencia de uso, no solo pruebas de software. Este repositorio no acredita un TRL ni una indicación clínica.
- No se asignó una licencia de publicación al código. Confirma los permisos antes de publicar desde GitHub Desktop.
