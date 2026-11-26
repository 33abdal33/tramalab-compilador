"""Utilidades compartidas por la API Flask y la versión estática (Pyodide)."""
from __future__ import annotations

# Límites de la respuesta JSON (Vercel admite respuestas de hasta 4.5 MB).
MAX_TOKENS_API = 2000
MAX_TAC_API = 2000
MAX_SENTENCIAS_AST_API = 400
MAX_SIMBOLOS_API = 2000
MAX_DIAGNOSTICOS_API = 500
MAX_CODIGO_API = 120_000


def recortar_para_api(r: dict) -> dict:
    """Limita el tamaño de la respuesta en programas muy grandes, indicando qué se recortó."""
    recortes = []
    r.pop("codigo", None)  # el cliente ya tiene el código fuente
    r["intermedio"].pop("listado", None)
    r["optimizacion"].pop("listado", None)
    if len(r["lexico"]["tokens"]) > MAX_TOKENS_API:
        r["lexico"]["tokens"] = r["lexico"]["tokens"][:MAX_TOKENS_API]
        recortes.append(f"tokens (se envían {MAX_TOKENS_API})")
    for clave in ("intermedio", "optimizacion"):
        if len(r[clave]["tac"]) > MAX_TAC_API:
            r[clave]["tac"] = r[clave]["tac"][:MAX_TAC_API]
            recortes.append(f"TAC de la fase {'4' if clave == 'intermedio' else '5'} (se envían {MAX_TAC_API} instrucciones)")
    if len(r["semantico"]["simbolos"]) > MAX_SIMBOLOS_API:
        r["semantico"]["simbolos"] = r["semantico"]["simbolos"][:MAX_SIMBOLOS_API]
        recortes.append(f"tabla de símbolos (se envían {MAX_SIMBOLOS_API})")
    for lista in ("errores", "advertencias"):
        if len(r[lista]) > MAX_DIAGNOSTICOS_API:
            r[lista] = r[lista][:MAX_DIAGNOSTICOS_API]
            recortes.append(f"{lista} (se envían {MAX_DIAGNOSTICOS_API})")
    r["semantico"]["errores"] = r["semantico"]["errores"][:MAX_DIAGNOSTICOS_API]
    r["semantico"]["advertencias"] = r["semantico"]["advertencias"][:MAX_DIAGNOSTICOS_API]
    r["lexico"]["errores"] = r["lexico"]["errores"][:MAX_DIAGNOSTICOS_API]
    r["sintactico"]["errores"] = r["sintactico"]["errores"][:MAX_DIAGNOSTICOS_API]
    cuerpo = r["sintactico"]["ast"]["body"]
    if len(cuerpo) > MAX_SENTENCIAS_AST_API:
        r["sintactico"]["ast"]["body"] = cuerpo[:MAX_SENTENCIAS_AST_API]
        recortes.append(f"AST (se envían {MAX_SENTENCIAS_AST_API} sentencias de nivel superior)")
    for variante in (r["destino"], r["destino"].get("sin_optimizar") or {}):
        for lenguaje in ("python", "javascript"):
            if len(variante.get(lenguaje, "")) > MAX_CODIGO_API:
                variante[lenguaje] = variante[lenguaje][:MAX_CODIGO_API] + "\n# … código truncado en la vista web …\n"
                if "código destino" not in recortes:
                    recortes.append("código destino")
    r["recortado"] = recortes
    return r
