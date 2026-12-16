"""Modo real sin red: configuración, --check --live y fixture rotulada (con un OpenRouter falso).

Estas pruebas no sustituyen una ejecución real con una clave: solo comprueban
la lógica del programa alrededor del proveedor.
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from apoyo import RAIZ, agent, provider

import infra

CLAVE_FALSA = "sk-or-v1-" + "0" * 64


def respuesta_json(datos):
    return contextlib.closing(io.BytesIO(json.dumps(datos).encode("utf-8")))


def eventos(texto):
    return [json.loads(linea[len(infra.PREFIJO):]) for linea in texto.splitlines() if linea.startswith(infra.PREFIJO)]


class TestEnv(unittest.TestCase):
    def test_leer_env_y_no_sobrescribir(self):
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / ".env"
            ruta.write_text("# comentario\nAPI_KEY='abc123456'\nexport MODEL_ID=prueba/modelo\nmal linea\n", encoding="utf-8")
            self.assertEqual(infra.leer_env(ruta), {"API_KEY": "abc123456", "MODEL_ID": "prueba/modelo"})
            with mock.patch.dict(os.environ, {"MODEL_ID": "ya/definido"}, clear=False):
                os.environ.pop("API_KEY", None)
                cargadas = infra.cargar_env(ruta)
                self.assertEqual(cargadas, ["API_KEY"])
                self.assertEqual(os.environ["MODEL_ID"], "ya/definido")

    def test_faltantes(self):
        self.assertEqual(infra.faltantes_live({}), ["API_KEY", "MODEL_ID"])
        self.assertEqual(infra.faltantes_live({"API_KEY": "x", "MODEL_ID": "y"}), [])

    def test_live_sin_variables_no_inicia(self):
        with tempfile.TemporaryDirectory() as carpeta:
            for nombre in ("agent.py", "provider.py", "tools.py", "verify.py", "infra.py", "simulador.py", "catalog.json"):
                (Path(carpeta) / nombre).write_bytes((RAIZ / nombre).read_bytes())
            (Path(carpeta) / "fixtures").mkdir()
            entorno = {k: v for k, v in os.environ.items() if k not in ("API_KEY", "MODEL_ID")}
            proceso = subprocess.run([sys.executable, "agent.py", "--step", "1", "--live"], cwd=carpeta, env=entorno,
                                     capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(proceso.returncode, 1)
        self.assertIn("Faltan variables de entorno: API_KEY, MODEL_ID", proceso.stdout)


class TestCheckLive(unittest.TestCase):
    def setUp(self):
        self.entorno = mock.patch.dict(os.environ, {"API_KEY": CLAVE_FALSA, "MODEL_ID": "prueba/modelo"})
        self.entorno.start()

    def tearDown(self):
        self.entorno.stop()

    def comprobar(self, modelos, clave_ok=True):
        def falso(solicitud, timeout=None):
            self.assertEqual(solicitud.get_method(), "GET", "--check --live no le pide nada al modelo")
            self.assertNotIn("chat/completions", solicitud.full_url)
            if solicitud.full_url.endswith("/key"):
                if not clave_ok:
                    raise urllib.error.HTTPError(solicitud.full_url, 401, "No auth", {}, io.BytesIO(b"{}"))
                return respuesta_json({"data": {"label": CLAVE_FALSA[:14] + "...", "usage": 0, "limit": None,
                                                "is_free_tier": True}})
            return respuesta_json({"data": modelos})

        salida = io.StringIO()
        with mock.patch("urllib.request.urlopen", falso), mock.patch.object(infra, "cargar_env", return_value=[]), \
                contextlib.redirect_stdout(salida):
            codigo = infra.comprobar_conexion(infra.Traza("PREP", None, "live", eventos=True), provider)
        return codigo, eventos(salida.getvalue()), salida.getvalue()

    def test_modelo_con_herramientas_y_limite(self):
        modelos = [{"id": "prueba/modelo", "supported_parameters": ["tools", "max_completion_tokens"],
                    "pricing": {"prompt": "0", "completion": "0"}}]
        codigo, lista, texto = self.comprobar(modelos)
        self.assertEqual(codigo, 0)
        self.assertEqual(lista[-1]["datos"]["estado"], "check_ok")
        self.assertNotIn(CLAVE_FALSA, texto)

    def test_modelo_sin_herramientas(self):
        codigo, lista, _ = self.comprobar([{"id": "otro/modelo", "supported_parameters": ["tools"]}])
        self.assertEqual(codigo, 1)
        self.assertIn("no aparece entre los que admiten herramientas", lista[-2]["resumen"])

    def test_modelo_sin_el_campo_de_limite(self):
        codigo, lista, _ = self.comprobar([{"id": "prueba/modelo", "supported_parameters": ["tools", "max_tokens"]}])
        self.assertEqual(codigo, 1)
        self.assertIn("cambia CAMPO_LIMITE", lista[-2]["datos"]["detalle"])

    def test_clave_rechazada(self):
        codigo, lista, _ = self.comprobar([], clave_ok=False)
        self.assertEqual(codigo, 1)
        self.assertIn("HTTP 401", lista[-2]["resumen"])


class TestFixtureRotulada(unittest.TestCase):
    def test_w03_en_vivo_sin_llamadas_muestra_la_fixture_rotulada(self):
        def modelo_que_no_pide_herramientas(solicitud, timeout=None):
            return respuesta_json({"provider": "Proveedor falso", "choices": [{"finish_reason": "stop", "message": {
                "role": "assistant", "content": "Te recomiendo T01."}}]})

        salida = io.StringIO()
        args = SimpleNamespace(step=3, modo="live", escenario="normal", presupuesto=500, personas=2, modalidad="virtual")
        with mock.patch.dict(os.environ, {"API_KEY": CLAVE_FALSA, "MODEL_ID": "prueba/modelo"}), \
                mock.patch("urllib.request.urlopen", modelo_que_no_pide_herramientas), contextlib.redirect_stdout(salida):
            try:
                codigo = infra.ejecutar_paso(agent, args, infra.Traza("W03", None, "live", eventos=True, puertas=False))
            finally:
                provider.MODO = "mock"
        lista = eventos(salida.getvalue())
        tipos = [e["tipo"] for e in lista]
        self.assertEqual(codigo, 0)
        self.assertIn("fixture_used", tipos)
        fixture = lista[tipos.index("fixture_used")]
        self.assertIn("FIXTURE", fixture["resumen"])
        self.assertIn("no la produjo el modelo", fixture["resumen"])
        llamada = lista[tipos.index("tool_call_received")]
        self.assertEqual(llamada["datos"]["tool_call_id"], "call_sim_001")
        self.assertTrue(all(e["modo"] == "live" for e in lista))


if __name__ == "__main__":
    unittest.main()
