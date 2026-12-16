"""W01 · Comunicarse con el proveedor sin SDK: payload, envío, extracción y fallos de la API.

Cada clase comprueba una sola región y no depende de las otras dos (D-96): por eso se puede
resolver W01.1, W01.2 y W01.3 en cualquier orden. Donde una prueba necesita otra región,
la sustituye por un doble fijo (PAYLOAD_FIJO o un enviar() de prueba).

Las pruebas cambian MODEL_ID, TIMEOUT_S y MAX_BYTES para comprobar que se usan las
constantes y la configuración, no valores escritos a mano.
"""
import copy
import io
import os
import unittest
import urllib.error
from unittest import mock

from apoyo import PREGUNTA, ConSimulador, fixture, provider

PAYLOAD_FIJO = {"model": "modelo-de-prueba", "messages": [{"role": "user", "content": PREGUNTA}]}
MENSAJES = [
    {"role": "user", "content": "Hola"},
    {"role": "assistant", "content": "Hola, ¿en qué te ayudo?"},
    {"role": "user", "content": PREGUNTA},
]


class Respuesta(io.BytesIO):
    """Una respuesta de urlopen que anota con qué tamaño se leyó."""

    def __init__(self, datos):
        super().__init__(datos)
        self.lecturas = []

    def read(self, n=None):
        self.lecturas.append(n)
        return super().read(-1 if n is None else n)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


# --- W01.1 · construir_payload ------------------------------------------------------------------
class TestPayload(ConSimulador):
    def test_payload_tiene_model_y_messages(self):
        with mock.patch.dict(os.environ, {"MODEL_ID": "modelo-de-prueba"}):
            payload = provider.construir_payload(copy.deepcopy(MENSAJES))
        if not isinstance(payload, dict):
            self.fail("construir_payload devolvió {}: debe devolver un diccionario".format(type(payload).__name__))
        faltan = [clave for clave in ("model", "messages") if clave not in payload]
        if faltan:
            self.fail("Tu payload no tiene {}. Tiene: {}. Las claves van en inglés: son el contrato del proveedor".format(
                " ni ".join('"{}"'.format(c) for c in faltan), ", ".join('"{}"'.format(c) for c in payload) or "ninguna clave"))
        self.assertEqual(payload["model"], "modelo-de-prueba",
                         'payload["model"] debe salir de cfg["modelo"], no de un texto escrito a mano')
        if payload["messages"] != MENSAJES:
            recibidos = payload["messages"]
            self.fail('payload["messages"] no es la lista que recibió la función: la prueba envió {} mensajes y tu payload '
                      "lleva {}. Usa la lista messages tal cual, completa".format(
                          len(MENSAJES), len(recibidos) if isinstance(recibidos, list) else type(recibidos).__name__))

    def test_sin_herramientas_no_declara_tools(self):
        payload = provider.construir_payload([{"role": "user", "content": PREGUNTA}])
        self.assertIsInstance(payload, dict, "construir_payload debe devolver un diccionario")
        self.assertNotIn("tools", payload, "Sin herramientas, el payload no lleva la clave tools")


# --- W01.2 · enviar (sin construir_payload ni extraer) ---------------------------------------------
class TestEnvio(ConSimulador):
    def test_abre_la_solicitud_preparada_con_timeout(self):
        with mock.patch.object(provider, "TIMEOUT_S", 7):
            provider.enviar(copy.deepcopy(PAYLOAD_FIJO))
        self.assertTrue(self.grabador.solicitudes, "enviar() no abrió ninguna solicitud con urllib.request.urlopen")
        enviada = self.grabador.solicitudes[0]
        solicitud = enviada["solicitud"]
        self.assertEqual(solicitud.full_url, provider.ENDPOINT, "Abre la solicitud ya preparada: no armes otra")
        self.assertEqual(solicitud.get_method(), "POST", "Abre la solicitud ya preparada: no armes otra")
        self.assertTrue((solicitud.get_header("Authorization") or "").startswith("Bearer "),
                        "Abre la solicitud ya preparada: lleva la clave en sus cabeceras")
        if enviada["timeout"] is None:
            self.fail("urlopen se abrió sin tiempo máximo: si el proveedor no contesta, tu programa esperaría sin fin. "
                      "Pasa timeout=TIMEOUT_S")
        self.assertEqual(enviada["timeout"], 7, "urlopen debe recibir timeout=TIMEOUT_S, la constante (aquí TIMEOUT_S vale 7)")
        self.assertEqual(self.grabador.payloads[0], PAYLOAD_FIJO, "El cuerpo enviado debe ser el payload recibido")

    def test_lee_como_maximo_max_bytes_mas_uno(self):
        respuesta = Respuesta(b'{"ok": true}')
        with mock.patch.object(provider, "MAX_BYTES", 50), \
                mock.patch("urllib.request.urlopen", return_value=respuesta):
            cuerpo = provider.enviar(copy.deepcopy(PAYLOAD_FIJO))
        self.assertTrue(respuesta.lecturas, "enviar() no leyó la respuesta: usa respuesta.read(MAX_BYTES + 1)")
        if respuesta.lecturas[0] is None:
            self.fail("Llamaste a respuesta.read() sin número: así se lee la respuesta entera, aunque sea enorme. "
                      "Pásale MAX_BYTES + 1")
        self.assertEqual(respuesta.lecturas[0], 51,
                         "respuesta.read debe recibir MAX_BYTES + 1 (aquí MAX_BYTES vale 50)")
        self.assertEqual(cuerpo, {"ok": True}, "enviar() debe devolver el JSON que llegó")

    def test_respuesta_demasiado_grande(self):
        with mock.patch.object(provider, "MAX_BYTES", 50), \
                mock.patch("urllib.request.urlopen", return_value=Respuesta(b" " * 80)):
            with self.assertRaises(provider.ErrorProveedor) as contexto:
                provider.enviar(copy.deepcopy(PAYLOAD_FIJO))
        self.assertEqual(contexto.exception.tipo, "respuesta_grande")

    def fallo(self, escenario):
        self.usar(escenario)
        with self.assertRaises(provider.ErrorProveedor) as contexto:
            provider.enviar(copy.deepcopy(PAYLOAD_FIJO))
        return contexto.exception

    def test_json_invalido(self):
        self.assertEqual(self.fallo("json_invalido").tipo, "json_invalido")

    def test_timeout(self):
        self.assertEqual(self.fallo("timeout").tipo, "timeout")

    def test_sin_conexion(self):
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("sin red")):
            with self.assertRaises(provider.ErrorProveedor) as contexto:
                provider.enviar(copy.deepcopy(PAYLOAD_FIJO))
        self.assertEqual(contexto.exception.tipo, "red")

    def test_http_401(self):
        error = self.fallo("error_401")
        self.assertEqual((error.tipo, error.estado_http), ("http", 401))

    def test_http_429_y_5xx(self):
        for escenario, codigo in (("error_429", 429), ("error_502", 502), ("error_503", 503)):
            with self.subTest(escenario=escenario):
                self.assertEqual(self.fallo(escenario).estado_http, codigo)

    def test_error_dentro_de_un_200(self):
        self.usar("error_en_200")
        with mock.patch.object(provider, "construir_payload", lambda messages, tools=None: copy.deepcopy(PAYLOAD_FIJO)):
            with self.assertRaises(provider.ErrorProveedor) as contexto:
                provider.request([{"role": "user", "content": PREGUNTA}])
        self.assertEqual(contexto.exception.tipo, "proveedor")


# --- W01.3 · extraer (sin construir_payload ni enviar) ----------------------------------------------
OTRA_RESPUESTA = {
    "model": "otro-modelo",
    "choices": [{"index": 0, "finish_reason": "length",
                 "message": {"role": "assistant", "content": "Respuesta cortada por el límite de", "refusal": None}}],
    "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
}


class TestExtraccion(ConSimulador):
    def test_extraer_mensaje_finish_reason_y_usage(self):
        for nombre, cuerpo in (("provider_success.json", fixture("provider_success.json")["body"]),
                               ("respuesta cortada", OTRA_RESPUESTA)):
            with self.subTest(respuesta=nombre):
                resultado = provider.extraer(copy.deepcopy(cuerpo))
                self.assertIsInstance(resultado, dict, "extraer debe devolver un diccionario")
                self.assertEqual(resultado.get("message"), cuerpo["choices"][0]["message"],
                                 'resultado["message"] debe ser choices[0]["message"] completo, no solo su texto')
                self.assertEqual(resultado.get("finish_reason"), cuerpo["choices"][0]["finish_reason"],
                                 'resultado["finish_reason"] sale de choices[0]')
                self.assertEqual(resultado.get("usage"), cuerpo["usage"],
                                 'resultado["usage"] sale de la respuesta, fuera de choices')

    def test_usage_puede_faltar(self):
        cuerpo = {"choices": [{"message": {"role": "assistant", "content": "hola"}, "finish_reason": "stop"}]}
        resultado = provider.extraer(cuerpo)
        self.assertIsInstance(resultado, dict, "extraer debe devolver un diccionario")
        self.assertIsNone(resultado.get("usage"),
                          'Si la respuesta no trae "usage", extraer no debe fallar: usa respuesta.get("usage")')

    def con_enviar_fijo(self, cuerpo):
        return mock.patch.multiple(provider, construir_payload=lambda messages, tools=None: copy.deepcopy(PAYLOAD_FIJO),
                                   enviar=lambda payload: copy.deepcopy(cuerpo))

    def test_request_entrega_lo_que_extrae(self):
        cuerpo = fixture("provider_success.json")["body"]
        with self.con_enviar_fijo(cuerpo):
            resultado = provider.request([{"role": "user", "content": PREGUNTA}])
        self.assertEqual(resultado["message"], cuerpo["choices"][0]["message"])
        self.assertEqual(resultado["finish_reason"], "stop")
        self.assertEqual(resultado["usage"], cuerpo["usage"])

    def test_respuesta_incompleta(self):
        with self.con_enviar_fijo({"choices": [{"finish_reason": "stop"}]}):
            with self.assertRaises(provider.ErrorProveedor) as contexto:
                provider.request([{"role": "user", "content": PREGUNTA}])
        self.assertEqual(contexto.exception.tipo, "respuesta_incompleta")


if __name__ == "__main__":
    unittest.main()
