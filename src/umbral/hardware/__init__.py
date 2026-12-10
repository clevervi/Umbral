"""Hardware cuántico físico: proveedores de QPU, ciclo de vida de jobs y evidencia (UMBRAL-0012).

Separado de ``umbral.engines`` a propósito: un QPU remoto no es un motor de simulación y ningún
código de este paquete puede presentar un simulador como hardware. Los contratos viven en
:mod:`umbral.core.hardware`; los SDK de cada proveedor se importan de forma perezosa.
"""
