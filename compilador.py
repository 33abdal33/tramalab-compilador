"""Pipeline del compilador TramaDSL 2.0 → Python / JavaScript.

    Front-end:  1 léxico → 2 sintáctico → 3 semántico
    Back-end:   4 código intermedio (TAC) → 5 optimización → 6 código destino

Cada fase recibe la salida de la anterior. Si el front-end encuentra errores,
las fases de síntesis no se ejecutan (se marcan como «omitida»).
"""
from __future__ import annotations
import gc
import sys
import time
from contextlib import contextmanager
from typing import Any

from .lenguaje import LENGUAJE, Lenguaje
from .lexer import analizar_lexico
from .parser import analizar_sintaxis
from .semantic import analizar_semantica
from .ir_generator import generar_tac, serializar, listado
from .optimizer import optimizar_tac
from .codegen import generar_codigo

sys.setrecursionlimit(max(sys.getrecursionlimit(), 6000))

FASES = [
    (1, "Análisis léxico", "lexer", "Tokens"),
    (2, "Análisis sintáctico", "parser", "AST"),
    (3, "Análisis semántico", "semantic", "Tabla de símbolos"),
    (4, "Código intermedio", "ir_generator", "TAC"),
    (5, "Optimización", "optimizer", "TAC optimizado"),
    (6, "Código destino", "codegen", "Python · JavaScript"),
]


@contextmanager
def _sin_recoleccion_ciclica():
    """El análisis crea muchos objetos pequeños sin ciclos; el GC cíclico solo lo frena."""
    estaba = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if estaba:
            gc.enable()


def compilar(codigo: str, lenguaje: Lenguaje | None = None) -> dict[str, Any]:
    with _sin_recoleccion_ciclica():
        return _compilar(codigo, lenguaje or LENGUAJE)


def _compilar(codigo: str, lang: Lenguaje) -> dict[str, Any]:
    fases: list[dict[str, Any]] = []
    t_total = time.perf_counter()

    def registrar(numero: int, estado: str, inicio: float | None, resumen: str) -> None:
        _, nombre, modulo, producto = FASES[numero - 1]
        fases.append({
            "numero": numero, "nombre": nombre, "modulo": modulo, "producto": producto,
            "estado": estado, "resumen": resumen,
            "tiempo_ms": round((time.perf_counter() - inicio) * 1000, 2) if inicio else 0.0,
        })

    # 1 · Léxico
    t = time.perf_counter()
    lexico = analizar_lexico(codigo, lang)
    registrar(1, "error" if lexico["errores"] else "ok", t,
              f"{len(lexico['tokens'])} tokens · {len(lexico['errores'])} errores")

    # 2 · Sintáctico (se ejecuta aunque haya errores léxicos para informar más diagnósticos)
    t = time.perf_counter()
    sintaxis = analizar_sintaxis(lexico["tokens"], lang)
    registrar(2, "error" if sintaxis["errores"] else "ok", t,
              f"{sintaxis['cantidad_sentencias']} sentencias · {len(sintaxis['errores'])} errores")

    # 3 · Semántico (requiere un AST completo)
    semantica = {"simbolos": [], "errores": [], "advertencias": []}
    if lexico["errores"] or sintaxis["errores"]:
        registrar(3, "omitida", None, "Requiere un AST sin errores léxicos ni sintácticos")
    else:
        t = time.perf_counter()
        semantica = analizar_semantica(sintaxis["ast"], lang)
        registrar(3, "error" if semantica["errores"] else "ok", t,
                  f"{len(semantica['simbolos'])} símbolos · {len(semantica['errores'])} errores · "
                  f"{len(semantica['advertencias'])} advertencias")

    front_end_ok = not (lexico["errores"] or sintaxis["errores"] or semantica["errores"])
    intermedio = {"tac": [], "listado": "", "temporales": 0, "etiquetas": 0}
    optimizacion: dict[str, Any] = {"tac": [], "listado": "", "cambios": [], "cambios_por_pasada": {},
                                    "total_cambios": 0, "estadisticas": None}
    destino = {"python": "", "javascript": "", "lineas_python": 0, "lineas_javascript": 0}

    if not front_end_ok:
        for numero in (4, 5, 6):
            registrar(numero, "omitida", None, "Corrige los errores del front-end para continuar")
    else:
        # 4 · Código intermedio
        t = time.perf_counter()
        tac = generar_tac(sintaxis["ast"])
        intermedio = {
            "tac": serializar(tac["instrucciones"]),
            "listado": listado(tac["instrucciones"]),
            "temporales": tac["temporales"],
            "etiquetas": tac["etiquetas"],
        }
        registrar(4, "ok", t, f"{len(tac['instrucciones'])} instrucciones · {tac['temporales']} temporales · "
                              f"{tac['etiquetas']} etiquetas")

        # 5 · Optimización
        t = time.perf_counter()
        opt = optimizar_tac(tac["instrucciones"])
        optimizacion = {k: v for k, v in opt.items() if k != "instrucciones"}
        optimizacion["listado"] = listado(opt["instrucciones"])
        est = opt["estadisticas"]
        registrar(5, "ok", t, f"{est['antes']['instrucciones']} → {est['despues']['instrucciones']} instrucciones "
                              f"(−{est['reduccion_porcentaje']} %) · {opt['total_cambios']} transformaciones")

        # 6 · Código destino
        t = time.perf_counter()
        destino = generar_codigo(opt["instrucciones"], lang)
        # También desde el TAC sin optimizar, para comparar la traducción literal del programa.
        destino["sin_optimizar"] = generar_codigo(tac["instrucciones"], lang)
        registrar(6, "ok", t, f"Python: {destino['lineas_python']} líneas · "
                              f"JavaScript: {destino['lineas_javascript']} líneas")

    errores = lexico["errores"] + sintaxis["errores"] + semantica["errores"]
    errores.sort(key=lambda e: (e["linea"], e["columna"]))
    return {
        "codigo": codigo,
        "lenguaje": f"{lang.nombre} {lang.version}",
        "valido": front_end_ok,
        "fases": fases,
        "lexico": lexico,
        "sintactico": sintaxis,
        "semantico": semantica,
        "intermedio": intermedio,
        "optimizacion": optimizacion,
        "destino": destino,
        "errores": errores,
        "advertencias": semantica["advertencias"],
        "resumen": {
            "cantidad_tokens": len(lexico["tokens"]),
            "cantidad_sentencias": sintaxis["cantidad_sentencias"],
            "cantidad_simbolos": len(semantica["simbolos"]),
            "cantidad_errores": len(errores),
            "cantidad_advertencias": len(semantica["advertencias"]),
            "errores_lexicos": len(lexico["errores"]),
            "errores_sintacticos": len(sintaxis["errores"]),
            "errores_semanticos": len(semantica["errores"]),
            "tac_antes": len(intermedio["tac"]),
            "tac_despues": len(optimizacion["tac"]),
            "tiempo_ms": round((time.perf_counter() - t_total) * 1000, 2),
        },
    }


# Compatibilidad con el nombre usado por la versión anterior.
analizar_fuente = compilar
