"""Ejecución aislada del programa Python generado por la fase 6.

El código que se ejecuta lo produce el propio compilador (nunca texto del
usuario): TramaDSL no tiene bucles ni E/S, y las cadenas se emiten como
literales escapados. Aun así se ejecuta con defensa en profundidad:
``__builtins__`` restringido, ``import`` limitado a ``re``, sin acceso a
archivos ni red, y salida capturada con un tope de líneas.
"""
from __future__ import annotations
import time
import traceback
from typing import Any

MAX_LINEAS = 2000

_PERMITIDOS = {
    "str": str, "repr": repr, "int": int, "float": float, "bool": bool, "isinstance": isinstance,
    "len": len, "abs": abs, "round": round, "min": min, "max": max,
    "ValueError": ValueError, "RuntimeError": RuntimeError, "ZeroDivisionError": ZeroDivisionError,
    "TypeError": TypeError, "Exception": Exception,
}


class _LimiteSalida(Exception):
    pass


def ejecutar_python(codigo: str) -> dict[str, Any]:
    salida: list[str] = []

    def imprimir(*valores, sep=" ", end="\n", **_):
        if len(salida) >= MAX_LINEAS:
            raise _LimiteSalida()
        salida.append(sep.join(str(v) for v in valores))

    def importar(nombre, *args, **kwargs):
        if nombre != "re":
            raise ImportError(f"Importación no permitida en el sandbox: {nombre}")
        import re
        return re

    builtins = dict(_PERMITIDOS, print=imprimir, __import__=importar)
    entorno = {"__builtins__": builtins, "__name__": "__main__"}
    inicio = time.perf_counter()
    error = None
    try:
        exec(compile(codigo, "programa_tramalab.py", "exec"), entorno)  # noqa: S102 - código generado por el compilador
    except _LimiteSalida:
        error = f"Salida truncada: se superó el límite de {MAX_LINEAS} líneas."
    except Exception as exc:  # error en tiempo de ejecución del programa compilado
        linea = ""
        for marco in reversed(traceback.extract_tb(exc.__traceback__)):
            if marco.filename == "programa_tramalab.py":
                linea = f" (línea {marco.lineno} del programa generado)"
                break
        error = f"{type(exc).__name__}: {exc}{linea}"
    return {
        "lenguaje": "python",
        "salida": salida,
        "error": error,
        "tiempo_ms": round((time.perf_counter() - inicio) * 1000, 2),
    }
