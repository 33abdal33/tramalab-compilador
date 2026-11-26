"""Fase 1 · Análisis léxico.

Reconoce lexemas por máxima coincidencia ejecutando los AFD generados a partir
de las expresiones regulares de ``config/lenguaje.json`` (no usa ``re``).
Lleva la línea y la columna de cada token, ignora espacios y comentarios
``// ...`` y se recupera de los errores saltando el carácter problemático.
"""
from __future__ import annotations
from typing import Any

from .afd import longitud_maxima_afd
from .lenguaje import LENGUAJE, Lenguaje

# Las especificaciones léxicas se generan desde config/lenguaje.json.
TOKEN_SPECS: list[dict[str, str]] = LENGUAJE.token_specs
TOKEN_AUTOMATA = LENGUAJE.automatas


def _tabla_despacho(automatas):
    """Para cada carácter inicial posible, lista los AFD candidatos (en orden)."""
    despacho: dict[str, list[tuple[dict[str, str], Any]]] = {}
    for spec, afd in automatas:
        for caracter, destino in afd.transitions[afd.start].items():
            if destino != afd.sink_state:
                despacho.setdefault(caracter, []).append((spec, afd))
    return despacho


def _despacho(lenguaje: Lenguaje):
    tabla = getattr(lenguaje, "_despacho", None)
    if tabla is None:
        tabla = _tabla_despacho(lenguaje.automatas)
        lenguaje._despacho = tabla
    return tabla


def analizar_lexico(codigo: str, lenguaje: Lenguaje | None = None) -> dict[str, Any]:
    """Devuelve ``{"tokens": [...], "errores": [...]}``.

    Cada token es ``{tipo, categoria, lexema, linea, columna}``. Para las
    palabras reservadas el ``tipo`` es la propia palabra (``DEF``, ``SI``…),
    que es lo que consume el analizador sintáctico.
    """
    lang = lenguaje or LENGUAJE
    despacho = _despacho(lang)
    tokens: list[dict[str, Any]] = []
    errores: list[dict[str, Any]] = []
    pos = 0
    n = len(codigo)
    linea = 1
    columna = 1

    while pos < n:
        char = codigo[pos]

        # Saltos de línea (CRLF cuenta como uno) y espacios.
        if char == "\r" or char == "\n":
            pos += 2 if (char == "\r" and pos + 1 < n and codigo[pos + 1] == "\n") else 1
            linea += 1
            columna = 1
            continue
        if char.isspace():
            pos += 1
            columna += 1
            continue

        # Comentario de línea.
        if char == "/" and pos + 1 < n and codigo[pos + 1] == "/":
            fin = pos
            while fin < n and codigo[fin] not in "\r\n":
                fin += 1
            columna += fin - pos
            pos = fin
            continue

        mejor_final: int | None = None
        mejor_spec: dict[str, str] | None = None
        # Máxima coincidencia: gana el lexema más largo; ante un empate,
        # prevalece el token que aparece primero en TOKEN_SPECS.
        for spec, afd in despacho.get(char, ()):
            final = longitud_maxima_afd(afd, codigo, pos)
            if final is not None and final > pos and (mejor_final is None or final > mejor_final):
                mejor_final = final
                mejor_spec = spec

        if mejor_final is not None and mejor_spec is not None:
            lexema = codigo[pos:mejor_final]
            tipo = lexema if mejor_spec["token"] == "PALABRA_RESERVADA" else mejor_spec["token"]
            tokens.append({
                "tipo": tipo,
                "categoria": mejor_spec["categoria"],
                "lexema": lexema,
                "linea": linea,
                "columna": columna,
            })
            pos = mejor_final
            columna += len(lexema)  # los lexemas no contienen saltos de línea
            continue

        if char == '"':
            # Cadena inválida: se descarta hasta la comilla de cierre o el fin de línea.
            fin = pos + 1
            while fin < n and codigo[fin] not in '"\r\n':
                fin += 1
            if fin < n and codigo[fin] == '"':
                fin += 1
                mensaje = "La cadena contiene un carácter no admitido por el token CADENA."
            else:
                mensaje = "Cadena sin cerrar: falta la comilla doble final en esta línea."
            errores.append({
                "fase": "léxica",
                "caracter": char,
                "mensaje": mensaje,
                "linea": linea,
                "columna": columna,
            })
            columna += fin - pos
            pos = fin
            continue

        mensaje = f"Carácter no reconocido: {char!r}"
        if char == "!":
            mensaje = "Carácter no reconocido: '!' (¿quisiste escribir '!='?)"
        errores.append({
            "fase": "léxica",
            "caracter": char,
            "mensaje": mensaje,
            "linea": linea,
            "columna": columna,
        })
        pos += 1
        columna += 1

    return {"tokens": tokens, "errores": errores}
