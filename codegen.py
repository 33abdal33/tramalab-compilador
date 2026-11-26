"""Fase 6 · Generación de código destino (Python y JavaScript).

Traduce el TAC optimizado a código fuente legible y ejecutable:

1. **Reconstrucción estructurada**: el patrón ``IF_FALSE … GOTO / GOTO / etiqueta``
   se convierte de nuevo en ``if / else`` (``elif`` / ``else if`` cuando procede).
2. **Selección de expresiones**: los temporales que se usan una sola vez se
   reabsorben en la expresión que los consume (``t1 = a + 300; x = t1`` →
   ``x = a + 300``) respetando la precedencia de operadores.
3. **Runtime**: se generan solo las funciones de los comandos usados, a partir
   de ``config/lenguaje.json`` (mensajes y reglas de verificación en ejecución).
"""
from __future__ import annotations
import json
from collections import Counter
from typing import Any

from .ir_generator import Const, Instr, es_temporal
from .lenguaje import LENGUAJE, Lenguaje

PREC = {"==": 1, "!=": 1, "<": 1, ">": 1, "<=": 1, ">=": 1, "+": 2, "-": 2, "*": 3, "/": 3}
NEGACION = {"==": "!=", "!=": "==", "<": ">=", ">=": "<", ">": "<=", "<=": ">"}


class CodigoNoEstructurable(ValueError):
    pass


# --------------------------------------------------------------------------
# Reconstrucción de estructuras de control a partir del TAC
# --------------------------------------------------------------------------

def estructurar(codigo: list[Instr]) -> list[tuple]:
    indice = {ins.etiqueta: i for i, ins in enumerate(codigo) if ins.op == "label"}

    def region(i: int, fin: int) -> list[tuple]:
        nodos: list[tuple] = []
        while i < fin:
            ins = codigo[i]
            if ins.op == "label":
                i += 1
                continue
            if ins.op == "goto":
                destino = indice[ins.etiqueta]
                if destino <= i:
                    raise CodigoNoEstructurable("Salto hacia atrás no soportado.")
                i = destino
                continue
            if ins.op == "if_false":
                j = indice[ins.etiqueta]
                if not i < j <= fin:
                    raise CodigoNoEstructurable(f"Salto fuera de la región en {ins.texto()}.")
                previa = codigo[j - 1]
                if j - 1 > i and previa.op == "goto" and j < indice[previa.etiqueta] <= fin:
                    k = indice[previa.etiqueta]
                    nodos.append(("if", ins.a, region(i + 1, j - 1), region(j + 1, k), ins.linea))
                    i = k + 1
                else:
                    nodos.append(("if", ins.a, region(i + 1, j), None, ins.linea))
                    i = j + 1
                continue
            nodos.append(("ins", ins))
            i += 1
        return nodos

    return region(0, len(codigo))


# --------------------------------------------------------------------------
# Emisores por lenguaje
# --------------------------------------------------------------------------

class _Emisor:
    lenguaje = ""
    sangria = "    "

    def __init__(self, codigo: list[Instr], lang: Lenguaje):
        self.lang = lang
        self.codigo = codigo
        self.usos = Counter(u for ins in codigo for u in ins.usos())
        self.lineas: list[str] = []
        self.temporales_materializados: list[str] = []
        self.variables: list[str] = []
        for ins in codigo:
            if ins.definicion() and not es_temporal(ins.dest) and ins.dest not in self.variables:
                self.variables.append(ins.dest)

    # ---- valores
    def literal(self, valor) -> str:
        raise NotImplementedError

    def operador(self, op: str) -> str:
        return op

    def funcion(self, comando: str) -> str:
        raise NotImplementedError

    def operando(self, x, pendientes: dict) -> tuple[str, int]:
        if isinstance(x, Const):
            texto = self.literal(x.valor)
            negativo = isinstance(x.valor, (int, float)) and not isinstance(x.valor, bool) and x.valor < 0
            return texto, 4 if negativo else 9
        if x in pendientes:
            return pendientes.pop(x)
        return x, 9

    def binaria(self, ins: Instr, pendientes: dict) -> tuple[str, int, tuple]:
        izq, pi = self.operando(ins.a, pendientes)
        der, pd = self.operando(ins.b, pendientes)
        p = PREC[ins.operador]
        izq_t = f"({izq})" if pi < p else izq
        der_t = f"({der})" if pd <= p else der
        return f"{izq_t} {self.operador(ins.operador)} {der_t}", p, (izq_t, ins.operador, der_t)

    # ---- sentencias
    def emitir(self, nodos: list[tuple], nivel: int) -> None:
        pendientes: dict[str, tuple[str, int]] = {}
        relacionales: dict[str, tuple] = {}
        parametros: list[str] = []
        inicio = len(self.lineas)
        for nodo in nodos:
            if nodo[0] == "if":
                self.emitir_if(nodo, nivel, pendientes, relacionales)
                continue
            ins: Instr = nodo[1]
            if ins.op in ("bin", "un", "copy"):
                texto, prec = self.expresion(ins, pendientes, relacionales)
                if self.reabsorbible(ins):
                    pendientes[ins.dest] = (texto, prec)
                    continue
                if es_temporal(ins.dest) and ins.dest not in self.temporales_materializados:
                    self.temporales_materializados.append(ins.dest)
                self.asignar(ins.dest, texto, nivel)
            elif ins.op == "param":
                parametros.append(self.operando(ins.a, pendientes)[0])
            elif ins.op == "call":
                argumentos = parametros[-ins.nargs:] if ins.nargs else []
                del parametros[len(parametros) - ins.nargs:]
                self.llamar(ins.comando, argumentos, nivel)
        if len(self.lineas) == inicio:
            self.vacio(nivel)

    def expresion(self, ins: Instr, pendientes: dict, relacionales: dict) -> tuple[str, int]:
        if ins.op == "bin":
            texto, prec, partes = self.binaria(ins, pendientes)
            if ins.operador in NEGACION:
                relacionales[ins.dest] = partes
            return texto, prec
        if ins.op == "un":
            interior, p = self.operando(ins.a, pendientes)
            # "--x" sería el operador de decremento en JavaScript: se protege con paréntesis.
            return f"-{interior if p >= 4 and not interior.startswith('-') else '(' + interior + ')'}", 4
        return self.operando(ins.a, pendientes)

    def reabsorbible(self, ins: Instr) -> bool:
        return es_temporal(ins.dest) and self.usos[ins.dest] == 1

    def condicion(self, operando, pendientes, relacionales, negar=False) -> str:
        if negar and isinstance(operando, str) and operando in relacionales and operando in pendientes:
            pendientes.pop(operando)
            izq, op, der = relacionales[operando]
            return f"{izq} {self.operador(NEGACION[op])} {der}"
        texto, _ = self.operando(operando, pendientes)
        return self.negar(texto) if negar else texto

    def emitir_if(self, nodo, nivel, pendientes, relacionales, es_elif=False) -> None:
        _, cond, entonces, sino, _linea = nodo
        if not entonces and sino:
            entonces, sino = sino, None
            texto = self.condicion(cond, pendientes, relacionales, negar=True)
        else:
            texto = self.condicion(cond, pendientes, relacionales)
        self.abrir_if(texto, nivel, es_elif)
        self.emitir(entonces, nivel + 1)
        if sino:
            # SINO que solo contiene otro SI (más el cálculo de su condición) → elif / else if.
            previos = sino[:-1]
            if sino[-1][0] == "if" and all(n[0] == "ins" and n[1].op in ("bin", "un", "copy")
                                           and self.reabsorbible(n[1]) for n in previos):
                pend, rel = {}, {}
                for _, ins in previos:
                    pend[ins.dest] = self.expresion(ins, pend, rel)
                self.emitir_if(sino[-1], nivel, pend, rel, es_elif=True)
                return
            self.abrir_else(nivel)
            self.emitir(sino, nivel + 1)
        self.cerrar_if(nivel)

    def linea(self, texto: str, nivel: int) -> None:
        self.lineas.append(self.sangria * nivel + texto)

    def comandos_usados(self) -> list[str]:
        vistos = []
        for ins in self.codigo:
            if ins.op == "call" and ins.comando not in vistos:
                vistos.append(ins.comando)
        return vistos


class EmisorPython(_Emisor):
    lenguaje = "python"

    def literal(self, valor) -> str:
        if isinstance(valor, bool):
            return "True" if valor else "False"
        if isinstance(valor, str):
            return json.dumps(valor, ensure_ascii=False)
        return repr(valor)

    def funcion(self, comando: str) -> str:
        return comando.lower()

    def negar(self, texto: str) -> str:
        return f"not ({texto})"

    def asignar(self, destino, texto, nivel):
        self.linea(f"{destino} = {texto}", nivel)

    def llamar(self, comando, argumentos, nivel):
        self.linea(f"{self.funcion(comando)}({', '.join(argumentos)})", nivel)

    def vacio(self, nivel):
        self.linea("pass", nivel)

    def abrir_if(self, texto, nivel, es_elif):
        self.linea(f"{'elif' if es_elif else 'if'} {texto}:", nivel)

    def abrir_else(self, nivel):
        self.linea("else:", nivel)

    def cerrar_if(self, nivel):
        pass

    def runtime(self) -> list[str]:
        r = [
            "# ── Runtime de TramaDSL (generado desde config/lenguaje.json) ──",
            '_estado = {"turno": None}',
        ]
        usados = self.comandos_usados()
        cfgs = [self.lang.comandos[c] for c in usados]
        if any(c.get("regla") == "turno" for c in cfgs):
            r.append(f"_TURNOS = {json.dumps(sorted(self.lang.turnos_validos), ensure_ascii=False)}")
        if any(c.get("regla") == "patron" for c in cfgs):
            r.insert(0, "import re")
        r += [
            "",
            "",
            "def _fmt(valor):",
            '    """Formatea números igual que JavaScript (Number.prototype.toString)."""',
            "    if isinstance(valor, bool):",
            '        return "VERDADERO" if valor else "FALSO"',
            "    if isinstance(valor, int) and abs(valor) < 2 ** 53:",
            "        return str(valor)",
            "    if not isinstance(valor, (int, float)):",
            "        return str(valor)",
            "    valor = float(valor)",
            "    if valor != valor:",
            '        return "NaN"',
            '    if valor in (float("inf"), float("-inf")):',
            '        return "Infinity" if valor > 0 else "-Infinity"',
            "    if valor == 0:",
            '        return "0"',
            '    signo = "-" if valor < 0 else ""',
            '    mantisa, _, exp = repr(abs(valor)).partition("e")',
            '    entera, _, frac = mantisa.partition(".")',
            "    cifras = entera + frac",
            '    d = cifras.lstrip("0").rstrip("0")',
            '    n = len(entera) - (len(cifras) - len(cifras.lstrip("0"))) + int(exp or 0)',
            "    k = len(d)",
            "    if k <= n <= 21:",
            '        return signo + d + "0" * (n - k)',
            "    if 0 < n <= 21:",
            '        return signo + d[:n] + "." + d[n:]',
            "    if -6 < n <= 0:",
            '        return signo + "0." + "0" * (-n) + d',
            '    e = f"e{n - 1:+d}"',
            '    return signo + (d + e if k == 1 else d[0] + "." + d[1:] + e)',
            "",
            "",
            "def _mensaje(plantilla, valor):",
            '    print(plantilla.replace("{valor}", _fmt(valor)))',
        ]
        for nombre in usados:
            cfg = self.lang.comandos[nombre]
            cuerpo = []
            if cfg.get("requiere_turno"):
                cuerpo += ['if _estado["turno"] is None:',
                           f'    raise RuntimeError({json.dumps(nombre + " requiere un turno activo (INICIAR_TURNO)", ensure_ascii=False)})']
            if cfg.get("regla") == "turno":
                cuerpo += ["if str(valor).upper() not in _TURNOS:",
                           f'    raise ValueError({json.dumps(nombre + ": turno inválido ", ensure_ascii=False)} + _fmt(valor))']
            elif cfg.get("regla") == "no_negativo":
                cuerpo += ["if valor < 0:",
                           f'    raise ValueError({json.dumps(nombre + ": no admite valores negativos ", ensure_ascii=False)} + _fmt(valor))']
            elif cfg.get("regla") == "patron":
                cuerpo += [f"if not re.fullmatch({json.dumps(cfg['patron'])}, str(valor)):",
                           f'    raise ValueError({json.dumps(nombre + ": valor fuera de patrón ", ensure_ascii=False)} + _fmt(valor))']
            if cfg.get("inicia_turno"):
                cuerpo.append('_estado["turno"] = valor')
            cuerpo.append(f"_mensaje({json.dumps(cfg.get('mensaje', nombre + ': {valor}'), ensure_ascii=False)}, valor)")
            r += ["", "", f"def {self.funcion(nombre)}(valor):",
                  f'    """{cfg.get("descripcion", nombre)}"""'] + ["    " + c for c in cuerpo]
        return r

    def programa(self, nodos) -> str:
        self.emitir(nodos, 1)
        cuerpo = self.lineas
        runtime = self.runtime()
        importaciones = [linea for linea in runtime if linea.startswith("import ")]
        runtime = [linea for linea in runtime if not linea.startswith("import ")]
        return "\n".join([
            '"""Programa generado por TramaLab · TramaDSL 2.0 → Python 3."""',
            *importaciones,
            "",
            "",
            "# ── Programa compilado ──",
            "def main():",
            *cuerpo,
            "",
            "",
            *runtime,
            "",
            "",
            'if __name__ == "__main__":',
            "    main()",
            "",
        ])


class EmisorJavaScript(_Emisor):
    lenguaje = "javascript"
    sangria = "  "

    def literal(self, valor) -> str:
        if isinstance(valor, bool):
            return "true" if valor else "false"
        if isinstance(valor, str):
            return json.dumps(valor, ensure_ascii=False)
        return repr(valor)

    def operador(self, op: str) -> str:
        return {"==": "===", "!=": "!=="}.get(op, op)

    def funcion(self, comando: str) -> str:
        partes = comando.lower().split("_")
        return partes[0] + "".join(p.capitalize() for p in partes[1:])

    def negar(self, texto: str) -> str:
        return f"!({texto})"

    def asignar(self, destino, texto, nivel):
        self.linea(f"{destino} = {texto};", nivel)

    def llamar(self, comando, argumentos, nivel):
        self.linea(f"{self.funcion(comando)}({', '.join(argumentos)});", nivel)

    def vacio(self, nivel):
        self.linea("// (sin instrucciones)", nivel)

    def abrir_if(self, texto, nivel, es_elif):
        self.linea(f"{'} else if' if es_elif else 'if'} ({texto}) {{", nivel)

    def abrir_else(self, nivel):
        self.linea("} else {", nivel)

    def cerrar_if(self, nivel):
        self.linea("}", nivel)

    def runtime(self) -> list[str]:
        usados = self.comandos_usados()
        cfgs = [self.lang.comandos[c] for c in usados]
        r = [
            '"use strict";',
            "// ── Runtime de TramaDSL (generado desde config/lenguaje.json) ──",
            "const _estado = { turno: null };",
        ]
        if any(c.get("regla") == "turno" for c in cfgs):
            r.append(f"const _TURNOS = {json.dumps(sorted(self.lang.turnos_validos), ensure_ascii=False)};")
        r += [
            "",
            "function _fmt(valor) {",
            '  if (typeof valor === "boolean") return valor ? "VERDADERO" : "FALSO";',
            "  return String(valor);",
            "}",
            "",
            "function _mensaje(plantilla, valor) {",
            '  console.log(plantilla.split("{valor}").join(_fmt(valor)));',
            "}",
        ]
        for nombre in usados:
            cfg = self.lang.comandos[nombre]
            cuerpo = []
            if cfg.get("requiere_turno"):
                cuerpo.append(f'if (_estado.turno === null) throw new Error({json.dumps(nombre + " requiere un turno activo (INICIAR_TURNO)", ensure_ascii=False)});')
            if cfg.get("regla") == "turno":
                cuerpo.append(f'if (!_TURNOS.includes(String(valor).toUpperCase())) throw new Error({json.dumps(nombre + ": turno inválido ", ensure_ascii=False)} + _fmt(valor));')
            elif cfg.get("regla") == "no_negativo":
                cuerpo.append(f'if (valor < 0) throw new Error({json.dumps(nombre + ": no admite valores negativos ", ensure_ascii=False)} + _fmt(valor));')
            elif cfg.get("regla") == "patron":
                patron = json.dumps("^(?:" + cfg["patron"] + ")$")
                cuerpo.append(f'if (!new RegExp({patron}, "u").test(String(valor))) throw new Error({json.dumps(nombre + ": valor fuera de patrón ", ensure_ascii=False)} + _fmt(valor));')
            if cfg.get("inicia_turno"):
                cuerpo.append("_estado.turno = valor;")
            cuerpo.append(f"_mensaje({json.dumps(cfg.get('mensaje', nombre + ': {valor}'), ensure_ascii=False)}, valor);")
            r += ["", f"/** {cfg.get('descripcion', nombre)} */", f"function {self.funcion(nombre)}(valor) {{"] \
                + ["  " + c for c in cuerpo] + ["}"]
        return r

    def programa(self, nodos) -> str:
        self.emitir(nodos, 1)
        declaradas = self.variables + self.temporales_materializados
        cuerpo = ([f"  let {', '.join(declaradas)};"] if declaradas else []) + self.lineas
        runtime = self.runtime()
        return "\n".join([
            "// Programa generado por TramaLab · TramaDSL 2.0 → JavaScript (ES2015+)",
            runtime[0],  # "use strict";
            "",
            "// ── Programa compilado ──",
            "function main() {",
            *cuerpo,
            "}",
            "",
            *runtime[1:],
            "",
            "main();",
            "",
        ])


def generar_codigo(codigo: list[Instr], lenguaje: Lenguaje | None = None) -> dict[str, Any]:
    lang = lenguaje or LENGUAJE
    nodos = estructurar(codigo)
    python = EmisorPython(codigo, lang).programa(nodos)
    javascript = EmisorJavaScript(codigo, lang).programa(nodos)
    return {
        "python": python,
        "javascript": javascript,
        "lineas_python": python.count("\n"),
        "lineas_javascript": javascript.count("\n"),
    }
