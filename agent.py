"""El agente: mensajes, dispatcher y ciclo.

Qué se completa en este archivo:
  W02 · agregar_turno: conservar el historial de la conversación.
  W04 · dispatch y mensaje_resultado: ejecutar solo herramientas permitidas y
        devolver el resultado con el mismo ID de la llamada.
  W05 · ciclo: repetir peticiones, con límites, hasta una respuesta final.

Cada parte está entre «# >>> TODO Wxx» y «# <<< TODO Wxx». Lo demás viene
preparado. Si te atrasas, recupera la etapa con python comprobar.py recuperar N.

Ejecuta una etapa con:  python agent.py --step N --mock
"""
import json
import sys

import tools

PREGUNTA_BASE = "¿Qué taller virtual inicial tiene cupo para dos personas y cuesta en total hasta 500 MXN?"
MAX_PETICIONES = 4
MAX_LLAMADAS_POR_RESPUESTA = 2

# Allowlist: las únicas funciones que el programa acepta ejecutar.
HERRAMIENTAS_PERMITIDAS = {
    "buscar_talleres": tools.buscar_talleres,
    "cotizar": tools.cotizar,
}

SISTEMA = (
    "Eres el asistente de un catálogo ficticio de talleres de Origami. Para responder, usa solo los datos "
    "que devuelvan las herramientas buscar_talleres y cotizar; no inventes talleres, precios ni cupos. "
    "No puedes hacer reservas. Cuando tengas la respuesta, contesta solo con un objeto JSON en una línea: "
    '{"id": "<ID del taller>", "total": <total en MXN>}. Si ningún taller cumple todas las condiciones, '
    'contesta {"id": null, "total": null, "motivo": "sin_opcion"}.'
)


def mensaje_sistema():
    return {"role": "system", "content": SISTEMA}


# --- W02 · La conversación -----------------------------------------------------
def agregar_turno(messages, mensaje_asistente, nueva_pregunta):
    """Agrega a la lista la respuesta anterior y la nueva pregunta. Devuelve la lista."""
    # >>> TODO W02: Agrega mensaje_asistente y después {"role": "user", "content": nueva_pregunta} a messages.
    raise NotImplementedError("TODO W02: completa la parte marcada en agregar_turno")
    # <<< TODO W02
    return messages


# --- W04 · El resultado ----------------------------------------------------------
def error(codigo, mensaje, campo=None):
    """Preparado: error estructurado. Dice qué condición no se cumplió."""
    return {"ok": False, "error": {"codigo": codigo, "mensaje": mensaje, "campo": campo}}


def leer_argumentos(name, args):
    """Preparado: convierte la cadena JSON del modelo y revisa los nombres de los argumentos."""
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return None, error("argumentos_json_invalido", "Los argumentos no son JSON válido. No se ejecutó nada.")
    if not isinstance(args, dict):
        return None, error("argumentos_no_objeto", "Los argumentos deben ser un objeto JSON con pares nombre: valor.")
    esperados = tools.PARAMETROS[name]
    for campo in esperados:
        if campo not in args:
            return None, error("argumento_faltante", "Falta el argumento «{}».".format(campo), campo)
    for campo in args:
        if campo not in esperados:
            return None, error("argumento_desconocido", "El argumento «{}» no existe en esta herramienta.".format(campo), campo)
    return args, None


def dispatch(name, args):
    """Ejecuta una herramienta permitida o devuelve un error estructurado. Nunca lanza."""
    # >>> TODO W04: Si name no está en HERRAMIENTAS_PERMITIDAS, devuelve error("herramienta_desconocida", ...) sin ejecutar nada.
    raise NotImplementedError("TODO W04: completa la parte marcada en dispatch")
    # <<< TODO W04
    argumentos, problema = leer_argumentos(name, args)
    if problema:
        return problema
    # >>> TODO W04: Llama a la función permitida con **argumentos. Si lanza tools.ErrorValidacion, devuelve error(e.codigo, e.mensaje, e.campo); si no, {"ok": True, "herramienta": name, "resultado": ...}.
    raise NotImplementedError("TODO W04: completa la parte marcada en dispatch")
    # <<< TODO W04


def mensaje_resultado(tool_call_id, resultado):
    """El mensaje que devuelve el resultado al modelo, con el mismo ID de la llamada."""
    # >>> TODO W04: Devuelve {"role": "tool", "tool_call_id": tool_call_id, "content": <resultado como texto JSON>}.
    raise NotImplementedError("TODO W04: completa la parte marcada en mensaje_resultado")
    # <<< TODO W04


# --- W05 · El agente ---------------------------------------------------------------
# finish_reason que NO son una respuesta final válida.
FINALES_INVALIDOS = {
    "length": "respuesta_truncada",
    "content_filter": "filtro_contenido",
    "error": "generacion_interrumpida",
}


def ciclo(messages, provider, ejecutar):
    """Repite peticiones hasta una respuesta final, un error o un límite.

    provider: el módulo provider (request y extraer_llamadas).
    ejecutar: dispatch (la traza lo observa); úsalo como ejecutar(nombre, argumentos).
    Devuelve {"estado": "final" | "error" | "limite", ...}.
    """
    # >>> TODO W05: Como máximo MAX_PETICIONES veces: pide, revisa finish_reason, agrega el mensaje completo, ejecuta las llamadas (máximo MAX_LLAMADAS_POR_RESPUESTA) y agrega cada resultado con su ID; si no hay llamadas y finish_reason es "stop", devuelve la respuesta final.
    raise NotImplementedError("TODO W05: completa la parte marcada en ciclo")
    # <<< TODO W05


# --- Preparado ---------------------------------------------------------------------
def run(question, provider, observador=None):
    """Arma los mensajes iniciales, ejecuta el ciclo y devuelve el resultado con el historial."""
    messages = [mensaje_sistema(), {"role": "user", "content": question}]
    proveedor = observador.observar_proveedor(provider) if observador else provider
    ejecutar = observador.observar_dispatch(dispatch) if observador else dispatch
    try:
        resultado = ciclo(messages, proveedor, ejecutar)
    except provider.ErrorProveedor as e:
        resultado = {"estado": "error", "motivo": "proveedor", "tipo": e.tipo, "mensaje": e.mensaje}
    except NotImplementedError as e:
        resultado = {"estado": "todo_pendiente", "mensaje": str(e), "excepcion": e}
    resultado["messages"] = messages
    return resultado


if __name__ == "__main__":
    import infra

    sys.exit(infra.main(sys.modules[__name__], sys.argv[1:]))
