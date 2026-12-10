# UMBRAL-0003 — Toolchain: Python, uv, Ruff, Pyright, pytest, Hypothesis

- Estado: Aceptada (versión de Python fijada en [UMBRAL-0010](UMBRAL-0010-version-de-python-y-extras.md))
- Fecha: 2026-12-10

## Contexto
Todos los motores evaluados ofrecen API Python. CI debe ser rápida y reproducible en runners efímeros.

## Alternativas consideradas
- Gestor: pip + pip-tools, Poetry, PDM, **uv**.
- Tipos: mypy, **Pyright**.
- Lint/formato: Black + Flake8 + isort, **Ruff**.
- Tests: unittest, **pytest + Hypothesis**.
- Lenguaje de rendimiento: C++ propio frente a confiar en motores nativos.

## Decisión
Python como orquestación; uv (lockfile `uv.lock`, extras, caché); Ruff; Pyright (strict en `src/`); pytest + Hypothesis; jsonschema; psutil. C++ propio solo con evidencia de cuello de botella en código de UMBRAL.

## Justificación
uv da instalaciones bloqueadas y rápidas en CI y gestiona extras opcionales; Ruff sustituye a varias herramientas; Pyright detecta más errores sin plugins. Usar dos verificadores de tipos duplicaría configuración sin beneficio claro. Licencias permisivas (MIT/Apache/BSD/MPL-2.0).

## Consecuencias
Las versiones exactas viven en `uv.lock` (no en docs). La matriz de Python de CI la fija [UMBRAL-0010](UMBRAL-0010-version-de-python-y-extras.md) con datos de [#12](https://github.com/clevervi/Umbral/issues/12).
