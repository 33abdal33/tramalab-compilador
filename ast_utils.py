"""Utilidades compartidas sobre el AST: impresión de expresiones y evaluación constante."""
from __future__ import annotations
from typing import Any

PRECEDENCIA = {"==": 1, "!=": 1, "<": 1, ">": 1, "<=": 1, ">=": 1, "+": 2, "-": 2, "*": 3, "/": 3}


def normalizar_numero(valor):
    """Convierte 300.0 en 300 para que el resultado sea igual en Python y JS."""
    if isinstance(valor, float) and valor.is_integer() and abs(valor) < 1e15:
        return int(valor)
    return valor


def expresion_a_texto(nodo: dict[str, Any] | None) -> str:
    """Reconstruye el texto fuente de una expresión con los paréntesis mínimos."""
    texto, _ = _texto(nodo)
    return texto


def _texto(nodo):
    if nodo is None:
        return "?", 9
    tipo = nodo["type"]
    if tipo == "Literal":
        return nodo.get("raw", str(nodo["value"])), 9
    if tipo == "Identifier":
        return nodo["name"], 9
    if tipo == "UnaryExpr":
        interior, prec = _texto(nodo["argument"])
        return f"-{interior if prec >= 4 else '(' + interior + ')'}", 4
    if tipo == "BinaryExpr":
        op = nodo["operator"]
        p = PRECEDENCIA[op]
        izq, pi = _texto(nodo["left"])
        der, pd = _texto(nodo["right"])
        if pi < p:
            izq = f"({izq})"
        if pd <= p:
            der = f"({der})"
        return f"{izq} {op} {der}", p
    return "⟨error⟩", 9


def evaluar_constante(nodo: dict[str, Any] | None):
    """Devuelve el valor si la expresión solo contiene literales; si no, ``None``.

    Las divisiones entre cero y las mezclas de tipos devuelven ``None`` (las
    reporta el análisis semántico).
    """
    if nodo is None:
        return None
    tipo = nodo["type"]
    if tipo == "Literal":
        return nodo["value"]
    if tipo == "Identifier" and nodo.get("label"):
        return nodo["name"]
    if tipo == "UnaryExpr":
        valor = evaluar_constante(nodo["argument"])
        return -valor if isinstance(valor, (int, float)) else None
    if tipo == "BinaryExpr":
        izq = evaluar_constante(nodo["left"])
        der = evaluar_constante(nodo["right"])
        if izq is None or der is None:
            return None
        return aplicar_operador(nodo["operator"], izq, der)
    return None


def aplicar_operador(op: str, a, b):
    """Aplica un operador binario con la semántica de TramaDSL (o ``None`` si no es válido)."""
    numeros = isinstance(a, (int, float)) and isinstance(b, (int, float)) \
        and not isinstance(a, bool) and not isinstance(b, bool)
    cadenas = isinstance(a, str) and isinstance(b, str)
    try:
        if op == "+" and (numeros or cadenas):
            return normalizar_numero(a + b) if numeros else a + b
        if op == "-" and numeros:
            return normalizar_numero(a - b)
        if op == "*" and numeros:
            return normalizar_numero(a * b)
        if op == "/" and numeros:
            return None if b == 0 else normalizar_numero(a / b)
        if op in ("==", "!=") and (numeros or cadenas):
            return (a == b) if op == "==" else (a != b)
        if op in ("<", ">", "<=", ">=") and numeros:
            return {"<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]
    except (OverflowError, ArithmeticError):
        return None
    return None
