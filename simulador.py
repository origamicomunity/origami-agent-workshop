"""Modelo simulado (preparado). NO es un modelo de IA.

Sustituye urllib.request.urlopen y responde con la forma de OpenRouter
siguiendo reglas fijas que leen el historial recibido. Bloquea la red.
Las respuestas parten de las plantillas de fixtures/.
"""
import copy
import io
import json
import re
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path

ENDPOINT_ESPERADO = "https://openrouter.ai/api/v1/chat/completions"
CARPETA_FIXTURES = Path(__file__).resolve().parent / "fixtures"
FIXTURES = ("provider_success.json", "provider_tool_call.json", "provider_error.json", "provider_limit.json")

# Turnos de W02 (PROPUESTA-TEXTOS §3).
TURNO_1 = "Busca un taller virtual de nivel inicial."
TURNO_2 = "¿Y para dos personas?"

# nombre: (descripción visible, es un fallo simulado)
ESCENARIOS = {
    "normal": ("Comportamiento de referencia del simulador", False),
    "respuesta_falsa": ("El «modelo» informa un total equivocado (precio por persona como total)", True),
    "herramienta_desconocida": ("El «modelo» pide reservar_taller, que no existe", True),
    "argumentos_invalidos": ("El «modelo» envía \"personas\": \"dos\" (texto, no número)", True),
    "llamadas_infinitas": ("El «modelo» pide buscar_talleres en cada respuesta", True),
    "demasiadas_llamadas": ("El «modelo» pide tres herramientas en una sola respuesta", True),
    "truncada": ("La respuesta se corta por el límite de tokens (finish_reason: length)", True),
    "filtro_contenido": ("El proveedor bloquea la respuesta (finish_reason: content_filter)", True),
    "generacion_interrumpida": ("La generación se interrumpe a mitad (finish_reason: error)", True),
    "error_401": ("OpenRouter rechaza la clave (HTTP 401)", True),
    "error_402": ("La cuenta no tiene créditos (HTTP 402)", True),
    "error_429": ("Se alcanza el límite de uso (HTTP 429)", True),
    "error_502": ("El modelo está caído o respondió algo inválido (HTTP 502)", True),
    "error_503": ("Ningún proveedor admite herramientas para ese modelo (HTTP 503)", True),
    "error_en_200": ("Estado 200, pero el cuerpo solo trae un error", True),
    "timeout": ("El proveedor no responde a tiempo", True),
    "json_invalido": ("El cuerpo de la respuesta no es JSON", True),
    "incompleta": ("Falta choices en la respuesta", True),
}

_PERSONAS = {
    "una persona": 1, "dos personas": 2, "tres personas": 3, "cuatro personas": 4, "cinco personas": 5,
    "seis personas": 6, "siete personas": 7, "ocho personas": 8, "nueve personas": 9, "diez personas": 10,
}
_PATRON = re.compile(
    r"¿Qué taller (\w+) (\w+) tiene cupo para (.+?) y cuesta en total hasta (\d+) MXN\?"
)

_estado = {"escenario": "normal", "peticiones": 0}
_originales = {}
_cache = {}


def cargar_fixture(nombre):
    """Lee una fixture de fixtures/ (copia: nadie modifica la original)."""
    if nombre not in _cache:
        with open(CARPETA_FIXTURES / nombre, encoding="utf-8") as archivo:
            _cache[nombre] = json.load(archivo)
    return copy.deepcopy(_cache[nombre])


def activar(escenario="normal"):
    if escenario not in ESCENARIOS:
        raise ValueError("Escenario desconocido: {}".format(escenario))
    _estado["escenario"] = escenario
    _estado["peticiones"] = 0
    if not _originales:
        _originales.update(
            urlopen=urllib.request.urlopen,
            connect=socket.socket.connect,
            create_connection=socket.create_connection,
        )
    urllib.request.urlopen = urlopen_simulado

    def red_bloqueada(*args, **kwargs):
        raise OSError("Red bloqueada: modo simulado.")

    socket.socket.connect = red_bloqueada
    socket.create_connection = red_bloqueada


def desactivar():
    """Restaura urlopen y la red (lo usan las pruebas)."""
    if _originales:
        urllib.request.urlopen = _originales["urlopen"]
        socket.socket.connect = _originales["connect"]
        socket.create_connection = _originales["create_connection"]
        _originales.clear()


class _Respuesta:
    def __init__(self, status, cuerpo):
        self.status = status
        self._datos = io.BytesIO(cuerpo)
        self.headers = {"Content-Type": "application/json"}

    def read(self, n=-1):
        return self._datos.read(n)

    def getcode(self):
        return self.status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _http_error(codigo, cuerpo):
    datos = json.dumps(cuerpo, ensure_ascii=False).encode("utf-8")
    return urllib.error.HTTPError(ENDPOINT_ESPERADO, codigo, "Error simulado", {}, io.BytesIO(datos))


def _rechazo(codigo, mensaje):
    return _http_error(codigo, {"error": {"code": codigo, "message": mensaje + " (simulado)"}})


def urlopen_simulado(solicitud, timeout=None, **_):
    url = getattr(solicitud, "full_url", solicitud)
    if url != ENDPOINT_ESPERADO:
        raise urllib.error.URLError("Destino no permitido en modo simulado: {}".format(url))
    if solicitud.get_method() != "POST":
        raise _rechazo(405, "Método no permitido")
    if not str(solicitud.get_header("Authorization", "")).startswith("Bearer "):
        raise _rechazo(401, "Falta Authorization: Bearer")
    if solicitud.get_header("Content-type") != "application/json":
        raise _rechazo(400, "Content-Type debe ser application/json")
    try:
        payload = json.loads(solicitud.data.decode("utf-8"))
    except (AttributeError, ValueError):
        raise _rechazo(400, "El cuerpo no es JSON") from None
    status, cuerpo = responder(payload)
    return _Respuesta(status, cuerpo)


def _validar_payload(payload):
    """Comprueba el contrato como lo haría la API."""
    if not isinstance(payload, dict):
        return "El cuerpo debe ser un objeto JSON"
    if not isinstance(payload.get("model"), str) or not payload["model"]:
        return "Falta model"
    messages = payload.get("messages")
    if not isinstance(messages, list) or not messages:
        return "Falta messages"
    abiertas = []
    for m in messages:
        if not isinstance(m, dict) or m.get("role") not in ("system", "user", "assistant", "tool"):
            return "Mensaje con rol inválido"
        if m["role"] == "tool":
            if m.get("tool_call_id") not in abiertas:
                return "tool_call_id sin llamada correspondiente: {}".format(m.get("tool_call_id"))
            abiertas.remove(m["tool_call_id"])
            continue
        if abiertas:
            return "Faltan resultados para: {}".format(", ".join(abiertas))
        if m["role"] == "assistant":
            abiertas = [c.get("id") for c in (m.get("tool_calls") or [])]
    if abiertas:
        return "Faltan resultados para: {}".format(", ".join(abiertas))
    return None


def responder(payload):
    """Devuelve (status, cuerpo_bytes) o lanza el error HTTP/de red simulado."""
    escenario = _estado["escenario"]
    _estado["peticiones"] += 1
    errores = cargar_fixture("provider_error.json")["casos"]
    if escenario in errores:
        caso = errores[escenario]
        if caso.get("tipo") == "timeout":
            raise urllib.error.URLError(TimeoutError("timed out"))
        if caso["status"] != 200:
            raise _http_error(caso["status"], caso["body"])
        if "body_texto" in caso:
            return 200, caso["body_texto"].encode("utf-8")
        return 200, json.dumps(caso["body"], ensure_ascii=False).encode("utf-8")
    problema = _validar_payload(payload)
    if problema:
        raise _rechazo(400, problema)
    cuerpo = _decidir(payload, escenario)
    return 200, json.dumps(cuerpo, ensure_ascii=False).encode("utf-8")


# --- Reglas del «modelo» ----------------------------------------------------
def _sin_herramientas(messages):
    """W01 y W02: no hay herramientas, así que el «modelo» no tiene el catálogo."""
    usuarios = [m.get("content") or "" for m in messages if m.get("role") == "user"]
    ultimo = usuarios[-1] if usuarios else ""
    if ultimo.strip() == TURNO_2:
        if TURNO_1 in usuarios[:-1]:
            return ("[Respuesta simulada] Entendido: un taller virtual de nivel inicial para dos personas. "
                    "Sigo sin tener el catálogo para confirmar cupos y precios.")
        return "[Respuesta simulada] ¿Dos personas para qué? En esta petición no hay ningún mensaje anterior."
    if ultimo.strip() == TURNO_1:
        return ("[Respuesta simulada] No tengo un catálogo de talleres a la mano. Si me compartes las opciones, "
                "te ayudo a encontrar uno virtual de nivel inicial.")
    if _leer_pregunta(ultimo):
        return ("[Respuesta simulada] No tengo acceso al catálogo de talleres de Origami, así que no puedo "
                "confirmar cuál cumple esas condiciones ni su precio.")
    return "[Respuesta simulada] El simulador solo reconoce las preguntas preparadas del taller."


def _decidir(payload, escenario):
    messages = payload["messages"]
    con_herramientas = bool(payload.get("tools"))
    limites = cargar_fixture("provider_limit.json")["casos"]
    if escenario in limites:
        caso = limites[escenario]
        contenido = caso["content_con_herramientas" if con_herramientas else "content_sin_herramientas"]
        return _cuerpo(payload, "provider_success.json", {"role": "assistant", "content": contenido},
                       caso["finish_reason"], caso["native_finish_reason"])
    if not con_herramientas:
        return _texto(payload, _sin_herramientas(messages))
    pregunta = next((m.get("content") for m in messages if m.get("role") == "user"), "") or ""
    datos = _leer_pregunta(pregunta)
    if datos is None:
        return _texto(payload, "[Respuesta simulada] No puedo identificar en la pregunta la modalidad, el nivel, "
                               "el número de personas y el presupuesto.")
    buscar = {"modalidad": datos["modalidad"], "nivel": datos["nivel"], "personas": datos["personas"]}
    if escenario == "llamadas_infinitas":
        return _llamadas(payload, [("buscar_talleres", buscar)])

    asistentes = [i for i, m in enumerate(messages) if m["role"] == "assistant"]
    if not asistentes:
        if escenario == "herramienta_desconocida":
            return _llamadas(payload, [("reservar_taller", {"id": "T01", "personas": datos["personas"]})])
        if escenario == "argumentos_invalidos":
            return _llamadas(payload, [("buscar_talleres", dict(buscar, personas="dos"))])
        if escenario == "demasiadas_llamadas":
            return _llamadas(payload, [
                ("buscar_talleres", buscar),
                ("cotizar", {"id": "T01", "personas": datos["personas"]}),
                ("cotizar", {"id": "T02", "personas": datos["personas"]}),
            ])
        return _llamadas(payload, [("buscar_talleres", buscar)])

    ultimo = messages[asistentes[-1]]
    nombres = {c["id"]: c["function"]["name"] for c in (ultimo.get("tool_calls") or [])}
    resultados = [
        (nombres.get(m["tool_call_id"]), _contenido(m)) for m in messages[asistentes[-1] + 1:] if m["role"] == "tool"
    ]

    errores_previos = sum(1 for m in messages if m["role"] == "tool" and _contenido(m).get("ok") is False)
    if any(not r.get("ok") for _, r in resultados):
        if errores_previos <= 1:  # Corrige una vez: vuelve a buscar con argumentos válidos.
            return _llamadas(payload, [("buscar_talleres", buscar)])
        return _final(payload, None, None)

    if resultados and resultados[0][0] == "buscar_talleres":
        talleres = resultados[0][1].get("resultado") or []
        if not talleres:
            return _final(payload, None, None)
        baratos = sorted(talleres, key=lambda t: (t["precio_mxn"], t["id"]))[:2]
        return _llamadas(payload, [("cotizar", {"id": t["id"], "personas": datos["personas"]}) for t in baratos])

    cotizaciones = [r["resultado"] for nombre, r in resultados if nombre == "cotizar"]
    validas = [c for c in cotizaciones if c["total"] <= datos["presupuesto"]]
    if not validas:
        return _final(payload, None, None)
    elegida = min(validas, key=lambda c: (c["total"], c["id"]))
    total = elegida["total"]
    if escenario == "respuesta_falsa":
        total = elegida["precio_mxn"] if elegida["personas"] > 1 else elegida["precio_mxn"] * 2
    return _final(payload, elegida["id"], total)


def _contenido(mensaje):
    try:
        contenido = json.loads(mensaje.get("content") or "")
    except ValueError:
        return {}
    return contenido if isinstance(contenido, dict) else {}


def _leer_pregunta(texto):
    encontrado = _PATRON.search(texto or "")
    if not encontrado or encontrado.group(3) not in _PERSONAS:
        return None
    return {
        "modalidad": encontrado.group(1),
        "nivel": encontrado.group(2),
        "personas": _PERSONAS[encontrado.group(3)],
        "presupuesto": int(encontrado.group(4)),
    }


def _final(payload, id_, total):
    if id_ is None:
        texto = json.dumps({"id": None, "total": None, "motivo": "sin_opcion"})
    else:
        texto = json.dumps({"id": id_, "total": total})
    return _texto(payload, texto)


def _texto(payload, contenido):
    return _cuerpo(payload, "provider_success.json", {"role": "assistant", "content": contenido}, "stop")


def _llamadas(payload, lista):
    previas = sum(len(m.get("tool_calls") or []) for m in payload["messages"] if m.get("role") == "assistant")
    tool_calls = [
        {
            "id": "call_sim_{:03d}".format(previas + i + 1),
            "type": "function",
            "function": {"name": nombre, "arguments": json.dumps(argumentos, ensure_ascii=False)},
        }
        for i, (nombre, argumentos) in enumerate(lista)
    ]
    mensaje = {"role": "assistant", "content": None, "tool_calls": tool_calls}
    return _cuerpo(payload, "provider_tool_call.json", mensaje, "tool_calls")


def _cuerpo(payload, plantilla, mensaje, finish, nativo=None):
    """Rellena la plantilla de la fixture con el mensaje decidido por las reglas."""
    cuerpo = cargar_fixture(plantilla)["body"]
    entrada = len(json.dumps(payload["messages"], ensure_ascii=False)) // 4
    salida = len(json.dumps(mensaje, ensure_ascii=False)) // 4
    cuerpo["id"] = "gen-sim-{:03d}".format(_estado["peticiones"])
    cuerpo["created"] = int(time.time())
    cuerpo["model"] = payload["model"]
    opcion = cuerpo["choices"][0]
    opcion["message"] = mensaje
    opcion["finish_reason"] = finish
    opcion["native_finish_reason"] = nativo or finish
    cuerpo["usage"] = {"prompt_tokens": entrada, "completion_tokens": salida, "total_tokens": entrada + salida, "cost": 0}
    return cuerpo
