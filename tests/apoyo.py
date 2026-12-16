"""Apoyo común de las pruebas (preparado, no es un ejercicio).

Las pruebas no usan red ni claves: el simulador sustituye urllib.request.urlopen
y bloquea los sockets. Grabador guarda cada payload que sale del programa.
"""
import json
import sys
import unittest
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

import agent  # noqa: E402
import provider  # noqa: E402
import simulador  # noqa: E402

PREGUNTA = agent.PREGUNTA_BASE


def fixture(nombre):
    return simulador.cargar_fixture(nombre)


class Grabador:
    """urlopen que guarda cada solicitud y responde con el simulador."""

    def __init__(self):
        self.solicitudes = []
        self.payloads = []

    def __call__(self, solicitud, timeout=None, **otros):
        self.solicitudes.append({"solicitud": solicitud, "timeout": timeout})
        self.payloads.append(json.loads(solicitud.data.decode("utf-8")))
        return simulador.urlopen_simulado(solicitud, timeout=timeout)


class ConSimulador(unittest.TestCase):
    """Cada prueba empieza en modo simulado, sin red, con el escenario indicado."""

    escenario = "normal"

    def setUp(self):
        provider.MODO = "mock"
        self.grabador = Grabador()
        self.usar(self.escenario)

    def tearDown(self):
        simulador.desactivar()
        provider.MODO = "mock"

    def usar(self, escenario):
        simulador.activar(escenario)
        urllib.request.urlopen = self.grabador

    def ejecutar(self, escenario="normal", pregunta=PREGUNTA):
        self.usar(escenario)
        return agent.run(pregunta, provider)
