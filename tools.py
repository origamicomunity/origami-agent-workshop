"""Herramientas del taller (preparadas).

Solo leen el catálogo local y calculan. No reservan ni modifican datos.
"""
import json
from pathlib import Path

RUTA_CATALOGO = Path(__file__).with_name("catalog.json")

MODALIDADES = ("virtual", "presencial")
NIVELES = ("inicial",)
PERSONAS_MIN = 1
PERSONAS_MAX = 10


class ErrorValidacion(Exception):
    """Un argumento no cumple una condición. Nada se ejecutó."""

    def __init__(self, codigo, mensaje, campo=None):
        super().__init__(mensaje)
        self.codigo = codigo
        self.mensaje = mensaje
        self.campo = campo


_catalogo = None


def catalogo():
    """Devuelve una copia del catálogo: nadie puede modificar el original."""
    global _catalogo
    if _catalogo is None:
        with open(RUTA_CATALOGO, encoding="utf-8") as archivo:
            _catalogo = json.load(archivo)
    return [dict(taller) for taller in _catalogo]


def _validar_texto(valor, campo, permitidos, codigo):
    if not isinstance(valor, str) or valor.strip().lower() not in permitidos:
        opciones = " o ".join(permitidos)
        raise ErrorValidacion(
            codigo,
            "«{}» debe ser {}. Se recibió {!r}.".format(campo, opciones, valor),
            campo,
        )
    return valor.strip().lower()


def _validar_personas(valor):
    if isinstance(valor, bool):
        raise ErrorValidacion(
            "personas_booleano",
            "«personas» recibió un valor verdadero/falso; eso no es una cantidad de personas.",
            "personas",
        )
    if not isinstance(valor, int):
        raise ErrorValidacion(
            "personas_no_entero",
            "«personas» debe ser un número entero entre 1 y 10. Se recibió {!r} ({}).".format(
                valor, type(valor).__name__
            ),
            "personas",
        )
    if not PERSONAS_MIN <= valor <= PERSONAS_MAX:
        raise ErrorValidacion(
            "personas_fuera_de_rango",
            "«personas» debe estar entre 1 y 10. Se recibió {}.".format(valor),
            "personas",
        )
    return valor


def buscar_talleres(modalidad, nivel, personas):
    """Talleres de esa modalidad y nivel con cupo para `personas`."""
    modalidad = _validar_texto(modalidad, "modalidad", MODALIDADES, "modalidad_invalida")
    nivel = _validar_texto(nivel, "nivel", NIVELES, "nivel_invalido")
    personas = _validar_personas(personas)
    return [
        taller
        for taller in catalogo()
        if taller["modalidad"] == modalidad
        and taller["nivel"] == nivel
        and taller["cupos"] >= personas
    ]


def cotizar(id, personas):
    """Precio total en MXN de un taller para `personas`. Solo calcula."""
    personas = _validar_personas(personas)
    clave = id.strip().upper() if isinstance(id, str) else None
    taller = next((t for t in catalogo() if t["id"] == clave), None)
    if taller is None:
        raise ErrorValidacion(
            "id_desconocido",
            "No existe un taller con ID {!r} en el catálogo.".format(id),
            "id",
        )
    if taller["cupos"] < personas:
        raise ErrorValidacion(
            "cupo_insuficiente",
            "El taller {} tiene {} cupo(s); no alcanza para {} personas.".format(
                taller["id"], taller["cupos"], personas
            ),
            "personas",
        )
    return {
        "id": taller["id"],
        "nombre": taller["nombre"],
        "precio_mxn": taller["precio_mxn"],
        "personas": personas,
        "total": taller["precio_mxn"] * personas,
    }


# Nombres de argumentos que acepta cada herramienta (los usa el dispatcher).
PARAMETROS = {
    "buscar_talleres": ("modalidad", "nivel", "personas"),
    "cotizar": ("id", "personas"),
}

# Declaración que recibe el modelo. Orienta; la validación real está arriba.
HERRAMIENTAS = [
    {
        "type": "function",
        "function": {
            "name": "buscar_talleres",
            "description": (
                "Busca en el catálogo local (ficticio) los talleres de una modalidad y un nivel "
                "que tienen cupo para el número de personas indicado. Solo lee el catálogo: no reserva."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "modalidad": {"type": "string", "enum": list(MODALIDADES), "description": "Modalidad del taller."},
                    "nivel": {"type": "string", "enum": list(NIVELES), "description": "Nivel del taller."},
                    "personas": {"type": "integer", "minimum": 1, "maximum": 10, "description": "Número de personas que asistirían."},
                },
                "required": ["modalidad", "nivel", "personas"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cotizar",
            "description": (
                "Calcula el costo total en MXN de un taller para un número de personas "
                "(precio por persona × personas). Solo calcula: no reserva ni modifica datos."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "ID del taller, por ejemplo T01."},
                    "personas": {"type": "integer", "minimum": 1, "maximum": 10, "description": "Número de personas."},
                },
                "required": ["id", "personas"],
                "additionalProperties": False,
            },
        },
    },
]
