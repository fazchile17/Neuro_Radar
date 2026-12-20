# Ficha del modelo sintetico_v1

- Formato: `neuroradar-linear-1`
- Dominio permitido: patrones artificiales A, B y C generados por este prototipo
- Orígenes sobre los que puede puntuar: sólo `sintetico`
- Algoritmo: regresión logística con escalado estándar ajustado en los participantes de entrenamiento. C elegido en validación: 0,1
- Semilla: 20261022
- Prueba: P0005, P0010 y P0015, una de cada patrón. Accuracy 1,0. Mayoría: 0,333. Matriz diagonal 3×3
- Intervalo: no estimable (3 participantes; el mínimo técnico es 10)
- Característica excluida siempre: `theta_250_370_ms`
- Uso prohibido: registros reales o públicos, diagnóstico, riesgo clínico, calibración inexistente presentada como confianza

El artefacto completo está en `sintetico_v1.json`. El manifiesto de las 15 señales está en `sintetico_v1.manifiesto.json`.
