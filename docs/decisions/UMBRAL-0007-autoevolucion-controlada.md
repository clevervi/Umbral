# UMBRAL-0007 — Autoevolución controlada mediante PR

- Estado: Aceptada
- Fecha: 2026-12-10

## Contexto
La autooptimización es central, pero un sistema que modifica su propio código, workflows o permisos sin control es inseguro y no verificable.

## Alternativas consideradas
1. Optimizador con permiso para modificar código arbitrario (o mediante LLM): superficie de ataque y resultados no verificables; además los LLM externos violan "coste cero y sin tokens".
2. Aplicar en caliente las mejores configuraciones sin PR: sin revisión ni trazabilidad.
3. Búsqueda sobre un espacio declarativo allowlisted; propuesta por PR con evidencia; fusión solo humana.

## Decisión
Opción 3. El optimizador:
- solo varía parámetros declarados en el espacio de búsqueda ([#48](https://github.com/clevervi/Umbral/issues/48));
- solo puede escribir en archivos allowlisted de configuración; el workflow aborta si el diff toca otra ruta (incluidos `.github/`, `pyproject.toml`, `uv.lock`, código);
- solo propone candidatos que pasan corrección, regresión (A/B estadístico) y reproducibilidad (≥ 2 runs);
- abre PR con `GITHUB_TOKEN`, sin auto-merge ni auto-aprobación.
No usa modelos de IA externos; los LLM open-weight quedan como investigación futura opcional.

## Justificación
Mantiene la mejora autónoma medible y reversible, con la persona como única autoridad de fusión.

## Consecuencias
Las mejoras posibles se limitan a lo expresable como configuración; ampliar el espacio requiere un PR humano revisado.
