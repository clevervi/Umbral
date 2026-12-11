# UMBRAL-0011 — IR de circuitos propia y mínima, con OpenQASM 2/3 para interoperar

- Estado: Aceptada
- Fecha: 2026-12-10
- Issue: [#29](https://github.com/clevervi/Umbral/issues/29)

## Contexto
Cada motor (Cirq/qsim, Qiskit Aer, Stim, quimb, CUDA-Q) tiene su propio modelo de circuito. Los experimentos de M4 no deben depender de ninguno ([UMBRAL-0004](UMBRAL-0004-motores-como-adaptadores-opcionales.md)), y el Core fija salidas big-endian ([`contracts.py`](../../src/umbral/core/contracts.py)).

## Alternativas consideradas
1. **Cirq (o Qiskit) como IR:** convierte un motor opcional en obligatorio, arrastra su API y sus cambios de versión, y su orden de bits (Qiskit es little-endian) a todo el proyecto.
2. **OpenQASM 3 como IR:** estándar y legible, pero exige un parser completo (tipos, control clásico, subrutinas) para un uso que solo necesita puertas, medida y reset; la dependencia oficial de lectura (`openqasm3`) es ajena al Core.
3. **IR propia mínima:** dataclasses inmutables con un conjunto de puertas cerrado, más exportación e importación OpenQASM 2/3 del subconjunto para interoperar.

## Decisión
Opción 3, en [`umbral.engines.ir`](../../src/umbral/engines/ir.py):

- `Circuit` (inmutable, satisface el Protocol `Circuit` del Core) con instrucciones `Operation`, `Measure` y `Reset`; `CircuitBuilder` para construirlos.
- Conjunto de puertas: `id x y z h s sdg sx t tdg rx ry rz p u` (1 qubit), `cx cy cz swap cp rzz` (2), `ccx cswap` (3) y `mcx mcz` (n). Cubre GHZ, QFT/QPE, Shor pequeño, Grover, aritmética reversible y códigos de repetición/superficie. Cada puerta indica si es de Clifford.
- Convenciones: controles primero y objetivo al final; matrices big-endian (qubit 0 = bit más significativo); `U(θ, φ, λ)` y `P(λ)` como en OpenQASM 3.
- [`umbral.engines.qasm`](../../src/umbral/engines/qasm.py): `to_qasm2` (qelib1: `p→u1`, `cp→cu1`, `u→u3`; `mcx` hasta 4 controles, con `c3x` y `c4x` del qelib1.inc de Qiskit desde [#91](https://github.com/clevervi/Umbral/issues/91), y `mcz` solo como `cz`), `to_qasm3` (stdgates, `ctrl(k) @ x|z`, `rzz` definido en el propio programa) y `from_qasm` para el mismo subconjunto. Ángulos con `repr` de float: la ida y vuelta es exacta.
- [`umbral.engines.unitary`](../../src/umbral/engines/unitary.py): matrices de puertas y unitario de referencia con NumPy (hasta 12 qubits), oráculo para tests y base del motor de referencia ([#30](https://github.com/clevervi/Umbral/issues/30)). NumPy pasa a ser dependencia del paquete, nunca de `umbral.core`.

## Justificación
La IR es pequeña, tipada (Pyright strict), sin dependencias y fácil de traducir a cada motor; OpenQASM queda como formato de intercambio, no como modelo interno. La corrección se verifica de dos formas: un property test (circuitos aleatorios de hasta 6 qubits) comprueba que IR → OpenQASM 2/3 → IR conserva el unitario con tolerancia 1e-10, y un test opcional compara nuestros unitarios con los que Qiskit obtiene al leer nuestro OpenQASM (300 circuitos aleatorios coincidieron, fase global incluida).

## Consecuencias
- Cada adaptador traduce desde esta IR y convierte el orden de bits de su motor.
- Añadir una puerta exige su `GateSpec`, su matriz y su traducción OpenQASM; un test recorre `GATES` y falla si falta la matriz.
- No hay transpilador general ni control clásico; si M4 los necesita, se amplía la IR con un nuevo registro.
