# UMBRAL

Laboratorio público y reproducible para investigar computación cuántica (simulación), criptografía y optimización computacional. Todo se ejecuta en infraestructura pública gratuita (GitHub Actions).

> **Estado: planificación completada; paquete base creado ([#18](https://github.com/clevervi/Umbral/issues/18)).** Aún no hay experimentos ejecutables. El trabajo se sigue en los [Issues](https://github.com/clevervi/Umbral/issues) y los [Milestones](https://github.com/clevervi/Umbral/milestones).

## Qué es y qué no es

| Es | No es |
|---|---|
| Un laboratorio que ejecuta experimentos, compara motores de simulación y mide sus propios límites | Una colección de ejemplos sueltos |
| Un sistema que busca configuraciones mejores y las propone mediante Pull Requests con evidencia | Un sistema que se modifica a sí mismo sin revisión humana |
| Investigación criptográfica con **instancias de juguete y datos sintéticos** | Una herramienta de ataque a claves, monederos o fondos reales |
| Coste cero: runners públicos de GitHub y `GITHUB_TOKEN` | Algo que dependa de GPU de pago, API keys o el ordenador de alguien |

## Principios

1. **Un único repositorio.** Todo (código, docs, benchmarks, decisiones) vive aquí.
2. **Evidencia antes que afirmaciones.** Cada resultado se clasifica como *publicado*, *reproducido*, *simulado*, *estimado* o *hipótesis* ([METHODOLOGY](docs/methodology/METHODOLOGY.md)).
3. **Ejecución remota.** Experimentos y pruebas corren en GitHub Actions; nunca en equipos personales.
4. **Evolución controlada.** El optimizador solo propone cambios en archivos de configuración permitidos y siempre mediante PR; nunca fusiona por sí mismo ([UMBRAL-0007](docs/decisions/UMBRAL-0007-autoevolucion-controlada.md)).

## Documentación (una fuente de verdad por tema)

| Documento | Contenido |
|---|---|
| [ARCHITECTURE](docs/architecture/ARCHITECTURE.md) | Módulos, contratos, flujo de datos, workflows y modelo de permisos |
| [TECHNOLOGY_MATRIX](docs/research/TECHNOLOGY_MATRIX.md) | Comparativa de motores, herramientas e infraestructura, con fuentes |
| [SCIENTIFIC_BACKGROUND](docs/research/SCIENTIFIC_BACKGROUND.md) | Algoritmos, QEC, redes tensoriales, PQC, Bitcoin y estimaciones publicadas |
| [METHODOLOGY](docs/methodology/METHODOLOGY.md) | Protocolo experimental, benchmarks, pruebas y criterios de aceptación |
| [RESEARCH_ROADMAP](docs/roadmap/RESEARCH_ROADMAP.md) | Milestones, grafo de dependencias, riesgos y primera tarea |
| [Registros de decisión UMBRAL](docs/decisions/README.md) | Decisiones arquitectónicas `UMBRAL-NNNN` |
| [CONTRIBUTING](CONTRIBUTING.md) · [SECURITY](SECURITY.md) · [CHANGELOG](CHANGELOG.md) | Colaboración, seguridad y cambios publicados |

## Estado por milestone

| Milestone | Estado |
|---|---|
| [M0 — Investigación y especificación](https://github.com/clevervi/Umbral/milestone/1) | Investigación documental hecha; verificación empírica pendiente |
| [M1 — Gobernanza y estructura](https://github.com/clevervi/Umbral/milestone/2) | Plantillas, políticas, CI y paquete base listos; CI completo pendiente ([#19](https://github.com/clevervi/Umbral/issues/19)) |
| M2–M9 | Planificados, ver [roadmap](docs/roadmap/RESEARCH_ROADMAP.md) |

## Licencia

[Apache-2.0](LICENSE) ([UMBRAL-0009](docs/decisions/UMBRAL-0009-licencia.md)).
