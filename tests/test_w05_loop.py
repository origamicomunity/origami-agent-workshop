"""W05 · El agente: el ciclo con límites y finales explícitos."""
import json
import unittest

from apoyo import ConSimulador, agent, simulador


def herramientas_por_respuesta(messages):
    return [[c["function"]["name"] for c in m["tool_calls"]] for m in messages
            if m["role"] == "assistant" and m.get("tool_calls")]


class TestCiclo(ConSimulador):
    def test_limites_definidos(self):
        self.assertEqual(agent.MAX_PETICIONES, 4)
        self.assertEqual(agent.MAX_LLAMADAS_POR_RESPUESTA, 2)

    def test_buscar_cotizar_y_final(self):
        resultado = self.ejecutar()
        self.assertEqual(resultado["estado"], "final")
        self.assertEqual(json.loads(resultado["respuesta"]), {"id": "T01", "total": 360})
        self.assertEqual(herramientas_por_respuesta(resultado["messages"]), [["buscar_talleres"], ["cotizar", "cotizar"]])
        self.assertEqual(len(self.grabador.payloads), 3)

    def test_se_conserva_el_mensaje_completo_del_asistente(self):
        resultado = self.ejecutar()
        llamada = resultado["messages"][2]["tool_calls"][0]
        self.assertEqual(set(llamada), {"id", "type", "function"})
        self.assertEqual(llamada["function"]["name"], "buscar_talleres")

    def test_llamadas_multiples_conservan_sus_ids(self):
        messages = self.ejecutar()["messages"]
        for i, m in enumerate(messages):
            if m["role"] == "assistant" and m.get("tool_calls"):
                ids = [c["id"] for c in m["tool_calls"]]
                siguientes = [r["tool_call_id"] for r in messages[i + 1:i + 1 + len(ids)]]
                self.assertEqual(ids, siguientes)

    def test_herramienta_desconocida_se_rechaza_y_el_ciclo_sigue(self):
        resultado = self.ejecutar("herramienta_desconocida")
        rechazos = [json.loads(m["content"]) for m in resultado["messages"] if m["role"] == "tool"]
        self.assertEqual(rechazos[0]["error"]["codigo"], "herramienta_desconocida")
        self.assertEqual(resultado["estado"], "final")

    def test_limite_de_peticiones(self):
        resultado = self.ejecutar("llamadas_infinitas")
        self.assertEqual(resultado["estado"], "limite")
        self.assertEqual(resultado["motivo"], "peticiones")
        self.assertEqual(len(self.grabador.payloads), 4)

    def test_limite_de_llamadas_por_respuesta_no_ejecuta_ninguna(self):
        resultado = self.ejecutar("demasiadas_llamadas")
        self.assertEqual(resultado["estado"], "limite")
        self.assertEqual(resultado["motivo"], "llamadas_por_respuesta")
        self.assertFalse([m for m in resultado["messages"] if m["role"] == "tool"])

    def test_finales_que_no_son_validos(self):
        for escenario, motivo in (("truncada", "respuesta_truncada"), ("filtro_contenido", "filtro_contenido"),
                                  ("generacion_interrumpida", "generacion_interrumpida")):
            with self.subTest(escenario=escenario):
                resultado = self.ejecutar(escenario)
                self.assertEqual((resultado["estado"], resultado["motivo"]), ("error", motivo))
                self.assertNotIn("respuesta", resultado)

    def test_errores_del_proveedor_no_son_un_final(self):
        for escenario in ("error_401", "error_429", "error_502", "error_503", "timeout", "json_invalido",
                          "error_en_200", "incompleta"):
            with self.subTest(escenario=escenario):
                resultado = self.ejecutar(escenario)
                self.assertEqual((resultado["estado"], resultado["motivo"]), ("error", "proveedor"))

    def test_todos_los_escenarios_terminan(self):
        for escenario in simulador.ESCENARIOS:
            with self.subTest(escenario=escenario):
                self.assertIn(self.ejecutar(escenario)["estado"], ("final", "error", "limite"))


if __name__ == "__main__":
    unittest.main()
