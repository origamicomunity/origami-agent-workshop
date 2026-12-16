"""Contrato con el proveedor: Chat Completions vía OpenRouter.

Qué se completa en este archivo:
  W01 · construir_payload, enviar y extraer: la petición mínima y la respuesta.
  W03 · declarar las herramientas en el payload y leer las llamadas que propone el modelo.

Cada parte está entre «# >>> TODO Wxx» y «# <<< TODO Wxx». Lo demás viene
preparado: credenciales, endpoint, cabeceras, timeout y manejo de errores.

En modo simulado, simulador.py sustituye urllib.request.urlopen: este mismo
código arma, envía y lee la petición en los dos modos.
"""
import json
import os
import socket
import urllib.error
import urllib.request

ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"
TIMEOUT_S = 15
MAX_BYTES = 1_000_000
CAMPO_LIMITE = "max_completion_tokens"  # Se confirma con python agent.py --check --live (D-22).
MODO = "mock"  # Lo fija infra.py: "mock" o "live".


class ErrorProveedor(Exception):
    """Fallo de la API (no es una respuesta del modelo)."""

    def __init__(self, tipo, mensaje, estado_http=None, codigo_proveedor=None):
        super().__init__(mensaje)
        self.tipo = tipo
        self.mensaje = mensaje
        self.estado_http = estado_http
        self.codigo_proveedor = codigo_proveedor


def configuracion():
    """Preparado: lee el entorno. En modo simulado no lee la clave."""
    try:
        max_tokens = int(os.environ.get("MAX_OUTPUT_TOKENS", "800"))
    except ValueError:
        max_tokens = 800
    if MODO == "mock":
        return {"modelo": os.environ.get("MODEL_ID") or "modelo-simulado", "clave": "sin-clave-modo-simulado",
                "max_tokens": max_tokens}
    return {"modelo": os.environ.get("MODEL_ID", ""), "clave": os.environ.get("API_KEY", ""), "max_tokens": max_tokens}


# --- W01 + W03 ---------------------------------------------------------------------
def construir_payload(messages, tools=None):
    """El cuerpo JSON de la petición."""
    cfg = configuracion()
    # >>> TODO W01: Reemplaza el raise. Crea payload, un diccionario con "model" (cfg["modelo"]) y "messages" (la lista recibida).
    raise NotImplementedError("TODO W01: completa la parte marcada en construir_payload")
    # <<< TODO W01
    if tools:
        # >>> TODO W03: Declara las herramientas: agrega la lista tools al payload con la clave "tools".
        raise NotImplementedError("TODO W03: completa la parte marcada en construir_payload")
        # <<< TODO W03
    # Preparado: límite de salida y exigir un proveedor que admita todo lo pedido (D-41).
    payload[CAMPO_LIMITE] = cfg["max_tokens"]
    payload["provider"] = {"require_parameters": True}
    return payload


def preparar_solicitud(payload):
    """Preparado: endpoint, método y cabeceras. La clave nunca se imprime."""
    cfg = configuracion()
    return urllib.request.Request(
        ENDPOINT,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Authorization": "Bearer " + cfg["clave"], "Content-Type": "application/json"},
    )


# --- W01 -----------------------------------------------------------------------------
def enviar(payload):
    """Envía la petición y devuelve el cuerpo de la respuesta como diccionario."""
    solicitud = preparar_solicitud(payload)
    try:
        # >>> TODO W01: Reemplaza el raise. Abre la solicitud con urllib.request.urlopen dentro de un with («as respuesta»), con timeout=TIMEOUT_S, y dentro del with guarda en cuerpo lo que leas (como máximo MAX_BYTES + 1 bytes).
        raise NotImplementedError("TODO W01: completa la parte marcada en enviar")
        # <<< TODO W01
    except urllib.error.HTTPError as error:
        raise _error_http(error) from None
    except urllib.error.URLError as error:
        if isinstance(error.reason, (TimeoutError, socket.timeout)):
            raise ErrorProveedor("timeout", "El proveedor no respondió en {} segundos.".format(TIMEOUT_S)) from None
        raise ErrorProveedor("red", "No se pudo conectar con el proveedor.") from None
    except (TimeoutError, socket.timeout):
        raise ErrorProveedor("timeout", "El proveedor no respondió en {} segundos.".format(TIMEOUT_S)) from None
    if len(cuerpo) > MAX_BYTES:
        raise ErrorProveedor("respuesta_grande", "La respuesta supera el tamaño máximo permitido.")
    try:
        return json.loads(cuerpo.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ErrorProveedor("json_invalido", "El cuerpo de la respuesta no es JSON válido.") from None


def extraer(respuesta):
    """Lo que nos importa de la respuesta del proveedor."""
    # >>> TODO W01: Reemplaza el raise. De respuesta["choices"][0] toma "message" y "finish_reason", agrega "usage" con respuesta.get("usage") y devuelve el diccionario.
    raise NotImplementedError("TODO W01: completa la parte marcada en extraer")
    # <<< TODO W01


# --- Preparado -----------------------------------------------------------------------
def request(messages, tools=None):
    """provider.request(messages, tools=None): mensaje completo, finish_reason y usage."""
    respuesta = enviar(construir_payload(messages, tools))
    if isinstance(respuesta, dict) and "error" in respuesta:
        # OpenRouter puede devolver un error dentro de una respuesta 200 (D-43).
        detalle = respuesta.get("error") or {}
        raise ErrorProveedor(
            "proveedor",
            "La respuesta llegó con estado 200, pero contiene un error de OpenRouter ({}): {}".format(
                detalle.get("code"), str(detalle.get("message", ""))[:200]
            ),
            codigo_proveedor=detalle.get("code"),
        )
    try:
        resultado = extraer(respuesta)
        if not isinstance(resultado["message"], dict):
            raise TypeError
    except (KeyError, IndexError, TypeError):
        raise ErrorProveedor(
            "respuesta_incompleta", "La respuesta no tiene la estructura esperada (falta choices[0].message)."
        ) from None
    opcion = respuesta["choices"][0]
    resultado["meta"] = {
        "provider": respuesta.get("provider"),
        "model": respuesta.get("model"),
        "native_finish_reason": opcion.get("native_finish_reason"),
    }
    return resultado


# --- W03 -----------------------------------------------------------------------------
def extraer_llamadas(mensaje):
    """Las llamadas a herramientas que propone el modelo. Leerlas no es ejecutarlas."""
    try:
        # >>> TODO W03: Devuelve una lista con {"id", "nombre", "argumentos"} por cada elemento de mensaje.get("tool_calls") (puede faltar). El nombre y los argumentos (cadena JSON) están en llamada["function"].
        raise NotImplementedError("TODO W03: completa la parte marcada en extraer_llamadas")
        # <<< TODO W03
    except (KeyError, TypeError):
        raise ErrorProveedor("respuesta_incompleta", "Una llamada a herramienta no tiene id, nombre o argumentos.") from None


# --- Preparado: errores de la API ------------------------------------------------------
_MENSAJES_HTTP = {
    401: "OpenRouter rechazó la clave (HTTP 401). Revisa API_KEY.",
    402: "La cuenta de OpenRouter no tiene créditos suficientes (HTTP 402). Con saldo negativo, incluso los modelos gratuitos lo devuelven.",
    403: "La moderación del proveedor rechazó la entrada (HTTP 403).",
    408: "La petición tardó demasiado dentro de OpenRouter (HTTP 408).",
    429: "Se alcanzó un límite de uso (HTTP 429). Con modelos gratuitos: 20 peticiones por minuto y un máximo diario.",
    502: "El modelo elegido no está disponible o devolvió una respuesta inválida (HTTP 502).",
    503: ("Ningún proveedor del modelo cumple lo que pedimos, por ejemplo usar herramientas (HTTP 503). "
          "Revisa MODEL_ID con python agent.py --check --live."),
}


def _error_http(error):
    codigo_proveedor = None
    try:
        detalle = json.loads(error.read(20_000).decode("utf-8")).get("error") or {}
        codigo_proveedor = detalle.get("code")
        texto = str(detalle.get("message", ""))[:200]
    except Exception:
        texto = ""
    finally:
        error.close()
    mensaje = _MENSAJES_HTTP.get(error.code) or "OpenRouter respondió con HTTP {}: {}".format(error.code, texto)
    return ErrorProveedor("http", mensaje, estado_http=error.code, codigo_proveedor=codigo_proveedor)
