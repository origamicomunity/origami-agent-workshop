"""W04 · El resultado: Python valida, ejecuta solo lo permitido y correlaciona IDs."""
import json
import unittest
from unittest import mock

from apoyo import PREGUNTA, ConSimulador, agent, provider

import tools


class TestDispatch(unittest.TestCase):
    def codigo(self, nombre, argumentos):
        resultado = agent.dispatch(nombre, argumentos)
        self.assertFalse(resultado["ok"])
        return resultado["error"]["codigo"]

    def test_buscar_talleres_valido(self):
        resultado = agent.dispatch("buscar_talleres", '{"modalidad": "virtual", "nivel": "inicial", "personas": 2}')
        self.assertTrue(resultado["ok"])
        self.assertEqual([t["id"] for t in resultado["resultado"]], ["T01", "T02"])

    def test_cotizar_valido(self):
        resultado = agent.dispatch("cotizar", '{"id": "T01", "personas": 2}')
        self.assertTrue(resultado["ok"])
        self.assertEqual(resultado["resultado"]["total"], 360)

    def test_herramienta_desconocida_no_ejecuta_nada(self):
        espias = {"buscar_talleres": mock.Mock(), "cotizar": mock.Mock()}
        with mock.patch.dict(agent.HERRAMIENTAS_PERMITIDAS, espias):
            for nombre in ("reservar_taller", "eval", "__import__", "tools.catalogo", "", None):
                with self.subTest(nombre=nombre):
                    self.assertEqual(self.codigo(nombre, '{"id": "T01", "personas": 2}'), "herramienta_desconocida")
        for espia in espias.values():
            espia.assert_not_called()

    def test_argumentos_json_invalido(self):
        self.assertEqual(self.codigo("cotizar", '{"id": "T01", '), "argumentos_json_invalido")

    def test_cantidad_negativa(self):
        self.assertEqual(self.codigo("cotizar", '{"id": "T01", "personas": -2}'), "personas_fuera_de_rango")

    def test_booleano_no_es_cantidad(self):
        self.assertEqual(self.codigo("cotizar", '{"id": "T01", "personas": true}'), "personas_booleano")

    def test_texto_no_es_cantidad(self):
        self.assertEqual(self.codigo("buscar_talleres", '{"modalidad": "virtual", "nivel": "inicial", "personas": "dos"}'),
                         "personas_no_entero")

    def test_cupo_insuficiente(self):
        self.assertEqual(self.codigo("cotizar", '{"id": "T04", "personas": 2}'), "cupo_insuficiente")

    def test_id_desconocido(self):
        self.assertEqual(self.codigo("cotizar", '{"id": "T99", "personas": 2}'), "id_desconocido")

    def test_argumento_faltante_y_desconocido(self):
        self.assertEqual(self.codigo("cotizar", '{"id": "T01"}'), "argumento_faltante")
        self.assertEqual(self.codigo("cotizar", '{"id": "T01", "personas": 2, "reservar": true}'), "argumento_desconocido")

    def test_error_estructurado_explica_la_condicion(self):
        resultado = agent.dispatch("cotizar", '{"id": "T04", "personas": 2}')
        self.assertEqual(set(resultado["error"]), {"codigo", "mensaje", "campo"})
        self.assertIn("cupo", resultado["error"]["mensaje"])


class TestCorrelacion(ConSimulador):
    def test_el_resultado_usa_exactamente_el_id_de_la_llamada(self):
        mensaje = agent.mensaje_resultado("call_abc_123", {"ok": True, "resultado": [1, 2]})
        self.assertEqual(mensaje["role"], "tool")
        self.assertEqual(mensaje["tool_call_id"], "call_abc_123")
        self.assertIsInstance(mensaje["content"], str)
        self.assertEqual(json.loads(mensaje["content"]), {"ok": True, "resultado": [1, 2]})

    def test_varios_resultados_vuelven_en_orden_con_su_id(self):
        messages = [agent.mensaje_sistema(), {"role": "user", "content": PREGUNTA}]
        for _ in range(2):  # 1: buscar_talleres · 2: dos cotizaciones en una respuesta
            respuesta = provider.request(messages, tools.HERRAMIENTAS)
            messages.append(respuesta["message"])
            for llamada in provider.extraer_llamadas(respuesta["message"]):
                messages.append(agent.mensaje_resultado(llamada["id"], agent.dispatch(llamada["nombre"], llamada["argumentos"])))
        asistente = messages[4]
        resultados = messages[5:]
        self.assertEqual([c["id"] for c in asistente["tool_calls"]], [r["tool_call_id"] for r in resultados])
        totales = {json.loads(r["content"])["resultado"]["id"]: json.loads(r["content"])["resultado"]["total"]
                   for r in resultados}
        self.assertEqual(totales, {"T01": 360, "T02": 600})
        # El proveedor (simulado) acepta el historial: cada tool_call_id tiene su llamada.
        final = provider.request(messages, tools.HERRAMIENTAS)
        self.assertEqual(final["finish_reason"], "stop")


if __name__ == "__main__":
    unittest.main()
