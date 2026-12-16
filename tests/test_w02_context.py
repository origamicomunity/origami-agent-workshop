"""W02 · La conversación: el historial lo conserva nuestro programa."""
import unittest

from apoyo import ConSimulador, agent, provider, simulador

TURNO_1, TURNO_2 = simulador.TURNO_1, simulador.TURNO_2


class TestHistorial(ConSimulador):
    def test_agregar_turno_conserva_los_mensajes_en_orden(self):
        asistente = {"role": "assistant", "content": "respuesta anterior"}
        messages = [{"role": "user", "content": TURNO_1}]
        devuelta = agent.agregar_turno(messages, asistente, TURNO_2)
        self.assertIs(devuelta, messages)
        self.assertEqual([m["role"] for m in messages], ["user", "assistant", "user"])
        self.assertIs(messages[1], asistente)
        self.assertEqual(messages[2], {"role": "user", "content": TURNO_2})

    def test_segundo_payload_incluye_el_historial_completo(self):
        conversacion = [{"role": "user", "content": TURNO_1}]
        primera = provider.request(conversacion)
        agent.agregar_turno(conversacion, primera["message"], TURNO_2)
        segunda = provider.request(conversacion)
        enviado = self.grabador.payloads[1]["messages"]
        self.assertEqual(len(enviado), 3)
        self.assertEqual(enviado[0]["content"], TURNO_1)
        self.assertEqual(enviado[1], primera["message"])
        self.assertEqual(enviado[2]["content"], TURNO_2)
        self.assertIn("dos personas", segunda["message"]["content"])

    def test_sin_historial_la_peticion_solo_lleva_un_mensaje(self):
        respuesta = provider.request([{"role": "user", "content": TURNO_2}])
        self.assertEqual(len(self.grabador.payloads[0]["messages"]), 1)
        self.assertIn("no hay ningún mensaje anterior", respuesta["message"]["content"])

    def test_el_proveedor_no_guarda_nada_entre_peticiones(self):
        provider.request([{"role": "user", "content": TURNO_1}])
        provider.request([{"role": "user", "content": TURNO_2}])
        self.assertEqual(len(self.grabador.payloads[1]["messages"]), 1)


if __name__ == "__main__":
    unittest.main()
