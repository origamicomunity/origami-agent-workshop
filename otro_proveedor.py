"""Ejercicio extra de W01 (opcional): leer la respuesta de otro proveedor.

No cuenta para tu progreso ni para terminar el taller. Sirve para comprobar que lo que
aprendiste en W01.3 se transfiere a otro contrato de API.

Tu extraer() lee el formato Chat Completions de OpenRouter:
    respuesta["choices"][0]["message"], ["finish_reason"] y respuesta["usage"].
La API Messages de Anthropic responde con otra forma:
    respuesta["content"]       una lista de bloques; el texto está en los de tipo "text"
    respuesta["stop_reason"]   por qué terminó: "end_turn", "max_tokens", "stop_sequence", ...
    respuesta["usage"]         con "input_tokens" y "output_tokens"

normalizar() la traduce a lo que el resto de ORIGAMI espera de extraer():
    {"message": {"role": "assistant", "content": <texto>}, "finish_reason": ..., "usage": ...}

Aquí no hay red ni clave: solo un diccionario que entra y otro que sale.
Comprueba tu región con:  python comprobar.py extra 1
"""

# --- Preparado ---------------------------------------------------------------------------
# stop_reason de Anthropic → finish_reason del contrato interno de ORIGAMI.
# infra.py rechaza como respuesta final "length", "content_filter" y "error": si un motivo no
# se traduce, el agente no lo reconoce. Por ejemplo, un "max_tokens" sin traducir dejaría
# pasar una respuesta cortada como si fuera completa.
# "tool_use" y "pause_turn" no están a propósito: este ejercicio no traduce llamadas a
# herramientas ni turnos en pausa. Si llegan, buscarlos con corchetes falla, y es mejor
# que falle a que pasen en silencio.
MOTIVOS = {
    "end_turn": "stop",
    "stop_sequence": "stop",
    "max_tokens": "length",
    "refusal": "content_filter",
}


def texto_de(bloques):
    """Une el texto de los bloques de tipo "text". Preparado: no necesitas cambiarlo.

    content es una lista de bloques y no todos son de texto: también puede haber bloques
    "thinking" o "tool_use". Por eso no basta con content[0].
    """
    partes = []
    for bloque in bloques:
        if bloque.get("type") == "text":
            partes.append(bloque["text"])
    return "".join(partes)


# --- Tu región -------------------------------------------------------------------------
def normalizar(respuesta):
    """La respuesta de la API Messages, con la forma que devuelve tu extraer()."""
    # >>> TODO W01: Reemplaza el raise. Traduce respuesta["stop_reason"] con MOTIVOS, arma "message" con "role" "assistant" y "content" texto_de(respuesta["content"]), agrega "usage" con respuesta.get("usage") y devuelve el diccionario.
    raise NotImplementedError("TODO W01: completa la parte marcada en normalizar")
    # <<< TODO W01
