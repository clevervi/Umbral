# secp256k1: parámetros, validación y oráculo clásico

Issue: [#228](https://github.com/clevervi/Umbral/issues/228) (Fase 2 / auditoría A1). Estado: **constantes públicas y ley de grupo clásica implementadas y comprobadas**; sin claves reales, sin aritmética reversible especializada todavía y sin estimación física nueva.

El módulo [`umbral.research.secp256k1`](../../src/umbral/research/secp256k1.py) es el oráculo clásico de la curva de Bitcoin para la investigación cuántica. **No es criptografía de producción**: Python puro, sin tiempo constante, sin protección de canal lateral y sin uso con claves, wallets, direcciones o fondos reales (UMBRAL-0008).

## Parámetros públicos

Curva corta de Weierstrass \(y^2 = x^3 + a x + b\) sobre \(\mathbb F_p\):

| Parámetro | Valor | Origen |
|---|---|---|
| `p` | `0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F` = \(2^{256} - 2^{32} - 977\) | SEC 2 v2.0 |
| `a` | `0` | SEC 2 v2.0 |
| `b` | `7` | SEC 2 v2.0 |
| `G = (GX, GY)` | `GX = 0x79BE667E...F81798`, `GY = 0x483ADA77...10D4B8` (valores completos en el módulo) | SEC 2 v2.0 |
| `n` | `0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141` | SEC 2 v2.0 |
| Cofactor | `1` | SEC 2 v2.0; contrastado con el intervalo de Hasse |

## Qué se valida de forma independiente

- **Pertenencia a la curva:** \(y^2 \equiv x^3 + 7 \pmod p\); se rechazan coordenadas fuera de \([0, p)\) y puntos fuera de la curva; el infinito se representa con `None`.
- **Generador:** `G` está en la curva, `G ≠ O`, y los múltiplos públicos conocidos `2G` y `3G` coinciden bit a bit con los valores publicados de forma independiente (`KNOWN_2G`, `KNOWN_3G` en `tests/unit/test_secp256k1.py`).
- **Orden:** `n` está en el intervalo de Hasse de `#E(F_p)`; `n·G = O`, `(n-1)·G = -G` y `(n+1)·G = G`. Con `n` primo y `G ≠ O`, el orden de `G` es `n`. El cofactor `1` es el valor publicado y consistente con Hasse, pero **no se ha contado** `#E(F_p)` completo aquí (requeriría Schoof u otro algoritmo; queda declarado).
- **Primalidad:** `is_probable_prime` usa Miller-Rabin fuerte con 25 bases fijas. Es una prueba **probable**, no una demostración determinista a 256 bits; se rechazan compuestos pequeños, `561`, `p·3` y `n·3`.
- **Ley de grupo:** `negate`, `add`, `double`, `multiply` con `a = 0`, infinito y escalares positivos, cero y negativos; conmutatividad, asociatividad, inversos, `P + (-P) = O`, distributividad de escalares y múltiplos conocidos. La validación es **muestreada** con escalares fijos y no agota los \(p^2\) puntos.

## Clase de evidencia

- **`published`:** constantes `p, a, b, G, n` y cofactor `1` (SEC 2 v2.0 / Bitcoin Core).
- **`exhaustive` (en los valores fijos):** pertenencia de `G`, `2G`, `3G`; igualdad con los múltiplos públicos; `n·G = O`; comprobaciones de primalidad probable.
- **`sampled`:** propiedades de grupo con escalares sintéticos fijos.
- **No demostrado:** primalidad determinista de `p` y `n` a 256 bits; recuento completo de puntos/cofactor; corrección de la ley de grupo para todo par de puntos sin enumerar; seguridad de producción o tiempo constante.

## Reproducción

```text
uv run pytest tests/unit/test_secp256k1.py -q
```

Los tests están en [`tests/unit/test_secp256k1.py`](../../tests/unit/test_secp256k1.py). No se usa QPU, cuota ni ninguna clave privada real.

## Suma reversible exacta sobre secp256k1 (#231)

[`umbral.research.secp256k1_reversible`](../../src/umbral/research/secp256k1_reversible.py) envuelve `point_add_complete` con `p` y `a = 0` de secp256k1 y valida el punto clásico contra este oráculo:

- `point_add_secp256k1` (el infinito es la identidad y no emite puertas);
- `build_point_addition_secp256k1`, `count_point_addition_secp256k1`;
- `evaluate_point_addition_secp256k1(_batch)`, `point_addition_secp256k1_depth`.

**Validación a 256 bits reales:** con el `BatchSimulator` de bits se simula la suma completa sobre secp256k1 para `P = G`, con `R ∈ {O, G, -G, 2G, -2G, 3G, 7G}`, `c ∈ {0, 1}` (14 estados a la vez), comparando con `umbral.research.secp256k1.add`, y después la inversa; todas las salidas coinciden, las ancillas quedan limpias y la composición vuelve al estado inicial. Los puntos son múltiplos públicos sintéticos: no son claves privadas ni fondos reales.

**Recursos exactos** (`count_point_addition_secp256k1(G, division="fused")`):

| Variante | Qubits | Toffoli | CX | X |
|---|---:|---:|---:|---:|
| División fusionada | 3342 | 23 135 000 | 44 080 945 | 180 724 |
| Bennett (sobrecoste lineal; contado en el generador) | 3599 | 40 463 128 | — | — |

El sobrecoste de la corrección exacta es el de la suma genérica más `k = 4` banderas: `+5` qubits y `+8208` Toffoli. Es un recuento **`simulated`** del circuito; no es simulación de QFT, no es Shor-256 y no incluye QEC ni fábricas.

Tests: [`tests/unit/test_secp256k1_reversible.py`](../../tests/unit/test_secp256k1_reversible.py) (`uv run pytest tests/unit/test_secp256k1_reversible.py -q`).

## Límites y siguiente paso

Este módulo valida la curva real y la suma exacta de un punto sobre ella, pero **no** implementa todavía:

- aritmética reversible especializada para `a = 0` y para el primo de secp256k1 (reducción modular/sumadores dedicados);
- el circuito Shor-256 ni su estimación física derivada de una construcción ejecutada;
- protección de secretos ni uso de producción.

El siguiente paso es especializar las operaciones reversibles de `reversible_arithmetic`/`reversible_ecc` para `a = 0` y las propiedades de `p`, validar que coinciden con este oráculo y conectar esa construcción con el circuito Shor de `ecdlp_reversible`.
