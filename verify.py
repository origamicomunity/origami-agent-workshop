"""Verificador independiente (preparado).

Recalcula la respuesta correcta desde el catálogo. No consulta a ningún modelo
y no importa tools.py, agent.py ni provider.py.
"""
import json


def expected(catalog, personas, presupuesto, modalidad="virtual", nivel="inicial"):
    """Todos los talleres que cumplen las condiciones, del total menor al mayor."""
    candidatos = []
    for taller in catalog:
        if taller["modalidad"] != modalidad or taller["nivel"] != nivel:
            continue
        if taller["cupos"] < personas:
            continue
        total = taller["precio_mxn"] * personas
        if total <= presupuesto:
            candidatos.append(
                {"id": taller["id"], "precio_mxn": taller["precio_mxn"], "personas": personas, "total": total}
            )
    candidatos.sort(key=lambda c: (c["total"], c["id"]))
    return {"candidatos": candidatos, "sin_opcion": not candidatos}


def leer_respuesta_final(texto):
    """Lee {"id": ..., "total": ...} o {"id": null, "total": null, "motivo": "sin_opcion"}."""
    vacio = {"id": None, "total": None, "motivo": None}
    if not isinstance(texto, str) or not texto.strip():
        return dict(vacio, formato="texto_libre")
    limpio = texto.strip()
    try:
        datos = json.loads(limpio)
    except ValueError:
        return dict(vacio, formato="json_invalido" if limpio.startswith("{") else "texto_libre")
    if not isinstance(datos, dict) or not set(datos) <= {"id", "total", "motivo"} or "id" not in datos:
        return dict(vacio, formato="json_invalido")
    id_ = datos.get("id")
    total = datos.get("total")
    if id_ is not None and not isinstance(id_, str):
        return dict(vacio, formato="json_invalido")
    if total is not None and (isinstance(total, bool) or not isinstance(total, int)):
        return dict(vacio, formato="json_invalido")
    return {"formato": "json", "id": id_, "total": total, "motivo": datos.get("motivo")}


def _respaldo(traza, id_, total):
    """¿Hubo una cotización ejecutada con ese ID y ese total?"""
    for paso in traza or []:
        resultado = paso.get("resultado") or {}
        if paso.get("nombre") == "cotizar" and paso.get("ok") and resultado.get("id") == id_ and resultado.get("total") == total:
            return True
    return False


def comparar(texto_final, catalog, personas, presupuesto, modalidad="virtual", nivel="inicial", traza=None):
    """Compara la respuesta final con el cálculo independiente.

    Veredictos: coincide · contradice · sin_respaldo · requiere_revision.
    """
    esperado = expected(catalog, personas, presupuesto, modalidad, nivel)
    leida = leer_respuesta_final(texto_final)
    ids_validos = [c["id"] for c in esperado["candidatos"]]
    texto_esperado = ", ".join(
        "{} ({} MXN)".format(c["id"], c["total"]) for c in esperado["candidatos"]
    ) or "ninguna opción"
    comprobaciones = []

    def anotar(nombre, esperado_txt, obtenido_txt, ok):
        comprobaciones.append({"nombre": nombre, "esperado": esperado_txt, "obtenido": obtenido_txt, "ok": ok})
        return ok

    def resultado(veredicto):
        return {"veredicto": veredicto, "comprobaciones": comprobaciones, "esperado": esperado, "obtenido": leida}

    if not anotar("Formato", "JSON {id, total}", leida["formato"], leida["formato"] == "json"):
        return resultado("requiere_revision")

    if leida["id"] is None:
        ok = anotar("Resultado esperado", texto_esperado, "ninguna opción", esperado["sin_opcion"])
        return resultado("coincide" if ok else "contradice")

    taller = next((t for t in catalog if t["id"] == leida["id"]), None)
    if not anotar("ID existe", "un ID del catálogo", leida["id"], taller is not None):
        return resultado("contradice")

    total_calculado = taller["precio_mxn"] * personas
    oks = [
        anotar("Modalidad y nivel", "{}, {}".format(modalidad, nivel),
               "{}, {}".format(taller["modalidad"], taller["nivel"]),
               taller["modalidad"] == modalidad and taller["nivel"] == nivel),
        anotar("Disponibilidad", "al menos {} cupos".format(personas),
               "{} cupos".format(taller["cupos"]), taller["cupos"] >= personas),
        anotar("Total (precio × personas)",
               "{} × {} = {}".format(taller["precio_mxn"], personas, total_calculado),
               leida["total"], leida["total"] == total_calculado),
        anotar("Presupuesto", "hasta {} MXN".format(presupuesto), total_calculado, total_calculado <= presupuesto),
        anotar("Resultado esperado", texto_esperado, leida["id"], leida["id"] in ids_validos),
    ]
    if not all(oks):
        return resultado("contradice")
    respaldada = _respaldo(traza, leida["id"], leida["total"])
    if not anotar("Respaldo en la traza", "cotizar({}) = {}".format(leida["id"], leida["total"]),
                  "encontrado" if respaldada else "no encontrado", respaldada):
        return resultado("sin_respaldo")
    return resultado("coincide")
