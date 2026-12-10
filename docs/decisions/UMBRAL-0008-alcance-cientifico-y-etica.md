# UMBRAL-0008 — Alcance científico y límites éticos

- Estado: Aceptada
- Fecha: 2026-12-10

## Contexto
El proyecto investiga Shor, ECDLP y la amenaza cuántica a Bitcoin. Esto puede malinterpretarse o derivar en usos dañinos.

## Alternativas consideradas
1. Excluir la criptografía: pierde una línea de investigación legítima.
2. Sin límites explícitos: riesgo de uso indebido y de afirmaciones engañosas.
3. Investigación limitada a instancias de juguete, estimación de recursos y documentación, con taxonomía de evidencia obligatoria.

## Decisión
Opción 3:
- Solo números, curvas y claves **sintéticos** generados por el propio experimento y de tamaño de juguete.
- Prohibido: operar con claves privadas ajenas, direcciones, transacciones o fondos reales; analizar direcciones concretas; publicar optimizaciones de ataque para tamaños criptográficos.
- Toda afirmación lleva su clase de evidencia ([METHODOLOGY §2](../methodology/METHODOLOGY.md#2-clasificación-de-la-evidencia)); los resultados pequeños nunca se presentan como ruptura de sistemas reales.

## Justificación
Permite estudiar algoritmos y recursos con rigor sin crear capacidad de daño.

## Consecuencias
Los PRs que crucen estos límites se rechazan. Las notas sobre Bitcoin son documentales y de estimación ([#63](https://github.com/clevervi/Umbral/issues/63)).
