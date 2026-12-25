# Techo de qubits por método y motor

Run `51825216979`, commit `5eaacd13f51442cd10220323dd62cb50bb37cf83`.

## Límites

Cada umbral es el mayor número de qubits con 3 de 3 ejecuciones correctas en el mismo job. Entre paréntesis, la causa del primer fallo.

«Tope de UMBRAL» y «estimación de UMBRAL» son límites de UMBRAL, no del método. Tampoco lo son los fallos «al construir» o «al traducir» el circuito: ahí el tiempo o la memoria los gasta el código Python que lo prepara.

| Motor y método | Circuito | Uso actual, exacto | Uso actual, muestreado | Límite del método |
|---|---|---|---|---|
| aer · statevector · complex64 | GHZ | 28 (estimación de UMBRAL) | 28 (estimación de UMBRAL) | 29 (tiempo) |
| aer · statevector · complex64 | QFT | 25 (tiempo) | 28 (estimación de UMBRAL) | 28 (tiempo) |
| aer · statevector · complex64 | Capas, profundidad 8 | 25 (tiempo) | 28 (estimación de UMBRAL) | 27 (tiempo) |
| aer · statevector · complex64 | Capas, profundidad n | 25 (tiempo) | 26 (tiempo) | 26 (tiempo) |
| aer · statevector · complex128 | GHZ | 28 (estimación de UMBRAL) | 28 (estimación de UMBRAL) | 29 (memoria) |
| aer · statevector · complex128 | QFT | 25 (tiempo) | 28 (estimación de UMBRAL) | 27 (tiempo) |
| aer · statevector · complex128 | Capas, profundidad 8 | 25 (tiempo) | 28 (estimación de UMBRAL) | 28 (tiempo) |
| aer · statevector · complex128 | Capas, profundidad n | 25 (tiempo) | 26 (tiempo) | 26 (tiempo) |
| qsim · statevector · complex64 | GHZ | 28 (estimación de UMBRAL) | 28 (estimación de UMBRAL) | 30 (memoria) |
| qsim · statevector · complex64 | QFT | 25 (tiempo) | 28 (estimación de UMBRAL) | 29 (tiempo) |
| qsim · statevector · complex64 | Capas, profundidad 8 | 25 (tiempo) | 28 (estimación de UMBRAL) | 30 (memoria) |
| qsim · statevector · complex64 | Capas, profundidad n | 25 (tiempo) | 28 (estimación de UMBRAL) | 29 (tiempo) |
| aer · mps · complex128 | GHZ | 26 (memoria) | 26 (memoria) | sin límite hasta 4096 |
| aer · mps · complex128 | QFT | 25 (tiempo) | 26 (memoria) | 1920 (tiempo) |
| aer · mps · complex128 | Capas, profundidad 8 | 25 (tiempo) | 26 (memoria) | sin límite hasta 4096 |
| aer · mps · complex128 | Capas, profundidad n | 23 (tiempo) | 23 (tiempo) | 22 (tiempo) |
| tn · mps · complex128 | GHZ | 24 (tope de UMBRAL) | 24 (tope de UMBRAL) | sin límite hasta 4096 |
| tn · mps · complex128 | QFT | 24 (tope de UMBRAL) | 24 (tope de UMBRAL) | 136 (tiempo) |
| tn · mps · complex128 | Capas, profundidad 8 | 24 (tope de UMBRAL) | 24 (tope de UMBRAL) | sin límite hasta 4096 |
| tn · mps · complex128 | Capas, profundidad n | 24 (tope de UMBRAL) | 24 (tope de UMBRAL) | 26 (tiempo) |
| tn · tn-contract · complex128 | GHZ | 24 (tope de UMBRAL) | 24 (tope de UMBRAL) | sin límite hasta 4096 |
| tn · tn-contract · complex128 | QFT | 24 (tope de UMBRAL) | 24 (tope de UMBRAL) | 272 (tiempo) |
| tn · tn-contract · complex128 | Capas, profundidad 8 | 24 (tope de UMBRAL) | 24 (tope de UMBRAL) | 1536 (tiempo) |
| tn · tn-contract · complex128 | Capas, profundidad n | 24 (tope de UMBRAL) | 24 (tope de UMBRAL) | 40 (memoria) |
| aer · stabilizer · complex128 | GHZ | 29 (estimación de UMBRAL) | 28 (memoria) | 2304 (tiempo) |
| aer · stabilizer · complex128 | QFT | no aplica | no aplica | no aplica |
| aer · stabilizer · complex128 | Capas, profundidad 8 | 26 (tiempo) | 26 (tiempo) | 3840 (tiempo) |
| aer · stabilizer · complex128 | Capas, profundidad n | 24 (tiempo) | 25 (tiempo) | 1408 (tiempo) |
| stim · stabilizer · complex128 | GHZ | 20 (tope de UMBRAL) | sin límite hasta 4096 | sin límite hasta 4096 |
| stim · stabilizer · complex128 | QFT | no aplica | no aplica | no aplica |
| stim · stabilizer · complex128 | Capas, profundidad 8 | 20 (tope de UMBRAL) | sin límite hasta 4096 | sin límite hasta 4096 |
| stim · stabilizer · complex128 | Capas, profundidad n | 20 (tope de UMBRAL) | 1216 (tiempo) | 1280 (tiempo, al traducir el circuito) |
| reference · statevector · complex128 | GHZ | 24 (tope de UMBRAL) | 24 (tope de UMBRAL) | no aplica |
| reference · statevector · complex128 | QFT | 24 (tope de UMBRAL) | 24 (tope de UMBRAL) | no aplica |
| reference · statevector · complex128 | Capas, profundidad 8 | 23 (tiempo) | 24 (tope de UMBRAL) | no aplica |
| reference · statevector · complex128 | Capas, profundidad n | 23 (tiempo) | 23 (tiempo) | no aplica |

## Umbrales propuestos

Menor umbral entre los circuitos medidos. Son una propuesta para `selection_rules.toml`: no se aplican automáticamente.

| Combinación | `max_qubits` | Circuito que lo fija | Causa |
|---|---:|---|---|
| `aer-statevector-complex64-exact` | 25 | QFT | tiempo |
| `aer-statevector-complex64-shots` | 26 | Capas, profundidad n | tiempo |
| `aer-statevector-complex128-exact` | 25 | QFT | tiempo |
| `aer-statevector-complex128-shots` | 26 | Capas, profundidad n | tiempo |
| `qsim-statevector-complex64-exact` | 25 | QFT | tiempo |
| `qsim-statevector-complex64-shots` | 28 | GHZ | estimación de UMBRAL |
| `aer-mps-complex128-exact` | 23 | Capas, profundidad n | tiempo |
| `aer-mps-complex128-shots` | 23 | Capas, profundidad n | tiempo |
| `tn-mps-complex128-exact` | 24 | GHZ | tope de UMBRAL |
| `tn-mps-complex128-shots` | 24 | GHZ | tope de UMBRAL |
| `tn-tn-contract-complex128-exact` | 24 | GHZ | tope de UMBRAL |
| `tn-tn-contract-complex128-shots` | 24 | GHZ | tope de UMBRAL |
| `aer-stabilizer-complex128-exact` | 24 | Capas, profundidad n | tiempo |
| `aer-stabilizer-complex128-shots` | 25 | Capas, profundidad n | tiempo |
| `stim-stabilizer-complex128-exact` | 20 | GHZ | tope de UMBRAL |
| `stim-stabilizer-complex128-shots` | 1216 | Capas, profundidad n | tiempo |
| `reference-statevector-complex128-exact` | 23 | Capas, profundidad 8 | tiempo |
| `reference-statevector-complex128-shots` | 23 | Capas, profundidad n | tiempo |

## Máquinas

| Job | CPU | Memoria total |
|---|---|---:|
| `aer-statevector-complex64-exact` | INTEL(R) XEON(R) PLATINUM 8573C | 15.61 GiB |
| `aer-statevector-complex64-shots` | AMD EPYC 9V45 96-Core Processor | 15.61 GiB |
| `aer-statevector-complex64-native` | AMD EPYC 9V74 80-Core Processor | 15.61 GiB |
| `aer-statevector-complex128-exact` | Intel(R) Xeon(R) 6973P-C | 15.61 GiB |
| `aer-statevector-complex128-shots` | AMD EPYC 9V45 96-Core Processor | 15.61 GiB |
| `aer-statevector-complex128-native` | INTEL(R) XEON(R) PLATINUM 8573C | 15.61 GiB |
| `qsim-statevector-complex64-exact` | INTEL(R) XEON(R) PLATINUM 8573C | 15.61 GiB |
| `qsim-statevector-complex64-shots` | AMD EPYC 7763 64-Core Processor | 15.61 GiB |
| `qsim-statevector-complex64-native` | AMD EPYC 9V74 80-Core Processor | 15.61 GiB |
| `aer-mps-complex128-exact` | AMD EPYC 9V74 80-Core Processor | 15.61 GiB |
| `aer-mps-complex128-shots` | Intel(R) Xeon(R) 6973P-C | 15.61 GiB |
| `aer-mps-complex128-native` | Intel(R) Xeon(R) 6973P-C | 15.61 GiB |
| `tn-mps-complex128-exact` | AMD EPYC 7763 64-Core Processor | 15.61 GiB |
| `tn-mps-complex128-shots` | AMD EPYC 7763 64-Core Processor | 15.61 GiB |
| `tn-mps-complex128-native` | Intel(R) Xeon(R) 6975P-C | 15.33 GiB |
| `tn-tn-contract-complex128-exact` | AMD EPYC 9V45 96-Core Processor | 15.61 GiB |
| `tn-tn-contract-complex128-shots` | AMD EPYC 9V45 96-Core Processor | 15.61 GiB |
| `tn-tn-contract-complex128-native` | Intel(R) Xeon(R) 6975P-C | 15.33 GiB |
| `aer-stabilizer-complex128-exact` | INTEL(R) XEON(R) PLATINUM 8573C | 15.61 GiB |
| `aer-stabilizer-complex128-shots` | AMD EPYC 9V45 96-Core Processor | 15.61 GiB |
| `aer-stabilizer-complex128-native` | AMD EPYC 9V45 96-Core Processor | 15.61 GiB |
| `stim-stabilizer-complex128-exact` | AMD EPYC 9V74 80-Core Processor | 15.61 GiB |
| `stim-stabilizer-complex128-shots` | Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz | 15.61 GiB |
| `stim-stabilizer-complex128-native` | AMD EPYC 9V74 80-Core Processor | 15.61 GiB |
| `reference-statevector-complex128-exact` | Intel(R) Xeon(R) 6975P-C | 15.33 GiB |
| `reference-statevector-complex128-shots` | AMD EPYC 9V74 80-Core Processor | 15.61 GiB |

## Límites conocidos

- Una sola ventana temporal, y cada job puede recibir una CPU distinta: los umbrales por tiempo dependen de la CPU; los de memoria, mucho menos.
- Cada ejecución tiene 90 segundos, incluida la construcción del circuito. Con más tiempo, algunos umbrales subirían.
- Los umbrales de cientos o miles de qubits tienen un margen del 10 %.
- El motor de referencia se valida contra su propio cálculo del vector de estado.
