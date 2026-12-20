# NeuroRadar

Prototipo local de laboratorio para visualizar EEG, revisar calidad y explorar registros. **No diagnostica TEA ni TDAH ni reemplaza una evaluación clínica.**

| Módulo | Qué hace | Carpeta |
| --- | --- | --- |
| Demo web 0.2.0 | Escenarios sintéticos, análisis de CSV/EDF, carga masiva y reportes | [prototipo](prototipo/README.md) |
| Visor EEG Windows | Captura por puerto COM, señal cruda, selección de bandas y exportación local | [visor](proto/NeuroRadar_Visor_EEG_Windows/README.md) |

```mermaid
flowchart LR
    A["Visor: equipo EEG por COM"] --> B["Captura local"]
    C["Demo web: sintético o importación manual"] --> D["Calidad, análisis y reporte"]
    B -. "Sin conexión automática ni formatos equivalentes" .-> C
```

**Demo en Windows:** entra en `prototipo/` y sigue su [inicio rápido](prototipo/README.md). No necesitas un EEG para mostrar los escenarios sintéticos. Para capturar desde el equipo, usa el lanzador del visor.

- [Arquitectura y flujos](docs/ARQUITECTURA.md)
- [Operación, pruebas y diagnóstico de problemas](docs/OPERACION.md)
- [Contratos de datos, privacidad y validación](docs/DATOS_Y_VALIDACION.md)
