"""Credenciales de IBM Quantum desde el entorno, sin exponerlas nunca (UMBRAL-0012).

La clave y el CRN de la instancia solo se leen de variables de entorno (en GitHub, secretos de
un Environment protegido). Nunca se escriben en código, configuración, registros, artefactos ni
mensajes: ``repr`` las oculta, el CRN se publica solo como huella SHA-256 recortada y
:func:`redact` limpia cualquier texto que vaya a mostrarse.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

__all__ = [
    "ENV_API_KEY",
    "ENV_INSTANCE",
    "CrnInfo",
    "IBMCredentials",
    "fingerprint",
    "parse_crn",
    "redact",
]

ENV_API_KEY = "IBM_QUANTUM_API_KEY"
ENV_INSTANCE = "IBM_QUANTUM_INSTANCE"
REDACTED = "***"


def fingerprint(value: str) -> str:
    """Huella pública de un identificador: 16 hex de SHA-256. No permite recuperarlo."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def redact(text: str, secrets: Iterable[str]) -> str:
    """Sustituye cada secreto no vacío de ``secrets`` por ``***``."""
    for secret in sorted({s for s in secrets if s}, key=len, reverse=True):
        text = text.replace(secret, REDACTED)
    return text


@dataclass(frozen=True, slots=True)
class CrnInfo:
    """Partes de un CRN de IBM Cloud que importan a la barrera económica."""

    service: str
    region: str


def parse_crn(crn: str) -> CrnInfo:
    """Lee servicio y región de ``crn:v1:<nube>:<tipo>:<servicio>:<región>:<cuenta>:<id>::``.

    Raises:
        ValueError: no tiene forma de CRN (el mensaje no incluye el valor).
    """
    parts = crn.split(":")
    if len(parts) < 8 or parts[0] != "crn" or parts[1] != "v1" or not parts[4] or not parts[5]:
        raise ValueError("IBM_QUANTUM_INSTANCE no tiene forma de CRN (crn:v1:…)")
    return CrnInfo(service=parts[4], region=parts[5])


@dataclass(frozen=True, slots=True)
class IBMCredentials:
    """Clave de API e instancia (CRN). ``repr`` y ``str`` no muestran ninguna de las dos."""

    api_key: str = field(repr=False)
    instance_crn: str = field(repr=False)

    def __repr__(self) -> str:
        return f"IBMCredentials(api_key={REDACTED}, instance={self.instance_fingerprint})"

    __str__ = __repr__

    @property
    def instance_fingerprint(self) -> str:
        return fingerprint(self.instance_crn)

    @property
    def secrets(self) -> tuple[str, str]:
        """Valores que :func:`redact` debe ocultar."""
        return (self.api_key, self.instance_crn)

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> IBMCredentials | None:
        """Credenciales de ``IBM_QUANTUM_API_KEY`` e ``IBM_QUANTUM_INSTANCE``, o ``None`` si
        falta alguna (estado ``not_configured``)."""
        api_key = environ.get(ENV_API_KEY, "").strip()
        instance = environ.get(ENV_INSTANCE, "").strip()
        if not api_key or not instance:
            return None
        return cls(api_key=api_key, instance_crn=instance)
