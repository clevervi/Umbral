"""Aritmética modular y de cuerpos primos para verificar experimentos cuánticos (#38).

Son los oráculos clásicos que comprueban la corrección de la búsqueda de orden de Shor, del
logaritmo discreto sintético y del ECDLP de juguete (#39, #90, #41): cada resultado cuántico se
contrasta con lo que estas funciones calculan de forma exacta.

Python puro y sin dependencias: se prioriza la claridad sobre la velocidad. **No es criptografía
de producción**: no es de tiempo constante, no resiste canales laterales y solo está pensada para
instancias de juguete (UMBRAL-0008).

Las entradas deben ser ``int`` (no ``bool``); cualquier otro tipo lanza ``TypeError``.

Complejidad, con N el módulo, n = log₂ N sus bits y M(n) el coste de multiplicar dos enteros de
n bits:

=============================== ==============================================================
Función                         Coste
=============================== ==============================================================
``egcd``, ``mod_inverse``       O(n) pasos de Euclides, O(n²) operaciones de bit
``mod_pow``                     O(log e) cuadrados y productos: O(log e · M(n))
``factorize``, ``euler_phi``    O(√N) divisiones por tentativa
``multiplicative_order``        factorizar φ(N) en O(√N) y O(Σ eᵢ) llamadas a ``mod_pow``
``is_prime``                    Miller-Rabin determinista, 13 bases: O(13 · n · M(n))
``primitive_root``              factorizar p - 1 y probar candidatos (la menor raíz es pequeña)
``continued_fraction``          O(n) cocientes parciales (Euclides)
``convergents``                 O(k) para k cocientes parciales
``legendre_symbol``             una llamada a ``mod_pow``
``sqrt_mod`` (Tonelli-Shanks)   O(n²) multiplicaciones en el peor caso
=============================== ==============================================================
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Final

__all__ = [
    "MILLER_RABIN_BASES",
    "MILLER_RABIN_LIMIT",
    "FieldElement",
    "PrimeField",
    "continued_fraction",
    "convergent_denominators",
    "convergents",
    "egcd",
    "euler_phi",
    "factorize",
    "is_prime",
    "legendre_symbol",
    "mod_inverse",
    "mod_pow",
    "multiplicative_order",
    "primitive_root",
    "sqrt_mod",
]

MILLER_RABIN_BASES: Final = (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41)
MILLER_RABIN_LIMIT: Final = 3_317_044_064_679_887_385_961_981
"""Menor pseudoprimo fuerte para las 13 primeras bases primas (ψ₁₃). Por debajo de este valor,
Miller-Rabin con :data:`MILLER_RABIN_BASES` es exacto (Sorenson y Webster, «Strong pseudoprimes
to twelve prime bases», Math. Comp. 86 (2017) 985-1003, doi:10.1090/mcom/3134)."""


def _int(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} debe ser int; recibido {type(value).__name__}")
    return value


def _modulus(value: object) -> int:
    modulus = _int("el módulo", value)
    if modulus < 1:
        raise ValueError(f"el módulo debe ser ≥ 1; recibido {modulus}")
    return modulus


# --- Enteros -------------------------------------------------------------------------------


def egcd(a: int, b: int) -> tuple[int, int, int]:
    """Algoritmo de Euclides extendido: ``(g, x, y)`` con ``a·x + b·y = g = mcd(a, b) ≥ 0``."""
    old_r, r = _int("a", a), _int("b", b)
    old_x, x = 1, 0
    old_y, y = 0, 1
    while r:
        q = old_r // r
        old_r, r = r, old_r - q * r
        old_x, x = x, old_x - q * x
        old_y, y = y, old_y - q * y
    if old_r < 0:
        return -old_r, -old_x, -old_y
    return old_r, old_x, old_y


def mod_inverse(a: int, modulus: int) -> int:
    """Inverso de ``a`` módulo ``modulus``, en ``[0, modulus)``.

    Raises:
        ValueError: ``mcd(a, modulus) ≠ 1`` o el módulo es menor que 1.
    """
    m = _modulus(modulus)
    g, x, _ = egcd(_int("a", a) % m, m)
    if g != 1:
        raise ValueError(f"{a} no es invertible módulo {m}: mcd = {g}")
    return x % m


def mod_pow(base: int, exponent: int, modulus: int) -> int:
    """``base^exponent mod modulus`` por cuadrados y productos sucesivos (de derecha a izquierda).

    Es la operación que la búsqueda de orden de Shor implementa como circuito; aquí sirve de
    referencia. Para exponentes negativos, usa :func:`mod_inverse` explícitamente.
    """
    m = _modulus(modulus)
    e = _int("el exponente", exponent)
    if e < 0:
        raise ValueError("el exponente debe ser ≥ 0; para inversos usa mod_inverse")
    result = 1 % m
    b = _int("la base", base) % m
    while e:
        if e & 1:
            result = result * b % m
        b = b * b % m
        e >>= 1
    return result


def factorize(n: int) -> dict[int, int]:
    """Factorización por tentativa: ``{primo: exponente}`` en orden creciente. ``factorize(1)`` es
    ``{}``. Coste O(√n): solo para números de juguete."""
    value = _int("n", n)
    if value < 1:
        raise ValueError(f"factorize necesita n ≥ 1; recibido {value}")
    factors: dict[int, int] = {}
    d = 2
    while d * d <= value:
        while value % d == 0:
            factors[d] = factors.get(d, 0) + 1
            value //= d
        d += 1 if d == 2 else 2
    if value > 1:
        factors[value] = factors.get(value, 0) + 1
    return factors


def euler_phi(n: int) -> int:
    """Función φ de Euler: cuántos enteros de ``[1, n]`` son coprimos con ``n``."""
    phi = 1
    for p, e in factorize(n).items():
        phi *= (p - 1) * p ** (e - 1)
    return phi


def multiplicative_order(a: int, modulus: int) -> int:
    """Menor ``r ≥ 1`` con ``a^r ≡ 1 (mod modulus)``: el período que busca el algoritmo de Shor.

    Parte de φ(modulus) y elimina cada factor primo mientras la potencia siga valiendo 1, así que
    el resultado divide a φ(modulus).

    Raises:
        ValueError: ``mcd(a, modulus) ≠ 1`` (el orden no existe) o el módulo es menor que 1.
    """
    m = _modulus(modulus)
    g, _, _ = egcd(_int("a", a), m)
    if g != 1:
        raise ValueError(f"{a} no tiene orden módulo {m}: mcd = {g}")
    order = euler_phi(m)
    for p, e in factorize(order).items():
        for _ in range(e):
            if mod_pow(a, order // p, m) != 1:
                break
            order //= p
    return order


def is_prime(n: int) -> bool:
    """Primalidad exacta para ``n <`` :data:`MILLER_RABIN_LIMIT` (Miller-Rabin determinista).

    Raises:
        ValueError: ``n ≥`` :data:`MILLER_RABIN_LIMIT`, fuera del rango en que la respuesta está
            demostrada.
    """
    value = _int("n", n)
    if value >= MILLER_RABIN_LIMIT:
        raise ValueError("is_prime solo es exacto por debajo de MILLER_RABIN_LIMIT (≈ 3.3e24)")
    if value < 2:
        return False
    for p in MILLER_RABIN_BASES:
        if value % p == 0:
            return value == p
    d, s = value - 1, 0
    while d % 2 == 0:
        d //= 2
        s += 1
    return all(_strong_probable_prime(value, a, d, s) for a in MILLER_RABIN_BASES)


def _strong_probable_prime(n: int, a: int, d: int, s: int) -> bool:
    x = mod_pow(a, d, n)
    if x in {1, n - 1}:
        return True
    for _ in range(s - 1):
        x = x * x % n
        if x == n - 1:
            return True
    return False


def _require_prime(p: object, *, odd: bool = False) -> int:
    value = _int("p", p)
    if not is_prime(value) or (odd and value == 2):
        kind = "un primo impar" if odd else "primo"
        raise ValueError(f"p debe ser {kind}; recibido {value}")
    return value


def primitive_root(p: int) -> int:
    """Menor generador del grupo multiplicativo de F_p (un elemento de orden p - 1)."""
    prime = _require_prime(p)
    if prime == 2:
        return 1
    order = prime - 1
    factors = tuple(factorize(order))
    g = 2
    while any(mod_pow(g, order // q, prime) == 1 for q in factors):
        g += 1
    return g


# --- Fracciones continuas ------------------------------------------------------------------


def continued_fraction(numerator: int, denominator: int) -> list[int]:
    """Cocientes parciales ``[a₀; a₁, …, a_k]`` del racional ``numerator / denominator``.

    Es el desarrollo finito de Euclides: ``a₀`` puede ser negativo o cero y los demás son ≥ 1.
    """
    num, den = _int("numerator", numerator), _int("denominator", denominator)
    if den == 0:
        raise ZeroDivisionError("denominador nulo")
    if den < 0:
        num, den = -num, -den
    terms: list[int] = []
    while den:
        q = num // den
        terms.append(q)
        num, den = den, num - q * den
    return terms


def convergents(terms: Sequence[int]) -> list[Fraction]:
    """Convergentes ``h_i / k_i`` de una fracción continua: aproximaciones cada vez mejores."""
    for i, term in enumerate(terms):
        _int(f"terms[{i}]", term)
        if i > 0 and term < 1:
            raise ValueError("los cocientes parciales a partir del segundo deben ser ≥ 1")
    result: list[Fraction] = []
    h_prev, h = 0, 1
    k_prev, k = 1, 0
    for term in terms:
        h_prev, h = h, term * h + h_prev
        k_prev, k = k, term * k + k_prev
        result.append(Fraction(h, k))
    return result


def convergent_denominators(numerator: int, denominator: int, bound: int) -> tuple[int, ...]:
    """Denominadores distintos de los convergentes de ``numerator / denominator`` que no superan
    ``bound``, en orden creciente.

    Es el post-procesado clásico de Shor: si se mide ``y`` en un registro de ``t`` qubits,
    los candidatos a período ``r < N`` son ``convergent_denominators(y, 2**t, N - 1)``.
    """
    limit = _int("bound", bound)
    found: list[int] = []
    for fraction in convergents(continued_fraction(numerator, denominator)):
        k = fraction.denominator
        if k > limit:
            break
        if k not in found:
            found.append(k)
    return tuple(found)


# --- Cuerpos primos ------------------------------------------------------------------------


def legendre_symbol(a: int, p: int) -> int:
    """Símbolo de Legendre (a | p) por el criterio de Euler: 0, 1 (residuo) o -1 (no residuo)."""
    return _legendre(_int("a", a), _require_prime(p, odd=True))


def _legendre(a: int, p: int) -> int:
    r = mod_pow(a, (p - 1) // 2, p)
    return -1 if r == p - 1 else r


def sqrt_mod(a: int, p: int) -> int:
    """Menor raíz cuadrada de ``a`` en F_p (Tonelli-Shanks).

    Raises:
        ValueError: ``a`` no es un cuadrado módulo ``p`` o ``p`` no es primo.
    """
    prime = _require_prime(p)
    value = _int("a", a) % prime
    if value == 0 or prime == 2:
        return value
    if _legendre(value, prime) != 1:
        raise ValueError(f"{a} no es un cuadrado módulo {prime}")
    if prime % 4 == 3:
        root = mod_pow(value, (prime + 1) // 4, prime)
    else:
        root = _tonelli_shanks(value, prime)
    return min(root, prime - root)


def _tonelli_shanks(a: int, p: int) -> int:
    q, s = p - 1, 0
    while q % 2 == 0:
        q //= 2
        s += 1
    z = 2
    while _legendre(z, p) != -1:
        z += 1
    m, c, t, root = s, mod_pow(z, q, p), mod_pow(a, q, p), mod_pow(a, (q + 1) // 2, p)
    while t != 1:
        i, t2 = 0, t
        while t2 != 1:
            t2 = t2 * t2 % p
            i += 1
        b = mod_pow(c, 1 << (m - i - 1), p)
        m, c, t, root = i, b * b % p, t * b * b % p, root * b % p
    return root


@dataclass(frozen=True, slots=True)
class PrimeField:
    """Cuerpo finito F_p con p primo. ``PrimeField(7)(10)`` es el elemento 3 de F_7."""

    p: int

    def __post_init__(self) -> None:
        _require_prime(self.p)

    def __call__(self, value: int) -> FieldElement:
        return FieldElement(_int("value", value) % self.p, self)

    @property
    def order(self) -> int:
        """Número de elementos del cuerpo."""
        return self.p

    def elements(self) -> Iterator[FieldElement]:
        """Todos los elementos, de 0 a p - 1."""
        return (FieldElement(v, self) for v in range(self.p))

    def primitive_root(self) -> FieldElement:
        """Menor generador del grupo multiplicativo F_p*."""
        return self(primitive_root(self.p))

    def is_square(self, x: FieldElement | int) -> bool:
        """Si ``x`` tiene raíz cuadrada en F_p (el 0 la tiene)."""
        value = self._value(x)
        return value == 0 or self.p == 2 or _legendre(value, self.p) == 1

    def sqrt(self, x: FieldElement | int) -> FieldElement:
        """Menor raíz cuadrada de ``x``; ``ValueError`` si no existe."""
        return self(sqrt_mod(self._value(x), self.p))

    def _value(self, x: FieldElement | int) -> int:
        if isinstance(x, FieldElement):
            if x.field != self:
                raise ValueError(f"el elemento es de F_{x.field.p}, no de F_{self.p}")
            return x.value
        return _int("x", x) % self.p


@dataclass(frozen=True, slots=True)
class FieldElement:
    """Elemento de F_p. Opera con elementos del mismo cuerpo y con ``int``; mezclar cuerpos
    lanza ``ValueError`` y dividir por cero, ``ZeroDivisionError``."""

    value: int
    field: PrimeField

    def __post_init__(self) -> None:
        if not 0 <= _int("value", self.value) < self.field.p:
            raise ValueError(f"el valor debe estar en [0, {self.field.p}); usa PrimeField(p)(v)")

    def __repr__(self) -> str:
        return f"FieldElement({self.value} mod {self.field.p})"

    def __int__(self) -> int:
        return self.value

    def _other(self, other: object) -> int | None:
        if isinstance(other, FieldElement):
            if other.field != self.field:
                raise ValueError(f"no se pueden mezclar F_{self.field.p} y F_{other.field.p}")
            return other.value
        if isinstance(other, int) and not isinstance(other, bool):
            return other % self.field.p
        return None

    def _make(self, value: int) -> FieldElement:
        return FieldElement(value % self.field.p, self.field)

    def __add__(self, other: FieldElement | int) -> FieldElement:
        value = self._other(other)
        return NotImplemented if value is None else self._make(self.value + value)

    __radd__ = __add__

    def __sub__(self, other: FieldElement | int) -> FieldElement:
        value = self._other(other)
        return NotImplemented if value is None else self._make(self.value - value)

    def __rsub__(self, other: FieldElement | int) -> FieldElement:
        value = self._other(other)
        return NotImplemented if value is None else self._make(value - self.value)

    def __mul__(self, other: FieldElement | int) -> FieldElement:
        value = self._other(other)
        return NotImplemented if value is None else self._make(self.value * value)

    __rmul__ = __mul__

    def __truediv__(self, other: FieldElement | int) -> FieldElement:
        value = self._other(other)
        if value is None:
            return NotImplemented
        return self * self._make(value).inverse()

    def __rtruediv__(self, other: FieldElement | int) -> FieldElement:
        value = self._other(other)
        return NotImplemented if value is None else self._make(value) * self.inverse()

    def __neg__(self) -> FieldElement:
        return self._make(-self.value)

    def __pow__(self, exponent: int) -> FieldElement:
        e = _int("el exponente", exponent)
        base = self.inverse() if e < 0 else self
        return self._make(mod_pow(base.value, abs(e), self.field.p))

    def inverse(self) -> FieldElement:
        """Inverso multiplicativo."""
        if self.value == 0:
            raise ZeroDivisionError("el 0 no tiene inverso en un cuerpo")
        return self._make(mod_inverse(self.value, self.field.p))
