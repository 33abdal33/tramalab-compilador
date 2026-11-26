"""Fase 4 · Generación de código intermedio.

Recorre el AST decorado y produce Código de Tres Direcciones (TAC): cada
instrucción tiene a lo sumo un operador y tres direcciones. Usa temporales
``t1, t2…`` para los resultados parciales, etiquetas ``L1, L2…`` y saltos
``IF_FALSE x GOTO L`` / ``GOTO L`` para los condicionales, y ``PARAM`` +
``CALL`` para los comandos logísticos.

Esquema de traducción del SI (dirigido por la sintaxis)::

    t = <condición>
    IF_FALSE t GOTO L_sino
    <bloque ENTONCES>
    GOTO L_fin
  L_sino:
    <bloque SINO>
  L_fin:
"""
from __future__ import annotations
import json
import re
from dataclasses import dataclass, field, replace
from typing import Any, Union


@dataclass(frozen=True)
class Const:
    valor: Any

    def __str__(self) -> str:
        if isinstance(self.valor, bool):
            return "true" if self.valor else "false"
        if isinstance(self.valor, str):
            return json.dumps(self.valor, ensure_ascii=False)
        return repr(self.valor) if isinstance(self.valor, float) else str(self.valor)


Operando = Union[Const, str]
_TEMPORAL = re.compile(r"t\d+")


def es_temporal(operando: Any) -> bool:
    return isinstance(operando, str) and _TEMPORAL.fullmatch(operando) is not None


@dataclass
class Instr:
    """Instrucción TAC. ``op`` ∈ {copy, bin, un, if_false, goto, label, param, call}."""
    op: str
    dest: str | None = None
    a: Operando | None = None
    b: Operando | None = None
    operador: str | None = None
    etiqueta: str | None = None
    comando: str | None = None
    nargs: int = 0
    linea: int | None = None

    def copia(self, **cambios) -> "Instr":
        return replace(self, **cambios)

    def usos(self) -> list[str]:
        return [x for x in (self.a, self.b) if isinstance(x, str)]

    def definicion(self) -> str | None:
        return self.dest if self.op in ("copy", "bin", "un") else None

    def texto(self) -> str:
        op = self.op
        if op == "copy":
            return f"{self.dest} = {self.a}"
        if op == "bin":
            return f"{self.dest} = {self.a} {self.operador} {self.b}"
        if op == "un":
            return f"{self.dest} = - {self.a}"
        if op == "if_false":
            return f"IF_FALSE {self.a} GOTO {self.etiqueta}"
        if op == "goto":
            return f"GOTO {self.etiqueta}"
        if op == "label":
            return f"{self.etiqueta}:"
        if op == "param":
            return f"PARAM {self.a}"
        if op == "call":
            return f"CALL {self.comando}, {self.nargs}"
        return op

    def cuadrupla(self) -> dict[str, str]:
        s = lambda x: "" if x is None else str(x)  # noqa: E731
        op = self.op
        if op == "copy":
            return {"op": "=", "arg1": s(self.a), "arg2": "", "resultado": s(self.dest)}
        if op == "bin":
            return {"op": self.operador, "arg1": s(self.a), "arg2": s(self.b), "resultado": s(self.dest)}
        if op == "un":
            return {"op": "minus", "arg1": s(self.a), "arg2": "", "resultado": s(self.dest)}
        if op == "if_false":
            return {"op": "if_false", "arg1": s(self.a), "arg2": "", "resultado": s(self.etiqueta)}
        if op in ("goto", "label"):
            return {"op": op, "arg1": "", "arg2": "", "resultado": s(self.etiqueta)}
        if op == "param":
            return {"op": "param", "arg1": s(self.a), "arg2": "", "resultado": ""}
        return {"op": "call", "arg1": s(self.comando), "arg2": str(self.nargs), "resultado": ""}


def serializar(instrucciones: list[Instr]) -> list[dict[str, Any]]:
    return [
        # "tipo" es la clase de instrucción; op/arg1/arg2/resultado forman la cuádrupla.
        {"n": i + 1, "texto": ins.texto(), "tipo": ins.op, "linea": ins.linea, **ins.cuadrupla()}
        for i, ins in enumerate(instrucciones)
    ]


def listado(instrucciones: list[Instr]) -> str:
    return "\n".join(("" if ins.op == "label" else "    ") + ins.texto() for ins in instrucciones)


@dataclass
class GeneradorTAC:
    instrucciones: list[Instr] = field(default_factory=list)
    temporales: int = 0
    etiquetas: int = 0

    def temporal(self) -> str:
        self.temporales += 1
        return f"t{self.temporales}"

    def etiqueta(self) -> str:
        self.etiquetas += 1
        return f"L{self.etiquetas}"

    def emitir(self, instr: Instr) -> None:
        self.instrucciones.append(instr)

    # ------------------------------------------------------------ sentencias
    def programa(self, ast: dict[str, Any]) -> list[Instr]:
        self.bloque(ast["body"])
        return self.instrucciones

    def bloque(self, sentencias: list[dict[str, Any]]) -> None:
        for s in sentencias:
            getattr(self, "s_" + s["type"])(s)

    def s_VarDecl(self, nodo):
        valor = self.expresion(nodo["init"])
        self.emitir(Instr("copy", dest=nodo["ref"], a=valor, linea=nodo["line"]))

    def s_Assign(self, nodo):
        valor = self.expresion(nodo["value"])
        self.emitir(Instr("copy", dest=nodo["ref"], a=valor, linea=nodo["line"]))

    def s_CommandStmt(self, nodo):
        valor = self.expresion(nodo["argument"])
        self.emitir(Instr("param", a=valor, linea=nodo["line"]))
        self.emitir(Instr("call", comando=nodo["command"], nargs=1, linea=nodo["line"]))

    def s_IfStmt(self, nodo):
        condicion = self.expresion(nodo["test"])
        linea = nodo["line"]
        if nodo["alternate"] is None:
            fin = self.etiqueta()
            self.emitir(Instr("if_false", a=condicion, etiqueta=fin, linea=linea))
            self.bloque(nodo["consequent"])
            self.emitir(Instr("label", etiqueta=fin, linea=linea))
            return
        sino, fin = self.etiqueta(), self.etiqueta()
        self.emitir(Instr("if_false", a=condicion, etiqueta=sino, linea=linea))
        self.bloque(nodo["consequent"])
        self.emitir(Instr("goto", etiqueta=fin, linea=linea))
        self.emitir(Instr("label", etiqueta=sino, linea=linea))
        self.bloque(nodo["alternate"])
        self.emitir(Instr("label", etiqueta=fin, linea=linea))

    # ------------------------------------------------------------ expresiones
    def expresion(self, nodo: dict[str, Any]) -> Operando:
        tipo = nodo["type"]
        if tipo == "Literal":
            return Const(nodo["value"])
        if tipo == "Identifier":
            return Const(nodo["name"]) if nodo.get("label") else nodo["ref"]
        if tipo == "UnaryExpr":
            a = self.expresion(nodo["argument"])
            t = self.temporal()
            self.emitir(Instr("un", dest=t, a=a, operador="-", linea=nodo["line"]))
            return t
        if tipo == "BinaryExpr":
            a = self.expresion(nodo["left"])
            b = self.expresion(nodo["right"])
            t = self.temporal()
            self.emitir(Instr("bin", dest=t, a=a, b=b, operador=nodo["operator"], linea=nodo["line"]))
            return t
        raise ValueError(f"Nodo de expresión inesperado: {tipo}")


def generar_tac(ast: dict[str, Any]) -> dict[str, Any]:
    generador = GeneradorTAC()
    instrucciones = generador.programa(ast)
    return {
        "instrucciones": instrucciones,
        "temporales": generador.temporales,
        "etiquetas": generador.etiquetas,
    }
