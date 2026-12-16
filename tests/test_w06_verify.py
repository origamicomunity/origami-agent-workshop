"""W06 · La evidencia: un verificador independiente, sin otro LLM."""
import ast
import json
import subprocess
import sys
import unittest

from apoyo import RAIZ, ConSimulador, agent

import infra
import tools
import verify

CATALOGO = tools.catalogo()
COTIZACION_T01 = [{"nombre": "cotizar", "ok": True, "resultado": {"id": "T01", "total": 360}}]


class TestOraculo(unittest.TestCase):
    def test_t01_por_360_con_presupuesto_500(self):
        esperado = verify.expected(CATALOGO, 2, 500)
        self.assertEqual([(c["id"], c["total"]) for c in esperado["candidatos"]], [("T01", 360)])
        self.assertFalse(esperado["sin_opcion"])

    def test_presupuesto_300_sin_opcion(self):
        self.assertTrue(verify.expected(CATALOGO, 2, 300)["sin_opcion"])

    def test_respuesta_correcta_coincide(self):
        self.assertEqual(verify.comparar('{"id": "T01", "total": 360}', CATALOGO, 2, 500, traza=COTIZACION_T01)["veredicto"],
                         "coincide")

    def test_respuesta_falsa_se_rechaza(self):
        comparacion = verify.comparar('{"id": "T01", "total": 180}', CATALOGO, 2, 500, traza=COTIZACION_T01)
        self.assertEqual(comparacion["veredicto"], "contradice")
        fallidas = [c["nombre"] for c in comparacion["comprobaciones"] if not c["ok"]]
        self.assertIn("Total (precio × personas)", fallidas)

    def test_inventar_una_opcion_con_300_se_rechaza(self):
        self.assertEqual(verify.comparar('{"id": "T02", "total": 600}', CATALOGO, 2, 300)["veredicto"], "contradice")

    def test_sin_opcion_cuando_si_habia_se_rechaza(self):
        texto = '{"id": null, "total": null, "motivo": "sin_opcion"}'
        self.assertEqual(verify.comparar(texto, CATALOGO, 2, 500)["veredicto"], "contradice")

    def test_dato_correcto_sin_cotizacion_no_tiene_respaldo(self):
        self.assertEqual(verify.comparar('{"id": "T01", "total": 360}', CATALOGO, 2, 500, traza=[])["veredicto"],
                         "sin_respaldo")

    def test_texto_libre_requiere_revision(self):
        self.assertEqual(verify.comparar("El taller T01 cuesta 360", CATALOGO, 2, 500)["veredicto"], "requiere_revision")

    def test_el_verificador_no_depende_del_agente_ni_de_un_modelo(self):
        arbol = ast.parse((RAIZ / "verify.py").read_text(encoding="utf-8"))
        importados = {alias.name.split(".")[0] for nodo in ast.walk(arbol) if isinstance(nodo, (ast.Import, ast.ImportFrom))
                      for alias in nodo.names} | {nodo.module.split(".")[0] for nodo in ast.walk(arbol)
                                                  if isinstance(nodo, ast.ImportFrom) and nodo.module}
        self.assertFalse(importados & {"agent", "provider", "tools", "simulador", "urllib", "infra"})


class TestEvidenciaDelAgente(ConSimulador):
    def comparar(self, escenario, presupuesto):
        resultado = self.ejecutar(escenario, infra.construir_pregunta(presupuesto, 2, "virtual"))
        self.assertEqual(resultado["estado"], "final", "El ciclo terminó normalmente")
        traza = [{"nombre": "cotizar", "ok": True, "resultado": json.loads(m["content"]).get("resultado")}
                 for m in resultado["messages"] if m["role"] == "tool" and '"herramienta": "cotizar"' in m["content"]]
        return verify.comparar(resultado["respuesta"], CATALOGO, 2, presupuesto, traza=traza)["veredicto"]

    def test_el_agente_acierta_con_500(self):
        self.assertEqual(self.comparar("normal", 500), "coincide")

    def test_el_agente_no_inventa_opcion_con_300(self):
        self.assertEqual(self.comparar("normal", 300), "coincide")

    def test_respuesta_falsa_detectada_aunque_el_ciclo_termino(self):
        self.assertEqual(self.comparar("respuesta_falsa", 500), "contradice")


class TestComandoEtapa6(unittest.TestCase):
    def test_step_6_muestra_los_dos_presupuestos_y_su_veredicto(self):
        proceso = subprocess.run([sys.executable, "agent.py", "--step", "6", "--mock"], cwd=str(RAIZ),
                                 capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(proceso.returncode, 0, proceso.stdout + proceso.stderr)
        self.assertIn("Presupuesto 500 MXN · COINCIDE", proceso.stdout)
        self.assertIn("Presupuesto 300 MXN · COINCIDE", proceso.stdout)
        self.assertIn('{"id": "T01", "total": 360}', proceso.stdout)
        self.assertIn("sin_opcion", proceso.stdout)


if __name__ == "__main__":
    unittest.main()
