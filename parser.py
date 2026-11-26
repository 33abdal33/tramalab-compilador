"""Fase 2 · Análisis sintáctico.

Parser descendente recursivo predictivo LL(1) que implementa la gramática de
``lenguaje.generar_gramatica``. Construye un Árbol de Sintaxis Abstracta (AST)
en JSON con nodos ``Program``, ``VarDecl``, ``Assign``, ``IfStmt``,
``CommandStmt``, ``BinaryExpr``, ``UnaryExpr``, ``Literal`` e ``Identifier``.

Recuperación de errores en modo pánico: ante un error se registra el
diagnóstico y se descartan tokens hasta un punto de sincronización (``;``,
``}`` o el inicio de otra sentencia), de modo que se informan varios errores
en una sola compilación.
"""
from __future__ import annotations
from typing import Any

from .lenguaje import LENGUAJE, Lenguaje

MAX_ERRORES = 100
MAX_PROFUNDIDAD = 150
MAX_OPERADORES_EXPRESION = 400

OPERADORES_RELACIONALES = {
    "OP_IGUAL": "==", "OP_DISTINTO": "!=", "OP_MENOR": "<",
    "OP_MAYOR": ">", "OP_MENOR_IGUAL": "<=", "OP_MAYOR_IGUAL": ">=",
}
ADITIVOS = {"OP_SUMA": "+", "OP_RESTA": "-"}
MULTIPLICATIVOS = {"OP_MULT": "*", "OP_DIV": "/"}
LEXEMA_ESPERADO = {
    "PUNTO_Y_COMA": "';'", "PAREN_IZQ": "'('", "PAREN_DER": "')'",
    "LLAVE_IZQ": "'{'", "LLAVE_DER": "'}'", "ASIGNACION": "'='",
    "IDENTIFICADOR": "un identificador", "ENTONCES": "'ENTONCES'",
}


class _ErrorSintactico(Exception):
    pass


class Parser:
    def __init__(self, tokens: list[dict[str, Any]], lenguaje: Lenguaje | None = None):
        self.lang = lenguaje or LENGUAJE
        self.tokens = tokens
        self.pos = 0
        self.errores: list[dict[str, Any]] = []
        self.profundidad = 0
        self.comandos = set(self.lang.comandos)
        self.inicio_sentencia = {"DEF", "SI", "IDENTIFICADOR"} | self.comandos
        ultimo = tokens[-1] if tokens else {"linea": 1, "columna": 0, "lexema": ""}
        self.eof = {"tipo": "EOF", "categoria": "EOF", "lexema": "fin de archivo",
                    "linea": ultimo["linea"], "columna": ultimo["columna"] + len(ultimo["lexema"])}

    # ------------------------------------------------------------------ util
    def actual(self) -> dict[str, Any]:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else self.eof

    def ver(self, *tipos: str) -> bool:
        return self.actual()["tipo"] in tipos

    def avanzar(self) -> dict[str, Any]:
        token = self.actual()
        if self.pos < len(self.tokens):
            self.pos += 1
        return token

    def esperar(self, tipo: str, contexto: str) -> dict[str, Any]:
        if self.ver(tipo):
            return self.avanzar()
        self.error(f"Se esperaba {LEXEMA_ESPERADO.get(tipo, tipo)} {contexto}")
        raise _ErrorSintactico()

    def error(self, mensaje: str, token: dict[str, Any] | None = None) -> None:
        token = token or self.actual()
        encontrado = "fin de archivo" if token["tipo"] == "EOF" else f"'{token['lexema']}'"
        if len(self.errores) < MAX_ERRORES:
            self.errores.append({
                "fase": "sintáctica",
                "mensaje": f"{mensaje}; se encontró {encontrado}.",
                "linea": token["linea"],
                "columna": token["columna"],
            })

    def sincronizar(self) -> None:
        """Modo pánico: descarta tokens hasta ';' (lo consume), '}' o una sentencia nueva."""
        # lista_sentencias garantiza el progreso si no se consumió ningún token.
        while not self.ver("EOF"):
            if self.ver("PUNTO_Y_COMA"):
                self.avanzar()
                return
            if self.ver("LLAVE_DER"):
                return
            if self.actual()["tipo"] in self.inicio_sentencia:
                return
            self.avanzar()

    @staticmethod
    def nodo(tipo: str, token: dict[str, Any], **campos) -> dict[str, Any]:
        return {"type": tipo, **campos, "line": token["linea"], "column": token["columna"]}

    # ------------------------------------------------------------ programa
    def programa(self) -> dict[str, Any]:
        inicio = self.tokens[0] if self.tokens else {"linea": 1, "columna": 1}
        cuerpo = self.lista_sentencias(cierre=None)
        return {"type": "Program", "body": cuerpo, "line": inicio["linea"], "column": inicio["columna"]}

    def lista_sentencias(self, cierre: str | None) -> list[dict[str, Any]]:
        sentencias = []
        while not self.ver("EOF") and not (cierre and self.ver(cierre)):
            if self.ver("LLAVE_DER") and cierre is None:
                self.error("Llave '}' sin un bloque abierto")
                self.avanzar()
                continue
            antes = self.pos
            sentencia = self.sentencia()
            if sentencia is not None:
                sentencias.append(sentencia)
            if self.pos == antes:  # garantiza progreso
                self.avanzar()
            if len(self.errores) >= MAX_ERRORES:
                break
        return sentencias

    def sentencia(self) -> dict[str, Any] | None:
        try:
            token = self.actual()
            tipo = token["tipo"]
            if tipo == "DEF":
                return self.declaracion()
            if tipo == "IDENTIFICADOR":
                return self.asignacion()
            if tipo == "SI":
                return self.condicional()
            if tipo in self.comandos:
                return self.comando()
            if tipo in ("SINO", "ENTONCES"):
                self.error(f"'{tipo}' fuera de una estructura SI")
            else:
                self.error("Se esperaba el inicio de una sentencia (DEF, SI, un comando o una asignación)")
            raise _ErrorSintactico()
        except _ErrorSintactico:
            self.sincronizar()
            return None

    def declaracion(self) -> dict[str, Any]:
        tok_def = self.avanzar()
        nombre = self.esperar("IDENTIFICADOR", "después de DEF")
        self.esperar("ASIGNACION", f"después de 'DEF {nombre['lexema']}' (toda variable debe inicializarse)")
        valor = self.expresion()
        self.esperar("PUNTO_Y_COMA", "al final de la declaración")
        return self.nodo("VarDecl", tok_def, name=nombre["lexema"], init=valor)

    def asignacion(self) -> dict[str, Any]:
        nombre = self.avanzar()
        if not self.ver("ASIGNACION"):
            self.error(f"Se esperaba '=' después de '{nombre['lexema']}' (sentencia de asignación)")
            raise _ErrorSintactico()
        self.avanzar()
        valor = self.expresion()
        self.esperar("PUNTO_Y_COMA", "al final de la asignación")
        return self.nodo("Assign", nombre, name=nombre["lexema"], value=valor)

    def condicional(self) -> dict[str, Any]:
        tok_si = self.avanzar()
        self.profundidad += 1
        try:
            if self.profundidad > MAX_PROFUNDIDAD:
                self.error("Anidamiento de SI demasiado profundo")
                raise _ErrorSintactico()
            try:
                self.esperar("PAREN_IZQ", "después de SI")
                condicion = self.condicion()
                self.esperar("PAREN_DER", "al cerrar la condición")
                self.esperar("ENTONCES", "después de la condición")
            except _ErrorSintactico:
                # Recuperación local: se salta la cabecera dañada y se analiza el bloque.
                condicion = self.nodo("ErrorNode", tok_si, message="Condición inválida")
                while not self.ver("EOF", "LLAVE_IZQ", "PUNTO_Y_COMA", "LLAVE_DER"):
                    self.avanzar()
                if not self.ver("LLAVE_IZQ"):
                    raise
            entonces = self.bloque()
            sino = None
            if self.ver("SINO"):
                self.avanzar()
                if self.ver("SI"):
                    sino = [self.condicional()]
                else:
                    sino = self.bloque()
            return self.nodo("IfStmt", tok_si, test=condicion, consequent=entonces, alternate=sino)
        finally:
            self.profundidad -= 1

    def bloque(self) -> list[dict[str, Any]]:
        abre = self.esperar("LLAVE_IZQ", "para abrir el bloque")
        cuerpo = self.lista_sentencias(cierre="LLAVE_DER")
        if self.ver("LLAVE_DER"):
            self.avanzar()
        else:
            self.error(f"Falta '}}' para cerrar el bloque abierto en la línea {abre['linea']}")
        return cuerpo

    def comando(self) -> dict[str, Any]:
        tok = self.avanzar()
        if self.ver("PUNTO_Y_COMA"):
            self.error(f"El comando {tok['tipo']} necesita un argumento")
            raise _ErrorSintactico()
        argumento = self.expresion()
        self.esperar("PUNTO_Y_COMA", f"al final del comando {tok['tipo']}")
        return self.nodo("CommandStmt", tok, command=tok["tipo"], argument=argumento)

    # ---------------------------------------------------------- expresiones
    def condicion(self) -> dict[str, Any]:
        izquierda = self.expresion(en_condicion=True)
        token = self.actual()
        if token["tipo"] not in OPERADORES_RELACIONALES:
            self.error("Se esperaba un operador relacional (==, !=, <, >, <=, >=) en la condición")
            raise _ErrorSintactico()
        self.avanzar()
        derecha = self.expresion()
        return self.nodo("BinaryExpr", token, operator=OPERADORES_RELACIONALES[token["tipo"]],
                         left=izquierda, right=derecha)

    def expresion(self, en_condicion: bool = False) -> dict[str, Any]:
        izquierda = self.termino()
        operadores = 0
        while self.actual()["tipo"] in ADITIVOS:
            token = self.avanzar()
            derecha = self.termino()
            izquierda = self.nodo("BinaryExpr", token, operator=ADITIVOS[token["tipo"]],
                                  left=izquierda, right=derecha)
            operadores += 1
            if operadores > MAX_OPERADORES_EXPRESION:
                self.error("Expresión demasiado larga")
                raise _ErrorSintactico()
        if not en_condicion and self.actual()["tipo"] in OPERADORES_RELACIONALES:
            self.error("Los operadores relacionales solo se permiten en la condición de un SI")
            raise _ErrorSintactico()
        return izquierda

    def termino(self) -> dict[str, Any]:
        izquierda = self.factor()
        operadores = 0
        while self.actual()["tipo"] in MULTIPLICATIVOS:
            token = self.avanzar()
            derecha = self.factor()
            izquierda = self.nodo("BinaryExpr", token, operator=MULTIPLICATIVOS[token["tipo"]],
                                  left=izquierda, right=derecha)
            operadores += 1
            if operadores > MAX_OPERADORES_EXPRESION:
                self.error("Expresión demasiado larga")
                raise _ErrorSintactico()
        return izquierda

    def factor(self) -> dict[str, Any]:
        token = self.actual()
        tipo = token["tipo"]
        if tipo == "NUMERO":
            self.avanzar()
            texto = token["lexema"]
            valor = float(texto) if "." in texto else int(texto)
            return self.nodo("Literal", token, valueType="NUMBER", value=valor, raw=texto)
        if tipo == "CADENA":
            self.avanzar()
            return self.nodo("Literal", token, valueType="STRING", value=token["lexema"][1:-1], raw=token["lexema"])
        if tipo == "IDENTIFICADOR":
            self.avanzar()
            return self.nodo("Identifier", token, name=token["lexema"])
        if tipo == "PAREN_IZQ":
            self.avanzar()
            self.profundidad += 1
            try:
                if self.profundidad > MAX_PROFUNDIDAD:
                    self.error("Paréntesis anidados demasiado profundos")
                    raise _ErrorSintactico()
                interior = self.expresion()
            finally:
                self.profundidad -= 1
            self.esperar("PAREN_DER", "para cerrar el paréntesis")
            return interior
        if tipo == "OP_RESTA":
            self.avanzar()
            self.profundidad += 1
            try:
                if self.profundidad > MAX_PROFUNDIDAD:
                    self.error("Demasiados operadores unarios encadenados")
                    raise _ErrorSintactico()
                operando = self.factor()
            finally:
                self.profundidad -= 1
            return self.nodo("UnaryExpr", token, operator="-", argument=operando)
        if tipo in self.comandos or tipo in ("DEF", "SI", "ENTONCES", "SINO"):
            self.error(f"La palabra reservada {tipo} no puede usarse como valor")
        else:
            self.error("Se esperaba un valor (número, cadena, variable o '(')")
        raise _ErrorSintactico()


def contar_sentencias(cuerpo: list[dict[str, Any]]) -> int:
    total = 0
    for nodo in cuerpo:
        total += 1
        if nodo["type"] == "IfStmt":
            total += contar_sentencias(nodo["consequent"]) + contar_sentencias(nodo["alternate"] or [])
    return total


def analizar_sintaxis(tokens: list[dict[str, Any]], lenguaje: Lenguaje | None = None) -> dict[str, Any]:
    parser = Parser(tokens, lenguaje)
    ast = parser.programa()
    return {"ast": ast, "errores": parser.errores, "cantidad_sentencias": contar_sentencias(ast["body"])}
