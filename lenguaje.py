"""Definición configurable de TramaDSL 2.0.

El lenguaje (tokens, palabras reservadas, comandos y reglas semánticas) se
describe en ``config/lenguaje.json``. A partir de esa descripción este módulo:

1. construye las especificaciones léxicas (una expresión regular por token);
2. genera el AFND (Thompson) y el AFD (subconjuntos) de cada token;
3. genera la gramática LL(1) del lenguaje (incluidos los comandos configurados)
   y calcula sus conjuntos PRIMERO y SIGUIENTE.
"""
from __future__ import annotations
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .afnd import construir_afnd
from .afd import construir_afd, AFD

RUTA_CONFIG = Path(__file__).resolve().parent.parent / "config" / "lenguaje.json"
TIPOS_ARGUMENTO = {"NUMERO", "ETIQUETA", "CUALQUIERA"}
REGLAS_SEMANTICAS = {None, "turno", "no_negativo", "patron"}
TOKENS_OBLIGATORIOS = (
    "IDENTIFICADOR", "NUMERO", "CADENA", "ASIGNACION", "PUNTO_Y_COMA",
    "PAREN_IZQ", "PAREN_DER", "LLAVE_IZQ", "LLAVE_DER",
    "OP_SUMA", "OP_RESTA", "OP_MULT", "OP_DIV",
    "OP_IGUAL", "OP_DISTINTO", "OP_MENOR", "OP_MAYOR", "OP_MENOR_IGUAL", "OP_MAYOR_IGUAL",
)
PALABRAS_BASE = ("DEF", "SI", "ENTONCES", "SINO")
EPSILON = "ε"
FIN = "$"


class ConfiguracionInvalida(ValueError):
    """Se lanza cuando la configuración del lenguaje es inconsistente."""


@dataclass
class Lenguaje:
    nombre: str
    version: str
    config: dict[str, Any]
    token_specs: list[dict[str, str]] = field(default_factory=list)
    automatas: list[tuple[dict[str, str], AFD]] = field(default_factory=list)
    comandos: dict[str, dict[str, Any]] = field(default_factory=dict)
    palabras_reservadas: dict[str, str] = field(default_factory=dict)
    gramatica: dict[str, list[list[str]]] = field(default_factory=dict)
    primeros: dict[str, set[str]] = field(default_factory=dict)
    siguientes: dict[str, set[str]] = field(default_factory=dict)

    @property
    def turnos_validos(self) -> set[str]:
        return {t.upper() for t in self.config.get("turnos_validos", [])}

    @property
    def producciones(self) -> list[dict[str, str]]:
        """Producciones numeradas P1..Pn en notación BNF."""
        salida = []
        numero = 1
        for cabeza, alternativas in self.gramatica.items():
            for cuerpo in alternativas:
                salida.append({
                    "nombre": f"P{numero}",
                    "cabeza": cabeza,
                    "cuerpo": " ".join(cuerpo) if cuerpo else EPSILON,
                    "produccion": f"{cabeza} → {' '.join(cuerpo) if cuerpo else EPSILON}",
                })
                numero += 1
        return salida


def _validar(config: dict[str, Any]) -> None:
    for clave in ("tokens", "comandos"):
        if clave not in config:
            raise ConfiguracionInvalida(f"Falta la clave obligatoria '{clave}'.")
    tokens = config["tokens"]
    for requerido in TOKENS_OBLIGATORIOS:
        if requerido not in tokens:
            raise ConfiguracionInvalida(f"Falta el token obligatorio {requerido}.")
    if not config["comandos"]:
        raise ConfiguracionInvalida("Debe definirse al menos un comando.")
    nombres: set[str] = set(PALABRAS_BASE)
    for comando in config["comandos"]:
        nombre = comando.get("nombre", "")
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", nombre or ""):
            raise ConfiguracionInvalida(f"Nombre de comando inválido: {nombre!r}.")
        if nombre in nombres or nombre in tokens:
            raise ConfiguracionInvalida(f"Comando duplicado o en conflicto con otra palabra: {nombre}.")
        nombres.add(nombre)
        if comando.get("argumento") not in TIPOS_ARGUMENTO:
            raise ConfiguracionInvalida(f"{nombre}: el argumento debe ser NUMERO, ETIQUETA o CUALQUIERA.")
        if comando.get("regla") not in REGLAS_SEMANTICAS:
            raise ConfiguracionInvalida(f"{nombre}: regla semántica no soportada.")
        if comando.get("regla") == "patron":
            try:
                re.compile(comando.get("patron") or "")
            except re.error as exc:
                raise ConfiguracionInvalida(f"{nombre}: patrón inválido ({exc}).") from exc
            if not comando.get("patron"):
                raise ConfiguracionInvalida(f"{nombre}: la regla 'patron' requiere el campo 'patron'.")


# --------------------------------------------------------------------------
# Gramática LL(1)
# --------------------------------------------------------------------------

def generar_gramatica(comandos: dict[str, dict[str, Any]]) -> dict[str, list[list[str]]]:
    """Gramática sin recursión izquierda; los comandos salen de la configuración."""
    return {
        "programa": [["lista_sentencias"]],
        "lista_sentencias": [["sentencia", "lista_sentencias"], []],
        "sentencia": [["declaracion"], ["asignacion"], ["condicional"], ["comando"]],
        "declaracion": [["DEF", "IDENTIFICADOR", "=", "expresion", ";"]],
        "asignacion": [["IDENTIFICADOR", "=", "expresion", ";"]],
        "condicional": [["SI", "(", "condicion", ")", "ENTONCES", "bloque", "parte_sino"]],
        "parte_sino": [["SINO", "cuerpo_sino"], []],
        "cuerpo_sino": [["bloque"], ["condicional"]],
        "bloque": [["{", "lista_sentencias", "}"]],
        "comando": [[nombre, "expresion", ";"] for nombre in comandos],
        "condicion": [["expresion", "op_rel", "expresion"]],
        "op_rel": [["=="], ["!="], ["<"], [">"], ["<="], [">="]],
        "expresion": [["termino", "expresion'"]],
        "expresion'": [["+", "termino", "expresion'"], ["-", "termino", "expresion'"], []],
        "termino": [["factor", "termino'"]],
        "termino'": [["*", "factor", "termino'"], ["/", "factor", "termino'"], []],
        "factor": [["NUMERO"], ["CADENA"], ["IDENTIFICADOR"], ["(", "expresion", ")"], ["-", "factor"]],
    }


def calcular_primeros(gramatica: dict[str, list[list[str]]]) -> dict[str, set[str]]:
    primeros: dict[str, set[str]] = {nt: set() for nt in gramatica}
    cambio = True
    while cambio:
        cambio = False
        for cabeza, alternativas in gramatica.items():
            for cuerpo in alternativas:
                nuevos = primeros_de_secuencia(cuerpo, gramatica, primeros)
                if not nuevos <= primeros[cabeza]:
                    primeros[cabeza] |= nuevos
                    cambio = True
    return primeros


def primeros_de_secuencia(secuencia: list[str], gramatica, primeros) -> set[str]:
    resultado: set[str] = set()
    for simbolo in secuencia:
        if simbolo not in gramatica:
            resultado.add(simbolo)
            return resultado
        resultado |= primeros[simbolo] - {EPSILON}
        if EPSILON not in primeros[simbolo]:
            return resultado
    resultado.add(EPSILON)
    return resultado


def calcular_siguientes(gramatica, primeros, inicial: str = "programa") -> dict[str, set[str]]:
    siguientes: dict[str, set[str]] = {nt: set() for nt in gramatica}
    siguientes[inicial].add(FIN)
    cambio = True
    while cambio:
        cambio = False
        for cabeza, alternativas in gramatica.items():
            for cuerpo in alternativas:
                for i, simbolo in enumerate(cuerpo):
                    if simbolo not in gramatica:
                        continue
                    resto = primeros_de_secuencia(cuerpo[i + 1:], gramatica, primeros)
                    nuevos = resto - {EPSILON}
                    if EPSILON in resto:
                        nuevos |= siguientes[cabeza]
                    if not nuevos <= siguientes[simbolo]:
                        siguientes[simbolo] |= nuevos
                        cambio = True
    return siguientes


def conflictos_ll1(lenguaje: "Lenguaje") -> list[str]:
    """Devuelve los conflictos LL(1) de la gramática (lista vacía si es LL(1))."""
    conflictos = []
    for cabeza, alternativas in lenguaje.gramatica.items():
        vistos: dict[str, int] = {}
        for indice, cuerpo in enumerate(alternativas):
            prim = primeros_de_secuencia(cuerpo, lenguaje.gramatica, lenguaje.primeros)
            seleccion = (prim - {EPSILON}) | (lenguaje.siguientes[cabeza] if EPSILON in prim else set())
            for terminal in seleccion:
                if terminal in vistos:
                    conflictos.append(f"{cabeza}: alternativas {vistos[terminal] + 1} y {indice + 1} comparten '{terminal}'")
                vistos[terminal] = indice
    return conflictos


# --------------------------------------------------------------------------
# Construcción del lenguaje
# --------------------------------------------------------------------------

def construir_lenguaje(config: dict[str, Any]) -> Lenguaje:
    _validar(config)
    lang = Lenguaje(config.get("nombre", "DSL"), config.get("version", "1.0"), config)
    lang.comandos = {c["nombre"]: c for c in config["comandos"]}

    lang.palabras_reservadas = {p: d for p, d in config.get("palabras_reservadas", {}).items()}
    for base in PALABRAS_BASE:
        lang.palabras_reservadas.setdefault(base, "Palabra reservada de control.")
    for nombre, datos in lang.comandos.items():
        lang.palabras_reservadas[nombre] = datos.get("descripcion", "Comando logístico.")

    # Las palabras reservadas se reconocen con su propio AFD. Ante un empate de
    # longitud con IDENTIFICADOR gana PALABRA_RESERVADA porque aparece primero.
    palabras = sorted(lang.palabras_reservadas, key=lambda p: (-len(p), p))
    regex_palabras = "|".join(palabras)
    lang.token_specs = [{
        "token": "PALABRA_RESERVADA",
        "categoria": "PALABRA_RESERVADA",
        "regex": regex_palabras,
        "python_regex": "(?:" + regex_palabras + ")",
        "descripcion": "Palabras reservadas: " + ", ".join(lang.palabras_reservadas) + ".",
        "aceptados": ["DEF", "SINO", "REGISTRAR"],
        "rechazados": ["def", "SIN", "REGISTRAR2"],
    }]
    for nombre, datos in config["tokens"].items():
        lang.token_specs.append({
            "token": nombre,
            "categoria": datos.get("categoria", nombre),
            "regex": datos["regex"],
            "python_regex": datos.get("python_regex", datos["regex"]),
            "descripcion": datos.get("descripcion", ""),
            "aceptados": datos.get("aceptados", []),
            "rechazados": datos.get("rechazados", []),
        })

    # AFND → AFD para cada token (el orden fija la prioridad ante empates).
    lang.automatas = [
        (spec, construir_afd(construir_afnd(spec["regex"])))
        for spec in lang.token_specs
    ]

    lang.gramatica = generar_gramatica(lang.comandos)
    lang.primeros = calcular_primeros(lang.gramatica)
    lang.siguientes = calcular_siguientes(lang.gramatica, lang.primeros)
    return lang


def cargar_lenguaje(ruta: Path | str | None = None) -> Lenguaje:
    ruta = Path(ruta) if ruta else RUTA_CONFIG
    with open(ruta, encoding="utf-8") as fh:
        return construir_lenguaje(json.load(fh))


LENGUAJE = cargar_lenguaje()
