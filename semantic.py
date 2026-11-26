"""Fase 3 · Análisis semántico.

Recorre el AST, construye la tabla de símbolos con ámbitos anidados y decora
el árbol: cada expresión recibe su ``dataType`` y cada referencia a variable
el nombre único (``ref``) que usarán las fases de síntesis.

Errores detectados:
  * variable usada o asignada sin declararla con ``DEF``;
  * redeclaración en el mismo ámbito;
  * tipos incompatibles (p. ej. ``STRING + NUMBER``) y asignaciones de otro tipo;
  * argumento de comando con tipo incorrecto, turno inválido, valor negativo;
  * división entre cero constante;
  * reglas de dominio: ``REGISTRAR``/``REPORTAR_MERMA`` sin ``INICIAR_TURNO`` previo
    (análisis de flujo que considera ambas ramas de cada ``SI``).

Advertencias: variables sin usar, variables que ocultan a otras, condiciones
constantes y turnos reiniciados.
"""
from __future__ import annotations
import keyword
import re
from dataclasses import dataclass, field
from typing import Any

from .ast_utils import expresion_a_texto, evaluar_constante
from .lenguaje import LENGUAJE, Lenguaje

NUMBER, STRING, BOOLEAN, ERROR = "NUMBER", "STRING", "BOOLEAN", "ERROR"
ARITMETICOS = {"+", "-", "*", "/"}
ORDEN = {"<", ">", "<=", ">="}

_RESERVADAS_DESTINO = set(keyword.kwlist) | set(getattr(keyword, "softkwlist", [])) | {
    # JavaScript
    "break", "case", "catch", "class", "const", "continue", "debugger", "default", "delete", "do",
    "else", "export", "extends", "false", "finally", "for", "function", "if", "import", "in",
    "instanceof", "new", "null", "return", "super", "switch", "this", "throw", "true", "try",
    "typeof", "var", "void", "while", "with", "yield", "let", "static", "enum", "await",
    "implements", "package", "protected", "interface", "private", "public", "arguments", "eval",
    "undefined", "NaN", "Infinity", "console", "String", "Number", "Math", "Error", "Object",
    # Python y runtime generado
    "print", "str", "int", "float", "isinstance", "bool", "re", "ValueError", "RuntimeError",
    "main", "True", "False", "None",
}


@dataclass
class Simbolo:
    nombre: str
    tipo: str
    valor_inicial: str
    linea: int
    columna: int
    ambito: str
    nombre_ir: str
    usos: int = 0
    asignaciones: int = 0
    lineas_uso: list[int] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        if self.usos == 0:
            estado = "Declarada · sin usar"
        elif self.asignaciones:
            estado = "Usada · modificada"
        else:
            estado = "Usada"
        return {
            "nombre": self.nombre,
            "tipo": self.tipo,
            "valor_inicial": self.valor_inicial,
            "ambito": self.ambito,
            "linea": self.linea,
            "columna": self.columna,
            "usos": self.usos,
            "asignaciones": self.asignaciones,
            "lineas_uso": self.lineas_uso[:20],
            "estado": estado,
            "nombre_ir": self.nombre_ir,
        }


def _fusionar_turno(a: str, b: str) -> str:
    return a if a == b else "quizas"


class AnalizadorSemantico:
    def __init__(self, lenguaje: Lenguaje | None = None):
        self.lang = lenguaje or LENGUAJE
        self.ambitos: list[tuple[str, dict[str, Simbolo]]] = []
        self.simbolos: list[Simbolo] = []
        self.errores: list[dict[str, Any]] = []
        self.advertencias: list[dict[str, Any]] = []
        self.nombres_ir: set[str] = set()
        self.reservados = set(_RESERVADAS_DESTINO)
        for nombre in self.lang.comandos:
            self.reservados.add(nombre.lower())
            self.reservados.add(_camel(nombre))
        self.turno = "no"           # "no" | "si" | "quizas"
        self.linea_turno: int | None = None
        self.contador_si = 0

    # ------------------------------------------------------------ helpers
    def error(self, nodo: dict[str, Any], mensaje: str) -> None:
        self.errores.append({"fase": "semántica", "mensaje": mensaje,
                             "linea": nodo.get("line", 1), "columna": nodo.get("column", 1)})

    def advertencia(self, nodo: dict[str, Any], mensaje: str) -> None:
        self.advertencias.append({"fase": "semántica", "mensaje": mensaje,
                                  "linea": nodo.get("line", 1), "columna": nodo.get("column", 1)})

    def buscar(self, nombre: str) -> Simbolo | None:
        for _, tabla in reversed(self.ambitos):
            if nombre in tabla:
                return tabla[nombre]
        return None

    def nombre_unico(self, nombre: str) -> str:
        base = nombre
        if base in self.reservados or re.fullmatch(r"[tL]\d+", base) or base.startswith("_"):
            base = f"{nombre}_v"
        candidato, n = base, 2
        while candidato in self.nombres_ir:
            candidato = f"{base}_{n}"
            n += 1
        self.nombres_ir.add(candidato)
        return candidato

    # ------------------------------------------------------------ recorrido
    def analizar(self, programa: dict[str, Any]) -> None:
        self.ambitos.append(("global", {}))
        self.bloque(programa["body"])
        self.ambitos.pop()
        for simbolo in self.simbolos:
            if simbolo.usos == 0:
                self.advertencias.append({
                    "fase": "semántica",
                    "mensaje": f"La variable '{simbolo.nombre}' se declara pero nunca se lee "
                               f"(el optimizador eliminará su asignación).",
                    "linea": simbolo.linea, "columna": simbolo.columna,
                })
        self.advertencias.sort(key=lambda a: (a["linea"], a["columna"]))

    def bloque(self, sentencias: list[dict[str, Any]]) -> None:
        for sentencia in sentencias:
            getattr(self, "s_" + sentencia["type"])(sentencia)

    def s_VarDecl(self, nodo):
        tipo = self.expresion(nodo["init"])
        nombre = nodo["name"]
        ambito, tabla = self.ambitos[-1]
        if nombre in tabla:
            previo = tabla[nombre]
            self.error(nodo, f"La variable '{nombre}' ya fue declarada en este ámbito (línea {previo.linea}).")
            nodo["ref"] = previo.nombre_ir
            return
        externo = self.buscar(nombre)
        if externo is not None:
            self.advertencia(nodo, f"La variable '{nombre}' oculta a la declarada en la línea {externo.linea} "
                                   f"(ámbito {externo.ambito}).")
        simbolo = Simbolo(
            nombre=nombre,
            tipo=tipo if tipo in (NUMBER, STRING) else "DESCONOCIDO",
            valor_inicial=expresion_a_texto(nodo["init"]),
            linea=nodo["line"], columna=nodo["column"], ambito=ambito,
            nombre_ir=self.nombre_unico(nombre),
        )
        tabla[nombre] = simbolo
        self.simbolos.append(simbolo)
        nodo["ref"] = simbolo.nombre_ir
        nodo["dataType"] = simbolo.tipo

    def s_Assign(self, nodo):
        tipo = self.expresion(nodo["value"])
        simbolo = self.buscar(nodo["name"])
        if simbolo is None:
            self.error(nodo, f"Asignación a '{nodo['name']}', que no ha sido declarada. "
                             f"Declárala primero con DEF {nodo['name']} = …;")
            return
        simbolo.asignaciones += 1
        nodo["ref"] = simbolo.nombre_ir
        nodo["dataType"] = simbolo.tipo
        if tipo != ERROR and simbolo.tipo in (NUMBER, STRING) and tipo != simbolo.tipo:
            self.error(nodo, f"Tipos incompatibles: no se puede asignar un {tipo} a '{simbolo.nombre}', "
                             f"declarada como {simbolo.tipo} en la línea {simbolo.linea}.")

    def s_IfStmt(self, nodo):
        self.contador_si += 1
        etiqueta = f"SI#{self.contador_si} (L{nodo['line']})"
        tipo = self.expresion(nodo["test"])
        if tipo not in (BOOLEAN, ERROR):
            self.error(nodo["test"], "La condición del SI debe ser una comparación.")
        constante = evaluar_constante(nodo["test"]) if tipo == BOOLEAN else None
        if isinstance(constante, bool):
            rama = "ENTONCES" if constante else ("SINO" if nodo["alternate"] else "ninguna rama")
            self.advertencia(nodo["test"], f"La condición siempre es {'verdadera' if constante else 'falsa'}: "
                                           f"solo se ejecuta {rama}.")
        turno_inicial = self.turno
        self.ambitos.append((f"{etiqueta} · ENTONCES", {}))
        self.bloque(nodo["consequent"])
        self.ambitos.pop()
        turno_entonces = self.turno
        self.turno = turno_inicial
        if nodo["alternate"] is not None:
            self.ambitos.append((f"{etiqueta} · SINO", {}))
            self.bloque(nodo["alternate"])
            self.ambitos.pop()
        self.turno = _fusionar_turno(turno_entonces, self.turno)

    def s_CommandStmt(self, nodo):
        comando = nodo["command"]
        cfg = self.lang.comandos[comando]
        argumento = nodo["argument"]
        esperado = cfg["argumento"]

        if esperado == "ETIQUETA" and argumento["type"] == "Identifier" and self.buscar(argumento["name"]) is None:
            # Un identificador no declarado en un comando de etiqueta es un literal (M2, NOCHE, ALG01).
            argumento["label"] = True
            argumento["dataType"] = STRING
            tipo = STRING
        else:
            tipo = self.expresion(argumento)

        if tipo != ERROR:
            if esperado == "NUMERO" and tipo != NUMBER:
                self.error(argumento, f"{comando} espera un valor NUMBER y recibió {tipo}.")
                tipo = ERROR
            elif esperado == "ETIQUETA" and tipo != STRING:
                self.error(argumento, f"{comando} espera una etiqueta (identificador o STRING) y recibió {tipo}.")
                tipo = ERROR

        valor = evaluar_constante(argumento) if tipo != ERROR else None
        regla = cfg.get("regla")
        if valor is not None:
            if regla == "turno" and str(valor).upper() not in self.lang.turnos_validos:
                validos = ", ".join(sorted(self.lang.turnos_validos))
                self.error(argumento, f"Turno inválido '{valor}'. Valores permitidos: {validos}.")
            elif regla == "no_negativo" and isinstance(valor, (int, float)) and valor < 0:
                self.error(argumento, f"{comando} no admite valores negativos ({valor}).")
            elif regla == "patron" and not re.fullmatch(cfg["patron"], str(valor)):
                self.error(argumento, f"El valor '{valor}' no cumple el patrón de {comando}: {cfg['patron']}")

        if cfg.get("requiere_turno"):
            if self.turno == "no":
                self.error(nodo, f"{comando} requiere un turno activo: ejecuta INICIAR_TURNO antes de esta línea.")
            elif self.turno == "quizas":
                self.error(nodo, f"{comando} requiere un turno activo, pero INICIAR_TURNO solo se ejecuta "
                                 f"en algunas ramas de un SI anterior.")
        if cfg.get("inicia_turno"):
            if self.turno == "si":
                self.advertencia(nodo, f"Se reinicia el turno: ya había uno activo desde la línea {self.linea_turno}.")
            self.turno = "si"
            self.linea_turno = nodo["line"]

    # ------------------------------------------------------------ expresiones
    def expresion(self, nodo: dict[str, Any]) -> str:
        tipo = getattr(self, "e_" + nodo["type"])(nodo)
        nodo["dataType"] = tipo
        return tipo

    def e_ErrorNode(self, nodo):
        return ERROR

    def e_Literal(self, nodo):
        return nodo["valueType"]

    def e_Identifier(self, nodo):
        simbolo = self.buscar(nodo["name"])
        if simbolo is None:
            self.error(nodo, f"La variable '{nodo['name']}' no está declarada. Usa DEF {nodo['name']} = …; antes de usarla.")
            return ERROR
        simbolo.usos += 1
        simbolo.lineas_uso.append(nodo["line"])
        nodo["ref"] = simbolo.nombre_ir
        return simbolo.tipo if simbolo.tipo in (NUMBER, STRING) else ERROR

    def e_UnaryExpr(self, nodo):
        tipo = self.expresion(nodo["argument"])
        if tipo == ERROR:
            return ERROR
        if tipo != NUMBER:
            self.error(nodo, f"El operador '-' unario requiere un NUMBER y recibió {tipo}.")
            return ERROR
        return NUMBER

    def e_BinaryExpr(self, nodo):
        op = nodo["operator"]
        izq = self.expresion(nodo["left"])
        der = self.expresion(nodo["right"])
        if ERROR in (izq, der):
            return ERROR
        if op in ARITMETICOS:
            if izq == der == NUMBER:
                if op == "/" and evaluar_constante(nodo["right"]) == 0:
                    self.error(nodo, "División entre cero.")
                    return ERROR
                return NUMBER
            if op == "+" and izq == der == STRING:
                return STRING
            detalle = " (para concatenar, ambos operandos deben ser STRING)" if op == "+" else ""
            self.error(nodo, f"Tipos incompatibles: no se puede operar {izq} {op} {der}{detalle}.")
            return ERROR
        if op in ORDEN:
            if izq == der == NUMBER:
                return BOOLEAN
            self.error(nodo, f"Tipos incompatibles: '{op}' compara solo NUMBER y recibió {izq} {op} {der}.")
            return ERROR
        if izq != der:
            self.error(nodo, f"Tipos incompatibles: no se puede comparar {izq} {op} {der}.")
            return ERROR
        return BOOLEAN


def _camel(nombre: str) -> str:
    partes = nombre.lower().split("_")
    return partes[0] + "".join(p.capitalize() for p in partes[1:])


def analizar_semantica(ast: dict[str, Any], lenguaje: Lenguaje | None = None) -> dict[str, Any]:
    analizador = AnalizadorSemantico(lenguaje)
    analizador.analizar(ast)
    return {
        "simbolos": [s.to_dict() for s in analizador.simbolos],
        "errores": analizador.errores,
        "advertencias": analizador.advertencias,
    }
