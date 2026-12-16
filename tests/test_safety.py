"""Seguridad: sin red en simulado, catálogo intacto, trazas sin secretos y dispatch limitado."""
import ast
import contextlib
import hashlib
import io
import json
import os
import socket
import subprocess
import sys
import unittest
import urllib.error
import urllib.request
from types import SimpleNamespace
from unittest import mock

from apoyo import RAIZ, ConSimulador, agent, provider, simulador

import infra
import tools

CLAVE_FALSA = "sk-prueba-NO-DEBE-APARECER-0123456789"
MOTOR = ("agent.py", "provider.py", "tools.py", "verify.py", "simulador.py", "infra.py")


class TestSinRedEnSimulado(ConSimulador):
    def test_los_sockets_estan_bloqueados(self):
        with self.assertRaises(OSError):
            socket.create_connection(("example.com", 443), timeout=1)

    def test_urlopen_solo_acepta_el_endpoint(self):
        simulador.activar("normal")
        with self.assertRaises(urllib.error.URLError):
            urllib.request.urlopen("https://example.com/")

    def test_todo_el_recorrido_funciona_sin_red(self):
        self.assertEqual(self.ejecutar()["estado"], "final")


class TestCatalogoIntacto(ConSimulador):
    def test_ningun_escenario_modifica_el_catalogo(self):
        antes = hashlib.sha256((RAIZ / "catalog.json").read_bytes()).hexdigest()
        for escenario in simulador.ESCENARIOS:
            self.ejecutar(escenario)
        self.assertEqual(hashlib.sha256((RAIZ / "catalog.json").read_bytes()).hexdigest(), antes)

    def test_catalogo_devuelve_copias(self):
        copia = tools.catalogo()
        copia[0]["precio_mxn"] = 1
        self.assertEqual(tools.catalogo()[0]["precio_mxn"], 180)

    def test_no_existe_ninguna_herramienta_de_reserva(self):
        nombres = set(agent.HERRAMIENTAS_PERMITIDAS) | {h["function"]["name"] for h in tools.HERRAMIENTAS}
        self.assertFalse([n for n in nombres if "reserv" in n])


class TestTrazasSinSecretos(unittest.TestCase):
    """Modo real con un proveedor falso que intenta devolver la clave dentro de la respuesta."""

    def setUp(self):
        self.entorno = mock.patch.dict(os.environ, {"API_KEY": CLAVE_FALSA, "MODEL_ID": "prueba/modelo"})
        self.entorno.start()
        provider.MODO = "live"

    def tearDown(self):
        provider.MODO = "mock"
        self.entorno.stop()

    def test_la_clave_no_aparece_en_los_eventos(self):
        def urlopen_eco(solicitud, timeout=None):
            cabecera = solicitud.get_header("Authorization")
            cuerpo = {"choices": [{"finish_reason": "stop", "message": {
                "role": "assistant", "content": "eco: " + cabecera, "reasoning": "pensamiento " + CLAVE_FALSA}}],
                "usage": {"total_tokens": 1}}
            return contextlib.closing(io.BytesIO(json.dumps(cuerpo).encode("utf-8")))

        salida = io.StringIO()
        args = SimpleNamespace(step=1, modo="live", escenario="normal", presupuesto=500, personas=2, modalidad="virtual")
        with mock.patch("urllib.request.urlopen", urlopen_eco), contextlib.redirect_stdout(salida):
            infra.ejecutar_paso(agent, args, infra.Traza("W01", "normal", "live", eventos=True, puertas=False))
        texto = salida.getvalue()
        self.assertIn("[REDACTADO]", texto)
        self.assertNotIn(CLAVE_FALSA, texto)
        self.assertNotIn("pensamiento", texto, "El razonamiento del modelo no se muestra")

    def test_limpiar_quita_claves_y_bearer(self):
        limpio = infra.limpiar({"a": "Bearer abcdefghijkl", "b": "sk-or-v1-" + "a" * 64, "reasoning": "x"})
        self.assertEqual(limpio, {"a": "Bearer [REDACTADO]", "b": "[REDACTADO]"})

    def test_la_clave_no_se_acepta_como_argumento(self):
        proceso = subprocess.run([sys.executable, "agent.py", "--step", "1", "--api-key", CLAVE_FALSA],
                                 cwd=str(RAIZ), capture_output=True, text=True, timeout=60)
        self.assertNotEqual(proceso.returncode, 0)
        self.assertNotIn(CLAVE_FALSA, proceso.stdout)


class TestDispatchLimitado(unittest.TestCase):
    def test_allowlist_explicita(self):
        self.assertEqual(set(agent.HERRAMIENTAS_PERMITIDAS), {"buscar_talleres", "cotizar"})

    def test_nombres_peligrosos_no_se_ejecutan(self):
        for nombre in ("eval", "exec", "__import__", "open", "os.system", "catalogo", "HERRAMIENTAS_PERMITIDAS"):
            with self.subTest(nombre=nombre):
                self.assertEqual(agent.dispatch(nombre, "{}")["error"]["codigo"], "herramienta_desconocida")


class TestCodigoDelMotor(unittest.TestCase):
    """Análisis estático: sin eval/exec, sin shell, sin nombres dinámicos, sin escribir archivos, TLS intacto."""

    def arbol(self, archivo):
        return ast.parse((RAIZ / archivo).read_text(encoding="utf-8"), archivo)

    @staticmethod
    def llamada(nodo):
        """(objeto, nombre) de una llamada: ("", "eval") para eval(...), ("os", "system") para os.system(...)."""
        if isinstance(nodo.func, ast.Name):
            return "", nodo.func.id
        if isinstance(nodo.func, ast.Attribute):
            objeto = nodo.func.value.id if isinstance(nodo.func.value, ast.Name) else ""
            return objeto, nodo.func.attr
        return "", ""

    def test_sin_eval_exec_ni_shell(self):
        for archivo in MOTOR:
            for nodo in ast.walk(self.arbol(archivo)):
                if isinstance(nodo, (ast.Import, ast.ImportFrom)):
                    modulos = [a.name for a in nodo.names] + ([nodo.module] if getattr(nodo, "module", None) else [])
                    for modulo in modulos:
                        self.assertNotIn(modulo.split(".")[0], ("subprocess", "pty", "pickle", "marshal", "shutil"), archivo)
                if not isinstance(nodo, ast.Call):
                    continue
                objeto, nombre = self.llamada(nodo)
                if objeto == "":
                    self.assertNotIn(nombre, ("eval", "exec", "compile", "__import__"), archivo)
                if objeto == "os":
                    self.assertNotIn(nombre, ("system", "popen", "execv", "execvp", "spawnl", "spawnv", "fork"), archivo)
                if nombre in ("getattr", "setattr", "import_module"):
                    self.assertTrue(len(nodo.args) > 1 and isinstance(nodo.args[1], ast.Constant),
                                    "{}: nombre dinámico en {}".format(archivo, nombre))

    def test_el_motor_no_escribe_archivos(self):
        for archivo in MOTOR:
            for nodo in ast.walk(self.arbol(archivo)):
                if not isinstance(nodo, ast.Call):
                    continue
                objeto, nombre = self.llamada(nodo)
                self.assertNotIn(nombre, ("write_text", "write_bytes", "unlink", "rmtree", "rename", "replace_file"), archivo)
                if objeto == "os":
                    self.assertNotIn(nombre, ("remove", "rename", "replace", "rmdir", "makedirs", "mkdir"), archivo)
                if nombre == "open":
                    modos = [a.value for a in nodo.args[1:2] if isinstance(a, ast.Constant)] + \
                            [k.value.value for k in nodo.keywords if k.arg == "mode" and isinstance(k.value, ast.Constant)]
                    self.assertFalse([m for m in modos if set(m) & set("wax+")], archivo)

    def test_tls_no_se_desactiva(self):
        for archivo in MOTOR:
            texto = (RAIZ / archivo).read_text(encoding="utf-8")
            for patron in ("CERT_NONE", "_create_unverified_context", "check_hostname = False", "verify=False"):
                self.assertNotIn(patron, texto, archivo)


class TestArchivosDeConfiguracion(unittest.TestCase):
    def test_env_example_sin_secretos(self):
        texto = (RAIZ / ".env.example").read_text(encoding="utf-8")
        valores = dict(linea.split("=", 1) for linea in texto.splitlines() if "=" in linea and not linea.startswith("#"))
        self.assertEqual(valores.get("API_KEY", "").strip(), "")
        self.assertNotRegex(texto, r"sk-or-v1-[0-9a-f]{20,}")

    def test_gitignore_excluye_env(self):
        lineas = (RAIZ / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn(".env", lineas)


if __name__ == "__main__":
    unittest.main()
