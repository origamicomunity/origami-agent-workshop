"""W03 · La herramienta: declarar no es ejecutar; leer una llamada tampoco."""
import json
import unittest
from unittest import mock

from apoyo import PREGUNTA, RAIZ, ConSimulador, agent, fixture, provider

import tools


class TestEsquemas(unittest.TestCase):
    def test_dos_herramientas_declaradas(self):
        nombres = [h["function"]["name"] for h in tools.HERRAMIENTAS]
        self.assertEqual(nombres, ["buscar_talleres", "cotizar"])

    def test_esquemas_con_parametros_requeridos(self):
        for herramienta in tools.HERRAMIENTAS:
            with self.subTest(herramienta=herramienta["function"]["name"]):
                self.assertEqual(herramienta["type"], "function")
                parametros = herramienta["function"]["parameters"]
                self.assertEqual(parametros["type"], "object")
                self.assertFalse(parametros["additionalProperties"])
                self.assertEqual(sorted(parametros["required"]), sorted(parametros["properties"]))
                self.assertTrue(herramienta["function"]["description"])


class TestLlamadas(ConSimulador):
    def test_el_payload_declara_las_herramientas(self):
        payload = provider.construir_payload([{"role": "user", "content": PREGUNTA}], tools.HERRAMIENTAS)
        self.assertEqual(payload["tools"], tools.HERRAMIENTAS)

    def test_extraer_nombre_argumentos_e_id(self):
        mensaje = fixture("provider_tool_call.json")["body"]["choices"][0]["message"]
        llamadas = provider.extraer_llamadas(mensaje)
        self.assertEqual(len(llamadas), 1)
        self.assertEqual(llamadas[0]["id"], "call_sim_001")
        self.assertEqual(llamadas[0]["nombre"], "buscar_talleres")
        self.assertIsInstance(llamadas[0]["argumentos"], str, "Los argumentos llegan como cadena JSON")
        self.assertEqual(json.loads(llamadas[0]["argumentos"])["personas"], 2)

    def test_mensaje_sin_llamadas(self):
        self.assertEqual(provider.extraer_llamadas({"role": "assistant", "content": "Hola"}), [])

    def test_llamada_incompleta_es_error_del_proveedor(self):
        with self.assertRaises(provider.ErrorProveedor):
            provider.extraer_llamadas({"role": "assistant", "tool_calls": [{"id": "call_x"}]})

    def test_el_modelo_propone_y_nada_se_ejecuta(self):
        espia_buscar, espia_cotizar = mock.Mock(), mock.Mock()
        catalogo_antes = (RAIZ / "catalog.json").read_bytes()
        with mock.patch.dict(agent.HERRAMIENTAS_PERMITIDAS, {"buscar_talleres": espia_buscar, "cotizar": espia_cotizar}):
            messages = [agent.mensaje_sistema(), {"role": "user", "content": PREGUNTA}]
            respuesta = provider.request(messages, tools.HERRAMIENTAS)
            llamadas = provider.extraer_llamadas(respuesta["message"])
        self.assertEqual(respuesta["finish_reason"], "tool_calls")
        self.assertEqual([ll["nombre"] for ll in llamadas], ["buscar_talleres"])
        espia_buscar.assert_not_called()
        espia_cotizar.assert_not_called()
        self.assertEqual((RAIZ / "catalog.json").read_bytes(), catalogo_antes)


if __name__ == "__main__":
    unittest.main()
