"""Ejercicio extra de W01 (opcional): normalizar la respuesta de la API Messages de Anthropic.

Las respuestas de prueba siguen la forma documentada de la API Messages: content es una
lista de bloques, stop_reason dice por qué terminó y usage trae input_tokens y output_tokens.
No hay red ni clave: normalizar() recibe un diccionario.

Cada prueba usa respuestas distintas para comprobar que los valores se leen de la
respuesta y no se escriben a mano.
"""
import copy
import sys
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

import otro_proveedor  # noqa: E402

# El ejemplo del documento 03 §8 (abreviado de la documentación de Anthropic).
EJEMPLO = {
    "id": "msg_ejemplo",
    "type": "message",
    "role": "assistant",
    "content": [{"type": "text", "text": "Respuesta del asistente"}],
    "stop_reason": "end_turn",
    "usage": {"input_tokens": 12, "output_tokens": 7},
}


def respuesta(content, stop_reason, usage=None):
    cuerpo = {"id": "msg_prueba", "type": "message", "role": "assistant", "content": content, "stop_reason": stop_reason}
    if usage is not None:
        cuerpo["usage"] = usage
    return cuerpo


CORTADA = respuesta([{"type": "text", "text": "El taller T02 cuesta"}], "max_tokens", {"input_tokens": 40, "output_tokens": 800})


class TestNormalizar(unittest.TestCase):
    def test_mensaje_motivo_y_uso(self):
        for nombre, cuerpo, motivo in (("ejemplo del documento 03", EJEMPLO, "stop"), ("respuesta cortada", CORTADA, "length")):
            with self.subTest(respuesta=nombre):
                resultado = otro_proveedor.normalizar(copy.deepcopy(cuerpo))
                self.assertIsInstance(resultado, dict, "normalizar debe devolver un diccionario")
                self.assertEqual(resultado.get("message"),
                                 {"role": "assistant", "content": cuerpo["content"][0]["text"]},
                                 'resultado["message"] es un diccionario con "role": "assistant" y el texto en "content"')
                self.assertEqual(resultado.get("finish_reason"), motivo,
                                 'resultado["finish_reason"] es stop_reason traducido con MOTIVOS')
                self.assertEqual(resultado.get("usage"), cuerpo["usage"], 'resultado["usage"] sale de respuesta["usage"]')

    def test_cortada_se_traduce_a_length(self):
        resultado = otro_proveedor.normalizar(copy.deepcopy(CORTADA))
        self.assertEqual(resultado.get("finish_reason"), "length",
                         '"max_tokens" debe llegar como "length": es el valor con el que infra.py reconoce una respuesta cortada')

    def test_usage_puede_faltar(self):
        cuerpo = respuesta([{"type": "text", "text": "hola"}], "end_turn")
        resultado = otro_proveedor.normalizar(cuerpo)
        self.assertIsInstance(resultado, dict, "normalizar debe devolver un diccionario")
        self.assertIsNone(resultado.get("usage"), 'Si la respuesta no trae "usage", usa respuesta.get("usage")')

    def test_el_texto_no_siempre_esta_en_el_primer_bloque(self):
        cuerpo = respuesta([{"type": "thinking", "thinking": "", "signature": "abc"},
                            {"type": "text", "text": "Primera parte. "},
                            {"type": "text", "text": "Segunda parte."}],
                           "end_turn", {"input_tokens": 5, "output_tokens": 9})
        resultado = otro_proveedor.normalizar(cuerpo)
        self.assertEqual((resultado.get("message") or {}).get("content"), "Primera parte. Segunda parte.",
                         'Usa texto_de(respuesta["content"]): el primer bloque puede no ser de texto')

    def test_un_motivo_sin_traduccion_no_pasa_en_silencio(self):
        cuerpo = respuesta([{"type": "tool_use", "id": "toolu_1", "name": "buscar", "input": {}}], "tool_use")
        try:
            resultado = otro_proveedor.normalizar(cuerpo)
        except (KeyError, ValueError):
            return
        motivo = resultado.get("finish_reason") if isinstance(resultado, dict) else resultado
        self.fail('Un stop_reason que no sabes traducir ("tool_use") pasó como {!r}. Búscalo con corchetes, '
                  'MOTIVOS[...], para que falle en vez de pasar en silencio.'.format(motivo))


if __name__ == "__main__":
    unittest.main()
