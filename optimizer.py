"""Fase 5 · Optimización de código intermedio.

Aplica pasadas clásicas sobre el TAC hasta alcanzar un punto fijo:

1. **Propagación de constantes y copias + plegado de constantes** (local a cada
   bloque básico): ``t1 = 150 * 2`` → ``t1 = 300``; las variables cuyo valor
   se conoce se sustituyen por la constante. Incluye simplificaciones
   algebraicas (``x + 0``, ``x * 1``, ``x * 0``…) y saltos con condición constante.
2. **Eliminación de temporales**: ``t2 = a + b`` seguido de ``x = t2`` → ``x = a + b``.
3. **Código inalcanzable y saltos redundantes**: se borra lo que sigue a un
   ``GOTO``, los saltos a la instrucción siguiente y las etiquetas sin uso.
4. **Eliminación de código muerto** mediante análisis de variables vivas sobre
   el grafo de flujo: se borran asignaciones cuyo valor nunca se lee.
"""
from __future__ import annotations
from collections import Counter
from typing import Any

from .ast_utils import aplicar_operador
from .ir_generator import Const, Instr, es_temporal, serializar

MAX_REGISTRO = 300
MAX_ITERACIONES = 25

PASADA_CONSTANTES = "Propagación y plegado de constantes"
PASADA_ALGEBRA = "Simplificación algebraica"
PASADA_SALTOS = "Salto con condición constante"
PASADA_TEMPORALES = "Eliminación de temporales"
PASADA_INALCANZABLE = "Código inalcanzable"
PASADA_ETIQUETAS = "Saltos y etiquetas redundantes"
PASADA_MUERTO = "Eliminación de código muerto"
PASADA_REDUNDANTE = "Asignación redundante"


class Optimizador:
    def __init__(self, instrucciones: list[Instr]):
        self.codigo = [ins.copia() for ins in instrucciones]
        self.registro: list[dict[str, Any]] = []
        self.conteo: Counter[str] = Counter()

    def anotar(self, pasada: str, antes: Instr | None, despues: Instr | None, detalle: str = "") -> None:
        self.conteo[pasada] += 1
        if len(self.registro) < MAX_REGISTRO:
            self.registro.append({
                "pasada": pasada,
                "antes": antes.texto() if antes else "",
                "despues": despues.texto() if despues else "(eliminada)",
                "detalle": detalle,
                "linea": (antes or despues).linea if (antes or despues) else None,
            })

    # ------------------------------------------------------------------ 1
    def propagar_y_plegar(self) -> bool:
        cambio = False
        salida: list[Instr] = []
        entorno: dict[str, Any] = {}

        def sustituir(x):
            return entorno.get(x, x) if isinstance(x, str) else x

        for ins in self.codigo:
            if ins.op == "label":
                entorno.clear()
                salida.append(ins)
                continue

            nueva = ins
            if ins.a is not None or ins.b is not None:
                a, b = sustituir(ins.a), sustituir(ins.b)
                if a != ins.a or b != ins.b:
                    nueva = ins.copia(a=a, b=b)

            pasada = PASADA_CONSTANTES
            if nueva.op == "bin":
                plegada = self._plegar(nueva)
                if plegada is not None:
                    pasada, nueva = plegada
            elif nueva.op == "un" and isinstance(nueva.a, Const) and isinstance(nueva.a.valor, (int, float)):
                nueva = nueva.copia(op="copy", a=Const(-nueva.a.valor), operador=None)
            elif nueva.op == "if_false" and isinstance(nueva.a, Const):
                cambio = True
                if nueva.a.valor:
                    self.anotar(PASADA_SALTOS, ins, None, "La condición siempre es verdadera: el salto nunca ocurre.")
                    continue
                destino = nueva.copia(op="goto", a=None)
                self.anotar(PASADA_SALTOS, ins, destino, "La condición siempre es falsa: el salto es incondicional.")
                salida.append(destino)
                continue

            if nueva.op == "copy" and nueva.a == nueva.dest:
                self.anotar(PASADA_REDUNDANTE, ins, None, "Copia de una variable sobre sí misma.")
                cambio = True
                continue

            if nueva is not ins:
                cambio = True
                self.anotar(pasada, ins, nueva)

            destino = nueva.definicion()
            if destino is not None:
                for clave in [k for k, v in entorno.items() if v == destino]:
                    del entorno[clave]
                entorno.pop(destino, None)
                if nueva.op == "copy" and nueva.a != destino:
                    entorno[destino] = nueva.a
            salida.append(nueva)

        self.codigo = salida
        return cambio

    @staticmethod
    def _plegar(ins: Instr):
        a, b, op = ins.a, ins.b, ins.operador
        if isinstance(a, Const) and isinstance(b, Const):
            valor = aplicar_operador(op, a.valor, b.valor)
            if valor is not None:
                return PASADA_CONSTANTES, ins.copia(op="copy", a=Const(valor), b=None, operador=None)
            return None

        def es(x, n):
            return isinstance(x, Const) and not isinstance(x.valor, (bool, str)) and x.valor == n

        resultado = None
        if op == "+" and es(b, 0) or op == "-" and es(b, 0) or op in ("*", "/") and es(b, 1):
            resultado = a
        elif op == "+" and es(a, 0) or op == "*" and es(a, 1):
            resultado = b
        elif op == "*" and (es(a, 0) or es(b, 0)):
            resultado = Const(0)
        if resultado is None:
            return None
        return PASADA_ALGEBRA, ins.copia(op="copy", a=resultado, b=None, operador=None)

    # ------------------------------------------------------------------ 2
    def eliminar_temporales(self) -> bool:
        usos = Counter(u for ins in self.codigo for u in ins.usos())
        salida: list[Instr] = []
        cambio = False
        i = 0
        codigo = self.codigo
        while i < len(codigo):
            ins = codigo[i]
            sig = codigo[i + 1] if i + 1 < len(codigo) else None
            if (ins.op in ("bin", "un", "copy") and es_temporal(ins.dest) and sig is not None
                    and sig.op == "copy" and sig.a == ins.dest and usos[ins.dest] == 1):
                fusion = ins.copia(dest=sig.dest, linea=sig.linea)
                self.anotar(PASADA_TEMPORALES, sig, fusion, f"El temporal {ins.dest} se usaba una sola vez.")
                salida.append(fusion)
                cambio = True
                i += 2
                continue
            salida.append(ins)
            i += 1
        self.codigo = salida
        return cambio

    # ------------------------------------------------------------------ 3
    def limpiar_flujo(self) -> bool:
        cambio = False
        # (a) Código inalcanzable tras un GOTO, hasta la siguiente etiqueta.
        salida: list[Instr] = []
        inalcanzable = False
        for ins in self.codigo:
            if ins.op == "label":
                inalcanzable = False
            elif inalcanzable:
                self.anotar(PASADA_INALCANZABLE, ins, None, "Ninguna ruta de ejecución llega a esta instrucción.")
                cambio = True
                continue
            salida.append(ins)
            if ins.op == "goto":
                inalcanzable = True
        # (b) Saltos cuyo destino es la instrucción siguiente (solo hay etiquetas en medio).
        codigo = salida
        salida = []
        for i, ins in enumerate(codigo):
            if ins.op in ("goto", "if_false"):
                j = i + 1
                while j < len(codigo) and codigo[j].op == "label":
                    if codigo[j].etiqueta == ins.etiqueta:
                        break
                    j += 1
                if j < len(codigo) and codigo[j].op == "label" and codigo[j].etiqueta == ins.etiqueta:
                    self.anotar(PASADA_ETIQUETAS, ins, None, "El salto lleva a la instrucción siguiente.")
                    cambio = True
                    continue
            salida.append(ins)
        # (c) Etiquetas que ningún salto referencia.
        referenciadas = {ins.etiqueta for ins in salida if ins.op in ("goto", "if_false")}
        codigo, salida = salida, []
        for ins in codigo:
            if ins.op == "label" and ins.etiqueta not in referenciadas:
                self.anotar(PASADA_ETIQUETAS, ins, None, "Etiqueta sin referencias.")
                cambio = True
                continue
            salida.append(ins)
        self.codigo = salida
        return cambio

    # ------------------------------------------------------------------ 4
    def eliminar_codigo_muerto(self) -> bool:
        codigo = self.codigo
        if not codigo:
            return False
        # Bloques básicos: líderes = primera instrucción, etiquetas y lo que sigue a un salto.
        lideres = {0}
        for i, ins in enumerate(codigo):
            if ins.op == "label":
                lideres.add(i)
            if ins.op in ("goto", "if_false") and i + 1 < len(codigo):
                lideres.add(i + 1)
        inicios = sorted(lideres)
        bloques = [(inicio, inicios[k + 1] if k + 1 < len(inicios) else len(codigo)) for k, inicio in enumerate(inicios)]
        bloque_de_etiqueta = {codigo[ini].etiqueta: k for k, (ini, _) in enumerate(bloques) if codigo[ini].op == "label"}

        sucesores: list[list[int]] = []
        uso: list[set[str]] = []
        defin: list[set[str]] = []
        for k, (ini, fin) in enumerate(bloques):
            ultima = codigo[fin - 1]
            suc = []
            if ultima.op == "goto":
                suc.append(bloque_de_etiqueta[ultima.etiqueta])
            else:
                if k + 1 < len(bloques):
                    suc.append(k + 1)
                if ultima.op == "if_false":
                    suc.append(bloque_de_etiqueta[ultima.etiqueta])
            sucesores.append(suc)
            u, d = set(), set()
            for ins in codigo[ini:fin]:
                u.update(x for x in ins.usos() if x not in d)
                destino = ins.definicion()
                if destino:
                    d.add(destino)
            uso.append(u)
            defin.append(d)

        vivas_entrada = [set() for _ in bloques]
        vivas_salida = [set() for _ in bloques]
        cambio_flujo = True
        while cambio_flujo:
            cambio_flujo = False
            for k in reversed(range(len(bloques))):
                salida = set().union(*(vivas_entrada[s] for s in sucesores[k])) if sucesores[k] else set()
                entrada = uso[k] | (salida - defin[k])
                if salida != vivas_salida[k] or entrada != vivas_entrada[k]:
                    vivas_salida[k], vivas_entrada[k] = salida, entrada
                    cambio_flujo = True

        eliminar: set[int] = set()
        for k, (ini, fin) in enumerate(bloques):
            vivas = set(vivas_salida[k])
            for i in range(fin - 1, ini - 1, -1):
                ins = codigo[i]
                destino = ins.definicion()
                if destino is not None and destino not in vivas:
                    eliminar.add(i)
                    continue
                if destino is not None:
                    vivas.discard(destino)
                vivas.update(ins.usos())
        if not eliminar:
            return False
        for i in sorted(eliminar):
            self.anotar(PASADA_MUERTO, codigo[i], None, f"El valor de '{codigo[i].dest}' nunca se lee después.")
        self.codigo = [ins for i, ins in enumerate(codigo) if i not in eliminar]
        return True

    # ------------------------------------------------------------------
    def optimizar(self) -> list[Instr]:
        for _ in range(MAX_ITERACIONES):
            cambio = False
            cambio |= self.propagar_y_plegar()
            cambio |= self.eliminar_temporales()
            cambio |= self.limpiar_flujo()
            cambio |= self.eliminar_codigo_muerto()
            if not cambio:
                break
        return self.codigo


def _estadisticas(codigo: list[Instr]) -> dict[str, int]:
    temporales = {x for ins in codigo for x in ([ins.dest] + ins.usos()) if es_temporal(x)}
    return {
        "instrucciones": len(codigo),
        "temporales": len(temporales),
        "saltos": sum(ins.op in ("goto", "if_false") for ins in codigo),
        "etiquetas": sum(ins.op == "label" for ins in codigo),
        "operaciones": sum(ins.op in ("bin", "un") for ins in codigo),
    }


def optimizar_tac(instrucciones: list[Instr]) -> dict[str, Any]:
    optimizador = Optimizador(instrucciones)
    optimizado = optimizador.optimizar()
    antes, despues = _estadisticas(instrucciones), _estadisticas(optimizado)
    reduccion = 0.0 if not antes["instrucciones"] else round(
        100 * (antes["instrucciones"] - despues["instrucciones"]) / antes["instrucciones"], 1)
    return {
        "instrucciones": optimizado,
        "tac": serializar(optimizado),
        "cambios": optimizador.registro,
        "cambios_por_pasada": dict(optimizador.conteo),
        "total_cambios": sum(optimizador.conteo.values()),
        "estadisticas": {"antes": antes, "despues": despues, "reduccion_porcentaje": reduccion},
    }
