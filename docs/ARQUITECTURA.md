# Arquitectura de NeuroRadar

Los dos programas son locales e independientes. El visor se ocupa de adquisición; la web tiene su propia importación, tratamiento, tarea experimental y almacenamiento. No hay agentes de IA ni servicio de nube en esta implementación.

```mermaid
flowchart TD
    subgraph W["Prototipo web"]
        UI["HTML y JavaScript"] --> API["FastAPI"]
        API --> IO["Generador sintético o CSV/EDF importado"]
        IO --> Q["Calidad y preprocesamiento"]
        Q --> F["Características estimables"]
        F --> G{"¿Origen sintético y calidad suficiente?"}
        G -->|Sí| ML["Baseline sintético A / B / C"]
        G -->|No| AB["Abstención del clasificador"]
        ML --> J["Reporte"]
        AB --> J
        API --> MAS["Importador masivo independiente"]
        MAS --> D[("Archivos locales por sujeto y sesión")]
        API --> T["Go/NoGo y alineación experimental"]
    end
    subgraph V["Visor Windows"]
        COM["Adaptador / COM"] --> PAR["Parser ThinkGear"]
        PAR --> RAW["Señal cruda y registro CSV"]
        PAR --> FREQ["Ventana de señal válida y bandas"]
        FREQ --> GUI["Tkinter: checklist y feedback"]
    end
```

| Módulo | Cómo se usa |
| --- | --- |
| `prototipo/src/neuroradar/api`, `web/` | Sirve API y frontend local. `/health` confirma proceso, no calidad ni disponibilidad de un EEG. |
| `io/`, `synthetic/`, `quality/`, `preprocessing/`, `features/` | Adquiere el registro de archivo o generador, verifica metadatos/calidad, aplica filtros si hay muestras suficientes y marca rasgos no estimables. |
| `modeling/`, `modelos/`, `reports/` | Evalúa el baseline sintético y crea reportes JSON/HTML. No acepta modelos pickle. |
| `mass/` | Valida esquema de dispositivo; almacena, compara y exporta por sujeto/sesión. |
| `tasks/` | Go/NoGo experimental; estima tiempos del navegador y verifica el alineamiento cuando existen metadatos suficientes. |
| `proto/NeuroRadar_Visor_EEG_Windows/` | pyserial para el puerto, Tkinter para la interfaz, `capturar_eeg.py` para decodificar y `eeg_bandas.py` para la ventana espectral. |

```mermaid
sequenceDiagram
    participant U as Persona usuaria
    participant V as Visor Windows
    participant P as Puerto COM
    participant D as Archivos locales
    U->>V: Iniciar con puerto y baudrate
    V->>P: Abrir y leer
    P-->>V: Paquetes ThinkGear
    V->>D: Escribir muestras y resumen
    opt Ventana continua válida
        V-->>U: Mostrar bandas seleccionadas
    end
    U->>V: Detener
    V->>P: Cerrar puerto
    V->>D: Finalizar sesión
```
