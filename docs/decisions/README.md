# Registros de decisión UMBRAL

Las decisiones arquitectónicas se registran como `UMBRAL-NNNN-titulo-corto.md` (numeración correlativa, nunca reutilizada). Una decisión aceptada no se reescribe: se crea otra que la reemplaza y se actualiza el estado de la anterior.

| ID | Título | Estado |
|---|---|---|
| [UMBRAL-0001](UMBRAL-0001-registro-de-decisiones.md) | Registrar decisiones como UMBRAL-NNNN | Aceptada |
| [UMBRAL-0002](UMBRAL-0002-monolito-modular.md) | Monolito modular con adaptadores | Aceptada |
| [UMBRAL-0003](UMBRAL-0003-toolchain-python.md) | Toolchain: Python, uv, Ruff, Pyright, pytest, Hypothesis | Aceptada (versión de Python fijada en UMBRAL-0010) |
| [UMBRAL-0004](UMBRAL-0004-motores-como-adaptadores-opcionales.md) | Motores como adaptadores y extras opcionales | Aceptada |
| [UMBRAL-0005](UMBRAL-0005-github-actions-y-permisos.md) | GitHub Actions como única infraestructura y modelo de permisos | Aceptada (credenciales enmendadas por UMBRAL-0012) |
| [UMBRAL-0006](UMBRAL-0006-contrato-de-resultados.md) | Contrato de resultados con JSON Schema versionado | Aceptada (resultados de hardware enmendados por UMBRAL-0012) |
| [UMBRAL-0007](UMBRAL-0007-autoevolucion-controlada.md) | Autoevolución controlada mediante PR | Aceptada |
| [UMBRAL-0008](UMBRAL-0008-alcance-cientifico-y-etica.md) | Alcance científico y límites éticos | Aceptada |
| [UMBRAL-0009](UMBRAL-0009-licencia.md) | Licencia Apache-2.0 | Propuesta (requiere confirmación del propietario) |
| [UMBRAL-0010](UMBRAL-0010-version-de-python-y-extras.md) | Versiones de Python soportadas y estrategia de extras | Aceptada |
| [UMBRAL-0011](UMBRAL-0011-ir-de-circuitos.md) | IR de circuitos propia y mínima, con OpenQASM 2/3 para interoperar | Aceptada |
| [UMBRAL-0012](UMBRAL-0012-hardware-fisico-como-objetivo.md) | Hardware cuántico físico como objetivo principal | Aceptada |
| [UMBRAL-0013](UMBRAL-0013-almacenamiento-baselines-e-historial.md) | Almacenamiento de baselines e historial de resultados sin coste | Aceptada |
| [UMBRAL-0014](UMBRAL-0014-espacio-de-busqueda-y-objetivos.md) | Espacio de búsqueda declarativo, allowlist y objetivos con corrección obligatoria | Aceptada |
| [UMBRAL-0015](UMBRAL-0015-optimizacion-bayesiana-tpe-nativa.md) | Optimización bayesiana (TPE) nativa solo con biblioteca estándar | Aceptada |
| [UMBRAL-0016](UMBRAL-0016-biblioteca-pqc.md) | Selección de bibliotecas PQC para ML-DSA (FIPS 204) y SLH-DSA (FIPS 205) | Aceptada |
| [UMBRAL-0017](UMBRAL-0017-cuda-q-en-cpu.md) | No integrar CUDA-Q con el target `qpp-cpu` | Aceptada |

## Plantilla

```markdown
# UMBRAL-NNNN — Título

- Estado: Propuesta | Aceptada | Reemplazada por UMBRAL-XXXX
- Fecha: AAAA-MM-DD
- Issue: #N

## Contexto
## Alternativas consideradas
## Decisión
## Justificación
## Consecuencias
```
