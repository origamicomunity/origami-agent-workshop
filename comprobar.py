"""ORIGAMI · comprobar.py: la terminal ejecuta, la página enseña.

Infraestructura preparada, como infra.py: no es parte de lo que se enseña.

Uso (desde la carpeta del repositorio; si `python` no existe, usa `python3` o `py -3`):
  python comprobar.py entorno            Comprueba el entorno: Python, archivos, configuración y puerto del servidor
  python comprobar.py 1.1                Comprueba el microdesafío W01.1 con tu código
  python comprobar.py 1                  Comprueba los microdesafíos de W01, en orden
  python comprobar.py ver 1              Ejecuta el agente de W01 en modo simulado; Enter libera cada pausa
  python comprobar.py ver 1 --continuo   La misma corrida, sin pausas
  python comprobar.py extra 1            Comprueba el ejercicio extra de W01 (opcional, no cuenta para el progreso)
  python comprobar.py recuperar 1        Copia el checkpoint de W01 sobre tu código, con respaldo
  python comprobar.py estado             Muestra tu progreso
  python comprobar.py reiniciar          Vuelve a empezar: regiones TODO pendientes y sin progreso, con respaldo

Qué hace y qué no:
- Ejecuta tu código, igual que python agent.py: con tus permisos, sin aislamiento.
- Nunca lee .env ni usa claves. Al ejecutar tu código quita API_KEY del entorno: todo es modo simulado.
- Solo escribe en .origami/. Con `recuperar` escribe además agent.py, provider.py y .respaldos/; `reiniciar`,
  también otro_proveedor.py.
- La página de la plataforma lee .origami/ a través del servidor local (visualizer/server.py): nunca ejecuta nada.

Códigos de salida: 0 superado o terminado · 1 no superado o entorno con fallas · 2 argumentos inválidos
3 cancelado · 4 sin empezar, requisito pendiente o TODO pendiente · 5 el agente terminó sin respuesta final.
"""
import argparse
import ast
import base64
import hashlib
import importlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import zlib
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
ORIGAMI = RAIZ / ".origami"
RESULTADOS = ORIGAMI / "resultados.json"
ACTIVIDAD = ORIGAMI / "actividad.json"
EVENTOS = ORIGAMI / "eventos"
PLATAFORMA = RAIZ / "plataforma.json"
PUERTO_SERVIDOR = 8765
# Lo que necesita el repositorio para funcionar (03: solo biblioteca estándar; nada que instalar con pip).
REQUERIDOS = (
    "agent.py", "provider.py", "infra.py", "simulador.py", "tools.py", "verify.py", "catalog.json", "comprobar.py",
    "plataforma.json", "visualizer/server.py", "tests/microdesafios.json", "tests/apoyo.py", "tests/test_w01_provider.py",
    "otro_proveedor.py", "tests/test_extra_otro_proveedor.py",
    "fixtures/provider_success.json", "fixtures/provider_tool_call.json", "fixtures/provider_error.json",
    "fixtures/provider_limit.json",
)
MODULOS = ("json", "urllib.request", "unittest", "http.server", "http.client", "socket", "ssl", "subprocess", "tempfile")
RE_ORIGEN = re.compile(r"^(https://[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+(:\d{1,5})?"
                       r"|http://(localhost|127\.0\.0\.1)(:\d{1,5})?)$")
MAPA = RAIZ / "tests" / "microdesafios.json"
ARCHIVOS_TODO = ("agent.py", "provider.py")
# El ejercicio extra de W01 (opcional, D-136): otro archivo con su propia región. No cuenta para el progreso.
ARCHIVOS_EXTRA = ("otro_proveedor.py",)
# Las soluciones de cada etapa (D-115). En el repositorio de facilitación son la carpeta checkpoints/; en el de la
# alumna van empaquetadas en checkpoints.dat (zlib + base64) para que no se vean al abrir o buscar en el editor.
# No es un secreto: quien quiera puede decodificarlo. Evita ver la respuesta por accidente.
ETAPAS_CHECKPOINT = ("w01", "w02", "w03", "w04", "w05", "w06")
PAQUETE_CHECKPOINTS = "checkpoints.dat"
TOPE_PAQUETE = 1024 * 1024
TOPE_DESCOMPRIMIDO = 8 * 1024 * 1024
CABECERA_PAQUETE = ("# ORIGAMI · las soluciones de cada etapa, empaquetadas para que no las veas por accidente.\n"
                    "# Para recuperar una etapa: python comprobar.py recuperar N\n")
VERSION_MINIMA = (3, 11)
SEGUNDOS_PRUEBAS = 60
SEGUNDOS_ACTIVOS = 150  # Como el servidor anterior: sin contar el tiempo en pausa.
CORRIDAS_GUARDADAS = 20
RE_CORRIDA = re.compile(r"^\d{8}T\d{6}-\d{1,7}$")
RE_RETO = re.compile(r"^([1-6])(?:\.([1-9]))?$")
INICIO_TODO = re.compile(r"^(?P<sangria>\s*)# >>> TODO (?P<etapa>W0\d): (?P<texto>.+)$")
FIN_TODO = re.compile(r"^\s*# <<< TODO (?P<etapa>W0\d)\s*$")
DEF = re.compile(r"^\s*def (?P<nombre>\w+)\(")
PENDIENTE = re.compile(r"^raise\s+NotImplementedError\b")
# Tipos que emite el motor (docs/EVENTOS.md §4). Una línea con otro tipo no entra al registro.
TIPOS = frozenset((
    "run_started", "case_started", "check_result", "user_request", "history_updated", "iteration_started",
    "gate_waiting", "provider_request", "provider_response", "provider_error", "fixture_used", "tool_call_received",
    "tool_validated", "tool_rejected", "tool_executed", "tool_result_appended", "final_response", "limit_reached",
    "run_error", "todo_pending", "step_summary", "verification_completed", "run_finished",
))
ESTADO_CORRIDA = {0: "terminada", 3: "cancelada", 4: "todo_pendiente", 5: "sin_respuesta_final"}


# --- Terminal -------------------------------------------------------------------------
def _preparar_salida():
    """Que un carácter que la consola no puede mostrar no tumbe el programa (Windows con cp1252)."""
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass


def _admite(texto):
    try:
        texto.encode(sys.stdout.encoding or "ascii")
        return True
    except (UnicodeEncodeError, LookupError):
        return False


class T:
    """Símbolos y colores. Sin color si la salida no es una terminal o si existe NO_COLOR."""
    color = False
    ok, mal, pausa, punto = "✓", "✗", "‖", "·"

    @classmethod
    def configurar(cls):
        if not _admite("✓✗‖·"):
            cls.ok, cls.mal, cls.pausa, cls.punto = "OK", "X", "||", "-"
        if os.environ.get("NO_COLOR") or not sys.stdout.isatty():
            return
        if os.name == "nt" and not (os.environ.get("WT_SESSION") or os.environ.get("TERM_PROGRAM") == "vscode"):
            return  # La consola clásica de Windows puede no entender colores ANSI.
        cls.color = True

    @classmethod
    def pintar(cls, texto, codigo):
        return "\033[{}m{}\033[0m".format(codigo, texto) if cls.color else texto


def verde(t):
    return T.pintar(t, "32")


def rojo(t):
    return T.pintar(t, "31")


def gris(t):
    return T.pintar(t, "90")


def negrita(t):
    return T.pintar(t, "1")


def amarillo(t):
    return T.pintar(t, "33")


def ahora():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def huella(lineas):
    """Huella del código de una región: ignora líneas vacías, comentarios y espacios al final."""
    codigo = [l.rstrip() for l in lineas if l.strip() and not l.strip().startswith("#")]
    return hashlib.sha256("\n".join(codigo).encode("utf-8")).hexdigest()[:16]


# --- Archivos de .origami (escritura atómica) ------------------------------------------
def sin_claves(valor, tope):
    """Tacha claves con las mismas reglas que el motor (infra.limpiar)."""
    import infra
    return infra.limpiar(valor, tope)


def escribir_json(ruta, datos):
    """Escribe en .origami/ sin claves: lo que guarda viene en parte del código del participante (D-75)."""
    datos = sin_claves(datos, 100000)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    fd, temporal = tempfile.mkstemp(prefix=".tmp-", dir=str(ruta.parent))
    with os.fdopen(fd, "w", encoding="utf-8") as archivo:
        json.dump(datos, archivo, ensure_ascii=False, indent=1)
    for intento in range(10):
        try:
            os.replace(temporal, ruta)
            return
        except PermissionError:  # Windows: el servidor puede estar leyendo el archivo en ese instante.
            time.sleep(0.05 * (intento + 1))
    os.replace(temporal, ruta)


def leer_json(ruta, tope=262144):
    """Lee un JSON pequeño de .origami/. Lo escribió un proceso que corre código del participante: no se confía en él."""
    try:
        if ruta.is_symlink() or not ruta.is_file() or ruta.stat().st_size > tope:
            return None
        valor = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return valor if isinstance(valor, dict) else None


def leer_resultados():
    datos = leer_json(RESULTADOS) or {}
    if not isinstance(datos.get("retos"), dict):
        datos["retos"] = {}
    if not isinstance(datos.get("extras"), dict):
        datos["extras"] = {}
    datos.setdefault("version", 1)
    return datos


def guardar_resultados(datos):
    """Cada escritura sube `secuencia`: la página sabe que hay algo nuevo aunque el contenido se parezca."""
    previo = leer_json(RESULTADOS) or {}
    anterior = previo.get("secuencia") if isinstance(previo.get("secuencia"), int) else 0
    datos["secuencia"] = max(anterior, datos.get("secuencia") if isinstance(datos.get("secuencia"), int) else 0) + 1
    datos["actualizado"] = ahora()
    escribir_json(RESULTADOS, datos)


# --- Actividad en curso: la página muestra «tu terminal está comprobando…» mientras dura ------------
def empezar_actividad(orden, objetivo=None):
    """Marca que la terminal está trabajando: la página muestra «Tu terminal está comprobando…». Devuelve la hora."""
    inicio = ahora()
    escribir_json(ACTIVIDAD, {"orden": orden, "objetivo": objetivo, "estado": "en_curso", "inicio": inicio,
                              "pid": os.getpid()})
    return inicio


def terminar_actividad(orden, objetivo, codigo, inicio=None):
    try:
        escribir_json(ACTIVIDAD, {"orden": orden, "objetivo": objetivo, "estado": "terminada", "inicio": inicio,
                                  "fin": ahora(), "codigo_salida": codigo})
    except OSError:
        pass


# --- Plataforma: la única dirección que el servidor local acepta como origen (CORS explícito) --------
def cargar_plataforma(ruta=None):
    """Lee plataforma.json. Devuelve la URL de la plataforma, los orígenes permitidos y los problemas encontrados."""
    ruta = ruta or PLATAFORMA
    resultado = {"url": None, "origenes": [], "problemas": []}
    try:
        if ruta.is_symlink() or not ruta.is_file():
            resultado["problemas"].append("Falta plataforma.json en la raíz del repositorio.")
            return resultado
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        resultado["problemas"].append("plataforma.json no es JSON válido.")
        return resultado
    if not isinstance(datos, dict):
        resultado["problemas"].append("plataforma.json debe ser un objeto JSON.")
        return resultado
    candidatos = []
    url = datos.get("plataforma_url")
    if isinstance(url, str) and url.strip():
        candidatos.append(("plataforma_url", url))
    else:
        resultado["problemas"].append("plataforma.json no indica plataforma_url (la dirección publicada de la plataforma).")
    extra = datos.get("origenes_permitidos", [])
    if not isinstance(extra, list):
        resultado["problemas"].append("origenes_permitidos debe ser una lista.")
        extra = []
    candidatos += [("origenes_permitidos", o) for o in extra]
    for campo, valor in candidatos:
        origen = valor.strip().rstrip("/").lower() if isinstance(valor, str) else ""
        if not RE_ORIGEN.match(origen):
            resultado["problemas"].append("{}: «{}» no es un origen válido. Usa https://dominio (sin ruta) o "
                                          "http://localhost:PUERTO para desarrollo.".format(campo, valor))
            continue
        if campo == "plataforma_url":
            resultado["url"] = origen
        if origen not in resultado["origenes"]:
            resultado["origenes"].append(origen)
    return resultado


def cargar_mapa():
    return json.loads(MAPA.read_text(encoding="utf-8"))


# --- Regiones TODO -------------------------------------------------------------------
def regiones(archivo, texto=None):
    """Regiones TODO de un archivo, con la función que las contiene y su cuerpo (sin las marcas)."""
    if texto is None:
        texto = (RAIZ / archivo).read_text(encoding="utf-8")
    lista, actual, funcion = [], None, "<módulo>"
    for n, linea in enumerate(texto.splitlines(), start=1):
        definicion = DEF.match(linea)
        if definicion and actual is None:
            funcion = definicion.group("nombre")
        inicio, fin = INICIO_TODO.match(linea), FIN_TODO.match(linea)
        if inicio and actual is None:
            actual = {"archivo": archivo, "etapa": inicio.group("etapa"), "instruccion": inicio.group("texto"),
                      "funcion": funcion, "marca_inicio": n, "cuerpo": [], "sangria": inicio.group("sangria")}
        elif fin and actual is not None:
            actual["marca_fin"] = n
            lista.append(actual)
            actual = None
        elif actual is not None:
            actual["cuerpo"].append(linea)
    return lista


def region_de(reto, texto=None):
    for r in regiones(reto["archivo"], texto):
        if r["etapa"] == reto["region"] and r["funcion"] == reto["funcion"]:
            return r
    return None


def sin_empezar(region):
    codigo = [l.strip() for l in region["cuerpo"] if l.strip() and not l.strip().startswith("#")]
    return len(codigo) == 1 and bool(PENDIENTE.match(codigo[0]))


def marcador_restante(region):
    """Si la región ya tiene código pero conserva la línea raise NotImplementedError: su número de línea (D-121)."""
    codigo = [(i, l.strip()) for i, l in enumerate(region["cuerpo"]) if l.strip() and not l.strip().startswith("#")]
    if len(codigo) < 2:
        return None
    for i, texto in codigo:
        if PENDIENTE.match(texto):
            return region["marca_inicio"] + 1 + i
    return None


def estado_region(reto):
    """sin_marcas · sin_empezar · modificada (sin ejecutar pruebas)."""
    region = region_de(reto)
    if region is None:
        return "sin_marcas", None
    return ("sin_empezar" if sin_empezar(region) else "modificada"), region


def errores_de_sintaxis(archivos=ARCHIVOS_TODO):
    for archivo in archivos:
        texto = (RAIZ / archivo).read_text(encoding="utf-8")
        try:
            ast.parse(texto, archivo)
        except SyntaxError as e:
            linea = (e.text or "").rstrip("\n")
            return {"archivo": archivo, "linea": e.lineno, "columna": e.offset, "mensaje": e.msg, "codigo": linea}
    return None


# --- Pruebas en un proceso aparte --------------------------------------------------------
def _ejecutar_pruebas_interno(salida, ids):
    """Proceso hijo: corre las pruebas pedidas y escribe el resultado en `salida` (JSON)."""
    import unittest

    sys.path[:0] = [str(RAIZ / "tests"), str(RAIZ)]
    os.chdir(str(RAIZ))
    propios = {str(RAIZ / a) for a in ARCHIVOS_TODO + ARCHIVOS_EXTRA}

    def donde(tb):
        marcos = [m for m in traceback.extract_tb(tb) if m.filename in propios]
        if not marcos:
            return None
        m = marcos[-1]
        return {"archivo": Path(m.filename).name, "linea": m.lineno, "funcion": m.name, "codigo": (m.line or "").strip()}

    def describir(err):
        tipo, valor, tb = err
        mensaje = str(valor).strip()
        if tipo.__name__ == "ErrorProveedor":
            mensaje = "{} ({})".format(getattr(valor, "mensaje", mensaje), getattr(valor, "tipo", "?"))
        return {"tipo": tipo.__name__, "mensaje": mensaje[:700], "donde": donde(tb)}

    class Resultado(unittest.TestResult):
        def __init__(self):
            super().__init__()
            self.datos = {}

        def _de(self, prueba):
            return self.datos.setdefault(prueba.id(), {"ok": True, "subcasos": []})

        def startTest(self, prueba):
            super().startTest(prueba)
            self._de(prueba)

        def addError(self, prueba, err):
            super().addError(prueba, err)
            self._de(prueba).update({"ok": False}, **describir(err))

        def addFailure(self, prueba, err):
            super().addFailure(prueba, err)
            self._de(prueba).update({"ok": False}, **describir(err))

        def addSubTest(self, prueba, sub, err):
            super().addSubTest(prueba, sub, err)
            if err is not None:
                d = self._de(prueba)
                d["ok"] = False
                detalle = describir(err)
                detalle["caso"] = sub._subDescription()
                d["subcasos"].append(detalle)
                for clave in ("tipo", "mensaje", "donde"):
                    d.setdefault(clave, detalle[clave])

        def addSkip(self, prueba, razon):
            super().addSkip(prueba, razon)
            self._de(prueba).update({"ok": False, "tipo": "Omitida", "mensaje": razon})

    resultado = Resultado()
    cargador = unittest.TestLoader()
    for ident in ids:
        try:
            suite = cargador.loadTestsFromName(ident)
        except Exception as e:  # El módulo de pruebas no pudo importar tu código.
            resultado.datos[ident] = {"ok": False, "tipo": type(e).__name__, "mensaje": str(e)[:700],
                                      "donde": donde(e.__traceback__), "subcasos": []}
            continue
        suite.run(resultado)
    for ident in ids:  # Si el módulo de pruebas no pudo importarse, unittest la informa con otro id.
        if ident not in resultado.datos:
            fallida = next((v for k, v in resultado.datos.items() if k.startswith("unittest.loader")), None)
            resultado.datos[ident] = fallida or {"ok": False, "tipo": "NoEncontrada", "mensaje": "No se encontró la prueba.",
                                                "subcasos": []}
    with open(salida, "w", encoding="utf-8") as archivo:
        json.dump({k: v for k, v in resultado.datos.items() if k in ids}, archivo, ensure_ascii=False)


def correr_pruebas(ids):
    """Corre las pruebas en otro proceso, sin API_KEY y con tiempo máximo. Devuelve (resultados, salida, error)."""
    entorno = {k: v for k, v in os.environ.items() if k != "API_KEY"}
    entorno.update({"PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
    fd, ruta = tempfile.mkstemp(prefix="origami-pruebas-", suffix=".json")
    os.close(fd)
    try:
        proceso = subprocess.run([sys.executable, str(RAIZ / "comprobar.py"), "__pruebas__", ruta] + list(ids),
                                 cwd=str(RAIZ), env=entorno, capture_output=True, text=True, encoding="utf-8",
                                 errors="replace", timeout=SEGUNDOS_PRUEBAS, shell=False)
        salida = (proceso.stdout + proceso.stderr).strip()
        try:
            with open(ruta, encoding="utf-8") as archivo:
                datos = json.load(archivo)
        except (OSError, ValueError):
            return None, sin_claves(salida, 20000), "Las pruebas no pudieron terminar."
        # Ni la terminal ni .origami muestran una clave, aunque esté escrita en el código de la región.
        return sin_claves(datos, 20000), sin_claves(salida, 20000), None
    except subprocess.TimeoutExpired:
        return None, "", "Las pruebas tardaron más de {} s. ¿Hay un ciclo que no termina?".format(SEGUNDOS_PRUEBAS)
    finally:
        try:
            os.unlink(ruta)
        except OSError:
            pass


# --- Comprobar un microdesafío --------------------------------------------------------
def nombre_conocido(reto, fallo):
    """Si el fallo es un NameError de un nombre que la región crea o usa: de dónde sale y cómo crearlo (D-121)."""
    if fallo.get("tipo") != "NameError":
        return None
    nombre = re.search(r"name '(\w+)'", fallo.get("mensaje") or "")
    return ((reto or {}).get("nombres") or {}).get(nombre.group(1)) if nombre else None


def explicar(fallo, reto=None):
    """Una explicación breve en español del tipo de error. reto: su mapa, para explicar de dónde sale cada nombre."""
    tipo, mensaje = fallo.get("tipo"), fallo.get("mensaje") or ""
    if tipo == "NotImplementedError":
        return "Una región todavía tiene raise NotImplementedError."
    if tipo == "NameError":
        nombre = re.search(r"name '(\w+)'", mensaje)
        nombre = nombre.group(1) if nombre else ""
        origen = nombre_conocido(reto, fallo)
        if origen:
            return "Python no conoce el nombre {}. {}".format(nombre, origen["origen"])
        return "Python no conoce el nombre {}: ¿lo creaste dentro de tu región? ¿Está bien escrito?".format(nombre)
    if tipo == "KeyError":
        return "Se buscó la clave {} y no existe en ese diccionario.".format(mensaje)
    if tipo == "AssertionError":
        primera = mensaje.splitlines()[0] if mensaje else ""
        comparacion = re.match(r"^(.{1,160}?) != (.{1,160}?)(?: : (.+))?$", primera)
        if comparacion:
            recibido, esperado, nota = comparacion.groups()
            if nota and not nota.endswith((".", "?", "!", ")")):
                nota += "."
            return "Esperaba {}; recibí {}.{}".format(esperado, recibido, " " + nota if nota else "")
        ultima = mensaje.splitlines()[-1].strip() if mensaje else ""
        if not ultima:
            return "El resultado no es el esperado."
        return ultima if ultima.endswith((".", "?", "!", ")")) else ultima + "."
    if tipo == "ErrorProveedor":
        return "El proveedor informó un fallo: " + mensaje
    return "{}: {}".format(tipo, mensaje.splitlines()[0] if mensaje else "")


def agrupar_fallas(malas):
    """Agrupa las comprobaciones que fallan por la misma causa: misma explicación y misma línea."""
    grupos = {}
    for f in malas:
        w = f.get("donde") or {}
        grupos.setdefault((f.get("explicacion"), w.get("archivo"), w.get("linea")), []).append(f)
    return list(grupos.values())


def comparar_con_anterior(anterior, filas):
    """Qué cambió desde la comprobación anterior: cuántas pasaban y cuáles empezaron o dejaron de pasar (D-121)."""
    previas = {f.get("prueba"): f.get("ok") for f in anterior.get("evidencia") or [] if isinstance(f, dict)}
    if not previas or anterior.get("total") != len(filas):
        return None, None
    antes = {"pasan": anterior.get("pasan", 0), "total": anterior["total"]}
    cambios = {"ahora_pasan": [f["que"] for f in filas if f["ok"] and previas.get(f["prueba"]) is False],
               "dejaron": [f["que"] for f in filas if not f["ok"] and previas.get(f["prueba"]) is True]}
    return antes, cambios


def comprobar_reto(clave, mapa, resultados, silencioso=False, por_recuperacion=False, extra=False):
    """Comprueba un microdesafío (o, con extra=True, un ejercicio extra). Devuelve (código de salida, resumen)."""
    reto = mapa["extras"][clave] if extra else mapa["retos"][clave]
    nombre = "Extra {}".format(clave) if extra else "{}.{}".format(reto["etapa"], clave.split(".")[1])
    comando = "python comprobar.py extra {}".format(clave) if extra else "python comprobar.py {}".format(clave)
    destino = resultados.setdefault("extras", {}) if extra else resultados["retos"]
    previo = destino.get(clave) or {}
    registro = dict(previo)
    registro.update({"reto": clave, "titulo": reto["titulo"]})
    salida_texto = []

    def decir(texto=""):
        if not silencioso:
            print(texto)

    decir()
    decir(negrita("{} · {}".format(nombre, reto["titulo"])))

    sintaxis = errores_de_sintaxis((reto["archivo"],) if extra else ARCHIVOS_TODO)
    estado, region = estado_region(reto)
    if sintaxis:
        decir(rojo("{} Tu archivo {} no es Python válido todavía.".format(T.mal, sintaxis["archivo"])))
        decir("   Línea {}: {}".format(sintaxis["linea"], sintaxis["codigo"]))
        if sintaxis.get("columna"):
            decir("   {}^".format(" " * (len("Línea {}: ".format(sintaxis["linea"])) + max(0, sintaxis["columna"] - 1))))
        decir("   Python dice: {}. Revisa paréntesis, comillas, dos puntos y sangría.".format(sintaxis["mensaje"]))
        registro["ultimo"] = {"fecha": ahora(), "ok": False, "sintaxis": sintaxis, "pruebas": []}
        if region is not None and not sin_empezar(region):
            h = huella(region["cuerpo"])
            if h != previo.get("huella"):
                registro["intentos"] = previo.get("intentos", 0) + 1
                registro["fallos_seguidos"] = previo.get("fallos_seguidos", 0) + 1
                registro["huella"] = h
        registro["estado"] = "en_curso" if region is not None and not sin_empezar(region) else registro.get("estado", "sin_empezar")
        destino[clave] = registro
        return 1, registro

    if estado == "sin_marcas":
        decir(rojo("{} No encuentro tu región en {} · {}().".format(T.mal, reto["archivo"], reto["funcion"])))
        decir("   Las marcas «# >>> TODO {0}» y «# <<< TODO {0}» sirven para ubicar tu parte: no las borres.".format(reto["region"]))
        decir("   Si las borraste, vuelve a escribirlas: el visor de la página muestra dónde van.")
        registro["ultimo"] = {"fecha": ahora(), "ok": False, "sin_marcas": True, "pruebas": []}
        destino[clave] = registro
        return 4, registro

    lineas_region = "{} · {}() · tu región entre las líneas {} y {}".format(
        reto["archivo"], reto["funcion"], region["marca_inicio"], region["marca_fin"])
    decir(gris(lineas_region))

    pendientes = []
    for req in reto["requiere"]:
        estado_req, _ = estado_region(mapa["retos"][req])
        if estado_req != "modificada":
            pendientes.append(req)
    if pendientes:
        decir(amarillo("{} Esta comprobación necesita {} y todavía no lo empezaste.".format(
            T.pausa, ", ".join("{}.{}".format(reto["etapa"], p.split(".")[1]) for p in pendientes))))
        decir("   Hazlo primero: python comprobar.py {}".format(pendientes[0]))
        return 4, registro

    if estado == "sin_empezar":
        decir(amarillo("{} Todavía no empezaste esta región.".format(T.pausa)))
        decir("   Abre {} en tu editor, busca «# >>> TODO {}» dentro de {}() y".format(reto["archivo"], reto["region"], reto["funcion"]))
        decir("   reemplaza la línea raise NotImplementedError(...) por tu código. Guarda y vuelve a ejecutar:")
        decir("   " + comando)
        registro.setdefault("intentos", 0)
        registro["estado"] = "sin_empezar"
        destino[clave] = registro
        return 4, registro

    evidencia = reto["evidencia"]
    contexto = [dict(p, de=req) for req in reto["requiere"] for p in mapa["retos"][req]["evidencia"]]
    contexto += list(reto.get("contexto", []))
    ids = [p["prueba"] for p in evidencia] + [p["prueba"] for p in contexto]
    datos, salida, error = correr_pruebas(ids)
    if error:
        decir(rojo("{} {}".format(T.mal, error)))
        if salida:
            decir(gris("   " + salida.splitlines()[-1][:300]))
        datos = {}

    marcador = marcador_restante(region)

    def fila(prueba):
        d = (datos or {}).get(prueba["prueba"]) or {"ok": False, "tipo": "SinResultado", "mensaje": error or ""}
        item = {"prueba": prueba["prueba"], "que": prueba["que"], "ok": bool(d.get("ok")), "concepto": prueba.get("concepto")}
        if not item["ok"]:
            item.update({"tipo": d.get("tipo"), "explicacion": explicar(d, reto), "donde": d.get("donde"),
                         "si_falla": prueba.get("si_falla"), "subcasos": [s.get("caso") for s in d.get("subcasos", [])][:6]})
            conocido = nombre_conocido(reto, d)
            if conocido:  # La pista de la prueba hablaría de lo que esa prueba mide, no del nombre que falta.
                item["si_falla"] = conocido["pista"]
            if marcador and d.get("tipo") == "NotImplementedError" and reto["funcion"] in (d.get("mensaje") or ""):
                # Escribió su código pero dejó el marcador: la pista de la prueba hablaría de otra cosa (D-121).
                item["explicacion"] = ("Escribiste tu código, pero la línea raise NotImplementedError(...) sigue en tu región "
                                       "(línea {}). Python se detiene ahí y nunca usa lo que escribiste.".format(marcador))
                item["si_falla"] = "Borra la línea {} de {}: tu código ocupa su lugar.".format(marcador, reto["archivo"])
                item["marcador"] = marcador
            if d.get("tipo") == "AssertionError":
                item["detalle"] = (d.get("mensaje") or "")[:400]
        if prueba.get("de"):
            item["de"] = prueba["de"]
        return item

    filas_evidencia = [fila(p) for p in evidencia]
    filas_contexto = [fila(p) for p in contexto]
    pasan = sum(1 for f in filas_evidencia if f["ok"])
    contexto_ok = all(f["ok"] for f in filas_contexto)
    superado = bool(datos) and pasan == len(filas_evidencia) and contexto_ok

    def detalle(f):
        decir("      Qué pasó: {}".format(f["explicacion"]))
        if f.get("donde"):
            w = f["donde"]
            decir("      Dónde: {}, línea {}, en {}(): {}".format(w["archivo"], w["linea"], w["funcion"], w["codigo"]))
        if f.get("subcasos"):
            decir("      Casos que fallan: {}".format(", ".join(f["subcasos"])))
        decir(gris("      Pista: {}".format(f["si_falla"])))
        if f.get("concepto") in mapa.get("conceptos", {}):
            decir(gris("      Repasa en la página: {}".format(mapa["conceptos"][f["concepto"]])))

    # La misma causa (un nombre que no existe, el marcador que quedó) se explica una sola vez (D-121).
    grupos = agrupar_fallas([f for f in filas_evidencia if not f["ok"]])
    causa_de = {id(f): i for i, g in enumerate(grupos, start=1) for f in g}
    decir()
    decir("Tu parte")
    for f in filas_evidencia:
        nota = gris("  · causa {}".format(causa_de[id(f)])) if not f["ok"] and len(grupos) > 1 else ""
        decir("  {} {}{}".format(verde(T.ok) if f["ok"] else rojo(T.mal), f["que"], nota))
        if not f["ok"] and len(grupos) == 1 and len(grupos[0]) == 1:
            detalle(f)
    if len(grupos) == 1 and len(grupos[0]) > 1:
        decir("    Una sola causa para las {} que fallan:".format(len(grupos[0])))
        detalle(grupos[0][0])
    elif len(grupos) > 1:
        for i, g in enumerate(grupos, start=1):
            decir("    Causa {} de {}{}".format(i, len(grupos), " · empieza por esta" if i == 1 else ""))
            detalle(g[0])
    if filas_contexto:
        decir("Lo que ya funcionaba (no debe romperse)")
        grupos = {}
        for f in filas_contexto:
            grupos.setdefault(f.get("de") or "contexto", []).append(f)
        for grupo, fs in grupos.items():
            buenas = sum(1 for f in fs if f["ok"])
            etiqueta = "{}.{}".format(reto["etapa"], grupo.split(".")[1]) if grupo != "contexto" else "Código preparado"
            marca = verde(T.ok) if buenas == len(fs) else rojo(T.mal)
            decir("  {} {} · {} de {}".format(marca, etiqueta, buenas, len(fs)))
            for f in fs:
                if not f["ok"]:
                    decir("      {} {}: {}".format(rojo(T.mal), f["que"], f["explicacion"]))

    h = huella(region["cuerpo"])
    nuevo_intento = h != previo.get("huella") and not por_recuperacion
    if nuevo_intento:
        registro["intentos"] = previo.get("intentos", 0) + 1
        registro["fallos_seguidos"] = 0 if superado else previo.get("fallos_seguidos", 0) + 1
    registro.setdefault("intentos", previo.get("intentos", 0))
    registro.setdefault("fallos_seguidos", previo.get("fallos_seguidos", 0))
    registro["huella"] = h
    recuperado = previo.get("recuperado")
    if superado and recuperado and recuperado.get("huella") == h:
        registro["estado"] = "al_dia_por_checkpoint"
    else:
        registro["estado"] = "superado" if superado else "en_curso"
    antes, cambios = comparar_con_anterior(previo.get("ultimo") or {}, filas_evidencia)
    registro["ultimo"] = {"fecha": ahora(), "ok": superado, "pasan": pasan, "total": len(filas_evidencia),
                          "contexto_ok": contexto_ok, "evidencia": filas_evidencia, "contexto": filas_contexto,
                          "nuevo_intento": nuevo_intento}
    if antes:
        registro["ultimo"].update({"antes": antes, "cambios": cambios})
    if superado and not previo.get("superado_en"):
        registro["superado_en"] = ahora()
    destino[clave] = registro

    decir()
    if superado:
        decir(verde(negrita("{} {} superado.".format(T.ok, nombre))))
        if registro["estado"] == "al_dia_por_checkpoint":
            decir(gris("   Esta región es la del checkpoint que recuperaste."))
    else:
        texto = "{} de {} comprobaciones de tu parte pasan.".format(pasan, len(filas_evidencia))
        if pasan == len(filas_evidencia) and not contexto_ok:
            texto = "Tu parte pasa, pero se rompió algo que ya funcionaba."
        decir(rojo("{} {} Todavía no está superado.".format(T.mal, texto)))
        if antes and (antes["pasan"] != pasan or cambios["ahora_pasan"] or cambios["dejaron"]):
            decir(gris("   Desde tu comprobación anterior: {} de {} → {} de {}.".format(antes["pasan"], antes["total"], pasan, len(filas_evidencia))))
            for que in cambios["ahora_pasan"]:
                decir(verde("   {} Ahora pasa: {}".format(T.ok, que)))
            for que in cambios["dejaron"]:
                decir(rojo("   {} Dejó de pasar: {}".format(T.mal, que)))
        if not nuevo_intento and previo.get("huella") == h:
            decir(gris("   Es el mismo código que tu intento anterior: no cuenta como intento nuevo."))
        if registro.get("intentos", 0) >= 1:
            decir(gris("   Intento {}. En la página ya puedes ver la solución de esta región.".format(registro["intentos"])))
        if registro.get("fallos_seguidos", 0) >= 2 and not extra:
            decir(amarillo("   Si quieres más apoyo, en la página puedes pasar a la ruta «Con huecos»."))
    return (0 if superado else 1), registro


def siguiente_paso(clave, mapa, resultados):
    etapa = clave.split(".")[0]
    retos = mapa["etapas"][etapa]["retos"]
    for r in retos:
        if resultados["retos"].get(r, {}).get("estado") not in ("superado", "al_dia_por_checkpoint"):
            return "Siguiente: python comprobar.py {}".format(r)
    return "{} completo. Observa al agente con tu código: python comprobar.py ver {}".format(
        mapa["etapas"][etapa]["id"], etapa)


def cmd_comprobar(objetivo):
    mapa = cargar_mapa()
    m = RE_RETO.match(objetivo)
    etapa = m.group(1)
    if etapa not in mapa["etapas"]:
        print("W0{} todavía no tiene microdesafíos en esta versión de ORIGAMI: por ahora solo W01.".format(etapa))
        print("Puedes ejecutar al agente de esa etapa con: python agent.py --step {} --mock".format(etapa))
        return 2
    retos = [objetivo] if m.group(2) else mapa["etapas"][etapa]["retos"]
    for clave in retos:
        if clave not in mapa["retos"]:
            print("No existe el microdesafío {}. Los de W0{} son: {}.".format(
                objetivo, etapa, ", ".join(mapa["etapas"][etapa]["retos"])))
            return 2
    resultados = leer_resultados()
    codigo = 0
    inicio_actividad = empezar_actividad("comprobar", objetivo)
    try:
        for clave in retos:
            codigo, _ = comprobar_reto(clave, mapa, resultados)
            guardar_resultados(resultados)
            if codigo != 0:
                break
    finally:
        terminar_actividad("comprobar", objetivo, codigo, inicio_actividad)
    print()
    if codigo == 0:
        print(siguiente_paso(retos[-1], mapa, resultados))
    elif codigo == 1:
        print("Corrige, guarda y vuelve a ejecutar:  python comprobar.py {}".format(clave))
    print(gris("Tu progreso está en la página: se actualiza sola."))
    return codigo


def cmd_extra(numero):
    """El ejercicio extra N (opcional): se comprueba igual que un microdesafío, pero no cuenta para el progreso."""
    mapa = cargar_mapa()
    clave = str(numero)
    extras = mapa.get("extras") or {}
    if clave not in extras:
        print("No existe el ejercicio extra {}. {}".format(clave, "Los que hay: " + ", ".join(sorted(extras)) + "."
                                                            if extras else "Esta versión de ORIGAMI no tiene ejercicios extra."))
        return 2
    resultados = leer_resultados()
    codigo = 0
    objetivo = "extra-{}".format(clave)
    inicio_actividad = empezar_actividad("comprobar", objetivo)
    try:
        codigo, _ = comprobar_reto(clave, mapa, resultados, extra=True)
        guardar_resultados(resultados)
    finally:
        terminar_actividad("comprobar", objetivo, codigo, inicio_actividad)
    print()
    if codigo == 0:
        print("Es un ejercicio opcional: no cambia tu progreso de W01.")
    elif codigo == 1:
        print("Corrige, guarda y vuelve a ejecutar:  python comprobar.py extra {}".format(clave))
    print(gris("Tu resultado está en la página, en el cierre de W01: se actualiza solo."))
    return codigo


# --- Entorno ---------------------------------------------------------------------------
def _estado_puerto(puerto):
    """¿Está libre el puerto del servidor, lo usa ORIGAMI o lo usa otro programa? No inicia nada."""
    try:
        with socket.create_connection(("127.0.0.1", puerto), timeout=0.5):
            pass
    except OSError:
        return "libre"
    import http.client
    try:
        conexion = http.client.HTTPConnection("127.0.0.1", puerto, timeout=2)
        conexion.request("GET", "/api/salud", headers={"Host": "127.0.0.1:{}".format(puerto)})
        respuesta = conexion.getresponse()
        datos = json.loads(respuesta.read(4096) or b"{}")
        conexion.close()
        if isinstance(datos, dict) and datos.get("origami") == "servidor-local":
            return "origami"
    except (OSError, ValueError, http.client.HTTPException):
        pass
    return "ocupado"


def diagnostico():
    """Las comprobaciones del entorno: cada una con su estado, qué se comprobó y cómo resolverla."""
    filas = []

    def fila(estado, que, como=None):
        filas.append({"estado": estado, "que": que, "como": como})

    version = sys.version.split()[0]
    fila("OK" if sys.version_info >= VERSION_MINIMA else "FALLA", "Python {} (se necesita 3.11 o más nuevo)".format(version),
         None if sys.version_info >= VERSION_MINIMA else "Instala Python 3.11 o más nuevo desde python.org y vuelve a ejecutar.")
    faltan_modulos = []
    for modulo in MODULOS:
        try:
            importlib.import_module(modulo)
        except ImportError:
            faltan_modulos.append(modulo)
    fila("FALLA" if faltan_modulos else "OK",
         "Dependencias: solo la biblioteca estándar de Python; no hay nada que instalar con pip" if not faltan_modulos
         else "A tu Python le faltan módulos de la biblioteca estándar: " + ", ".join(faltan_modulos),
         "Reinstala Python desde python.org (algunas distribuciones de Linux separan módulos en paquetes aparte)."
         if faltan_modulos else None)
    faltan = [r for r in REQUERIDOS if not (RAIZ / r).is_file()]
    fila("FALLA" if faltan else "OK",
         "Archivos del repositorio completos ({} comprobados)".format(len(REQUERIDOS)) if not faltan
         else "Faltan archivos del repositorio: " + ", ".join(faltan),
         "Vuelve a clonar el repositorio (git clone …) o descarga el ZIP completo." if faltan else None)
    try:
        leer_checkpoints()
        fila("OK", "Soluciones de cada etapa completas, para python comprobar.py recuperar N (w01 a w06)")
    except (OSError, ValueError) as e:
        fila("FALLA", "No puedo leer las soluciones de cada etapa: {}".format(e),
             "Vuelve a clonar el repositorio (git clone …) o descarga el ZIP completo.")
    try:
        ORIGAMI.mkdir(exist_ok=True)
        prueba = ORIGAMI / ".prueba-escritura"
        prueba.write_text("ok", encoding="utf-8")
        prueba.unlink()
        fila("OK", "La carpeta .origami/ se puede escribir (ahí quedan tus resultados; no va a Git)")
    except OSError as e:
        fila("FALLA", "No puedo escribir en .origami/: {}".format(e.strerror or e),
             "Trabaja en una carpeta tuya (por ejemplo, Documentos), no en una de solo lectura.")
    entorno = {k: v for k, v in os.environ.items() if k != "API_KEY"}
    entorno["PYTHONIOENCODING"] = "utf-8"
    import infra

    try:
        proceso = subprocess.run([sys.executable, str(RAIZ / "agent.py"), "--check"], cwd=str(RAIZ), env=entorno,
                                 capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, shell=False)
        lineas = [infra.limpiar(l, 300) for l in (proceso.stdout + proceso.stderr).splitlines() if l.strip()]
        codigo = proceso.returncode
    except (OSError, subprocess.TimeoutExpired) as e:
        lineas, codigo = ["FALLA · no pude ejecutar agent.py --check: {}".format(e)], 1
    for linea in lineas:
        m = re.match(r"^(OK|FALLA)\s*·\s*(.+)$", linea)
        if m and not m.group(2).startswith("Python "):
            fila(m.group(1), m.group(2), None if m.group(1) == "OK" else "Vuelve a clonar el repositorio: el catálogo o los datos del simulador están dañados.")
    if not (codigo == 0 and any("CHECK OK" in l for l in lineas)):
        fila("FALLA", "python agent.py --check terminó con el código {}".format(codigo),
             "Lee el detalle de arriba; si no se entiende, pide ayuda con esa salida.")
    plataforma = cargar_plataforma()
    if plataforma["url"]:
        fila("OK", "Plataforma configurada: {} (el servidor solo responde a esa página)".format(plataforma["url"]))
    for problema in plataforma["problemas"]:
        fila("FALLA", problema, "Este dato lo completa quien facilita el taller en plataforma.json. Avísale.")
    puerto = _estado_puerto(PUERTO_SERVIDOR)
    if puerto == "libre":
        fila("OK", "El puerto {} está libre: el servidor local podrá usarlo".format(PUERTO_SERVIDOR))
    elif puerto == "origami":
        fila("OK", "El servidor local de ORIGAMI ya está corriendo en el puerto {}".format(PUERTO_SERVIDOR))
    else:
        fila("AVISO", "El puerto {} lo usa otro programa".format(PUERTO_SERVIDOR),
             "Inicia el servidor con: python visualizer/server.py --puerto 8766 y conecta la página con el enlace que imprime.")
    fila("OK", "Modo simulado: no necesita clave de API ni internet")
    return filas, lineas, codigo


def cmd_entorno():
    print(negrita("Preparación · comprobar el entorno"))
    print(gris("Python, archivos, configuración, catálogo y puerto del servidor. Sin red, sin clave y sin tu código."))
    print()
    inicio_actividad = empezar_actividad("entorno")
    ok = False
    try:
        filas, lineas, codigo = diagnostico()
        for f in filas:
            marca = verde(T.ok) if f["estado"] == "OK" else rojo(T.mal) if f["estado"] == "FALLA" else amarillo("!")
            print("  {} {:<5} · {}".format(marca, f["estado"], f["que"]))
            if f["como"]:
                print(gris("            → " + f["como"]))
        ok = all(f["estado"] != "FALLA" for f in filas)
        resultados = leer_resultados()
        resultados["entorno"] = {"ok": ok, "fecha": ahora(), "python": sys.version.split()[0], "comprobaciones": filas,
                                 "salida": ["{} · {}".format(f["estado"], f["que"]) for f in filas], "codigo_salida": codigo}
        guardar_resultados(resultados)
    finally:
        terminar_actividad("entorno", None, 0 if ok else 1, inicio_actividad)
    print()
    print(verde("{} Entorno listo. Siguiente paso: inicia el servidor local con python visualizer/server.py".format(T.ok)) if ok
          else rojo("{} El entorno tiene fallas: resuelve las líneas marcadas con FALLA y vuelve a ejecutar.".format(T.mal)))
    return 0 if ok else 1


# --- Soluciones de cada etapa (checkpoints) -------------------------------------------------
def empaquetar_checkpoints(carpeta):
    """El texto de checkpoints.dat a partir de la carpeta checkpoints/ (lo usa el generador de la copia)."""
    datos = {etapa: {a: (Path(carpeta) / etapa / a).read_text(encoding="utf-8") for a in ARCHIVOS_TODO}
             for etapa in ETAPAS_CHECKPOINT}
    extra = Path(carpeta) / "extra"
    if extra.is_dir():
        datos["extra"] = {a: (extra / a).read_text(encoding="utf-8") for a in ARCHIVOS_EXTRA if (extra / a).is_file()}
    crudo = json.dumps(datos, ensure_ascii=False, sort_keys=True).encode("utf-8")
    cuerpo = base64.b64encode(zlib.compress(crudo, 9)).decode("ascii")
    return CABECERA_PAQUETE + "\n".join(cuerpo[i:i + 76] for i in range(0, len(cuerpo), 76)) + "\n"


def leer_checkpoints(raiz=RAIZ):
    """{etapa: {archivo: texto}} de las seis etapas. Lanza OSError o ValueError si faltan o están dañadas."""
    raiz = Path(raiz)
    carpeta = raiz / "checkpoints"
    if carpeta.is_dir() and not carpeta.is_symlink():
        datos = {}
        for etapa in ETAPAS_CHECKPOINT:
            datos[etapa] = {}
            for archivo in ARCHIVOS_TODO:
                ruta = carpeta / etapa / archivo
                if ruta.is_symlink() or not ruta.is_file() or ruta.stat().st_size > TOPE_PAQUETE:
                    raise ValueError("checkpoints/{}/{} falta o no es un archivo normal".format(etapa, archivo))
                datos[etapa][archivo] = ruta.read_text(encoding="utf-8")
        extra = carpeta / "extra"
        if extra.is_dir() and not extra.is_symlink():
            datos["extra"] = {}
            for archivo in ARCHIVOS_EXTRA:
                ruta = extra / archivo
                if ruta.is_file() and not ruta.is_symlink() and ruta.stat().st_size <= TOPE_PAQUETE:
                    datos["extra"][archivo] = ruta.read_text(encoding="utf-8")
        return datos
    paquete = raiz / PAQUETE_CHECKPOINTS
    if paquete.is_symlink() or not paquete.is_file():
        raise FileNotFoundError("No encuentro {}".format(PAQUETE_CHECKPOINTS))
    if paquete.stat().st_size > TOPE_PAQUETE:
        raise ValueError("{} es demasiado grande".format(PAQUETE_CHECKPOINTS))
    try:
        texto = paquete.read_text(encoding="utf-8")
        cuerpo = "".join(l.strip() for l in texto.splitlines() if l.strip() and not l.startswith("#"))
        descompresor = zlib.decompressobj()
        crudo = descompresor.decompress(base64.b64decode(cuerpo, validate=True), TOPE_DESCOMPRIMIDO)
        if descompresor.unconsumed_tail or not descompresor.eof:
            raise ValueError("incompleto o demasiado grande")
        datos = json.loads(crudo.decode("utf-8"))
    except (ValueError, zlib.error) as e:
        raise ValueError("{} está dañado: {}".format(PAQUETE_CHECKPOINTS, e)) from None
    if not isinstance(datos, dict) or any(not isinstance(datos.get(etapa), dict)
                                          or any(not isinstance(datos[etapa].get(a), str) for a in ARCHIVOS_TODO)
                                          for etapa in ETAPAS_CHECKPOINT):
        raise ValueError("{} no tiene las seis etapas".format(PAQUETE_CHECKPOINTS))
    return datos


def leer_checkpoint(etapa, archivo, raiz=RAIZ):
    """El texto de agent.py o provider.py resuelto hasta la etapa (w01 … w06)."""
    if etapa not in ETAPAS_CHECKPOINT or archivo not in ARCHIVOS_TODO:
        raise ValueError("Checkpoint no permitido: {}/{}".format(etapa, archivo))
    return leer_checkpoints(raiz)[etapa][archivo]


def leer_solucion_extra(archivo, raiz=RAIZ):
    """La solución del ejercicio extra (otro_proveedor.py). Lanza ValueError si no está."""
    if archivo not in ARCHIVOS_EXTRA:
        raise ValueError("Archivo extra no permitido: {}".format(archivo))
    texto = (leer_checkpoints(raiz).get("extra") or {}).get(archivo)
    if not isinstance(texto, str):
        raise ValueError("No está la solución del ejercicio extra")
    return texto


# --- Recuperar un checkpoint ---------------------------------------------------------------
def cmd_recuperar(etapa, sin_preguntar=False):
    try:
        solucion = {a: leer_checkpoint("w0{}".format(etapa), a) for a in ARCHIVOS_TODO}
    except (OSError, ValueError) as e:
        print("No pude leer la solución de W0{}: {}. Vuelve a clonar el repositorio.".format(etapa, e))
        return 2
    respaldo = RAIZ / ".respaldos" / datetime.now().strftime("%Y%m%d-%H%M%S")
    print(negrita("Recuperar el checkpoint de W0{}".format(etapa)))
    print("Se reemplazan agent.py y provider.py por la solución de W0{} (checkpoint).".format(etapa))
    print("Antes se guarda una copia de tu código en {}/.".format(respaldo.relative_to(RAIZ).as_posix()))
    if not sin_preguntar:
        try:
            respuesta = input("¿Continuar? Escribe s y pulsa Enter: ")
        except (EOFError, KeyboardInterrupt):
            respuesta = ""
        if respuesta.strip().lower() not in ("s", "si", "sí"):
            print("Cancelado: no se cambió ningún archivo.")
            return 3
    while respaldo.exists():
        time.sleep(1)
        respaldo = RAIZ / ".respaldos" / datetime.now().strftime("%Y%m%d-%H%M%S")
    respaldo.mkdir(parents=True)
    for archivo in ARCHIVOS_TODO:
        shutil.copy2(RAIZ / archivo, respaldo / archivo)
    for archivo in ARCHIVOS_TODO:
        (RAIZ / archivo).write_text(solucion[archivo], encoding="utf-8", newline="\n")
    print(verde("{} Listo. Tu código anterior quedó en {}/.".format(T.ok, respaldo.relative_to(RAIZ).as_posix())))
    mapa = cargar_mapa()
    resultados = leer_resultados()
    for clave, reto in mapa["retos"].items():
        if int(clave.split(".")[0]) > int(etapa):
            continue
        region = region_de(reto)
        if region is None or sin_empezar(region):
            continue
        previo = resultados["retos"].get(clave) or {}
        previo["recuperado"] = {"huella": huella(region["cuerpo"]), "fecha": ahora(), "checkpoint": "w0{}".format(etapa)}
        resultados["retos"][clave] = previo
        comprobar_reto(clave, mapa, resultados, silencioso=True, por_recuperacion=True)
    guardar_resultados(resultados)
    print("Tu progreso en la página muestra esas partes como «al día por checkpoint».")
    return 0


def esqueleto(texto, archivo):
    """El archivo con todas sus regiones TODO pendientes, como lo recibe el participante."""
    salida, region, funcion = [], None, "<módulo>"
    for linea in texto.splitlines():
        definicion = DEF.match(linea)
        if definicion and region is None:
            funcion = definicion.group("nombre")
        inicio, fin = INICIO_TODO.match(linea), FIN_TODO.match(linea)
        if inicio and region is None:
            region = inicio.group("etapa")
            salida.append(linea)
            mensaje = "TODO {}: completa la parte marcada en {}".format(region, funcion)
            salida.append("{}raise NotImplementedError({})".format(inicio.group("sangria"), json.dumps(mensaje, ensure_ascii=False)))
        elif fin and region is not None:
            region = None
            salida.append(linea)
        elif region is None:
            salida.append(linea)
    if region is not None:
        raise ValueError("{}: la región TODO {} no tiene marca de cierre".format(archivo, region))
    resultado = "\n".join(salida) + "\n"
    compile(resultado, archivo, "exec")
    return resultado


def cmd_reiniciar(sin_preguntar=False):
    """Vuelve a empezar: deja las regiones TODO pendientes y borra el progreso local. Guarda una copia antes."""
    nuevos = {}
    archivos = ARCHIVOS_TODO + tuple(a for a in ARCHIVOS_EXTRA if (RAIZ / a).is_file())
    for archivo in archivos:
        try:
            nuevos[archivo] = esqueleto((RAIZ / archivo).read_text(encoding="utf-8"), archivo)
        except (ValueError, SyntaxError) as e:
            print(rojo("{} No puedo reiniciar {}: {}".format(T.mal, archivo, e)))
            print("   Revisa que las marcas # >>> TODO y # <<< TODO estén completas, o usa: python comprobar.py recuperar 1")
            return 1
    respaldo = RAIZ / ".respaldos" / datetime.now().strftime("%Y%m%d-%H%M%S")
    print(negrita("Reiniciar · volver a empezar desde cero"))
    print("Todas las regiones TODO de {} vuelven a tener raise NotImplementedError,".format(" y ".join([", ".join(archivos[:-1]), archivos[-1]])))
    print("y se borra tu progreso local (.origami/: comprobaciones y corridas del agente).")
    print("Antes se guarda una copia de tu código en {}/.".format(respaldo.relative_to(RAIZ).as_posix()))
    if not sin_preguntar:
        try:
            respuesta = input("¿Continuar? Escribe s y pulsa Enter: ")
        except (EOFError, KeyboardInterrupt):
            respuesta = ""
        if respuesta.strip().lower() not in ("s", "si", "sí"):
            print("Cancelado: no se cambió ningún archivo.")
            return 3
    while respaldo.exists():
        time.sleep(1)
        respaldo = RAIZ / ".respaldos" / datetime.now().strftime("%Y%m%d-%H%M%S")
    respaldo.mkdir(parents=True)
    for archivo in archivos:
        shutil.copy2(RAIZ / archivo, respaldo / archivo)
    for archivo, texto in nuevos.items():
        (RAIZ / archivo).write_text(texto, encoding="utf-8")
    if ORIGAMI.is_dir() and not ORIGAMI.is_symlink():
        shutil.rmtree(ORIGAMI)
    print(verde("{} Listo: empiezas de nuevo. Tu código anterior quedó en {}/.".format(T.ok, respaldo.relative_to(RAIZ).as_posix())))
    print("Recarga la página si no se actualiza sola. Primer paso: python comprobar.py entorno")
    return 0


# --- Ver: ejecutar al agente y guardar sus eventos -----------------------------------------
CAMPOS_EVENTO = frozenset(("v", "seq", "ts", "t_ms", "modo", "escenario", "etapa", "concepto", "iteracion", "tipo",
                           "componente", "nodo", "resumen", "datos", "origen", "codigo"))
RE_TS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


def _forma_valida(evento, etapa, escenario, t_previo):
    """¿Tiene el evento exactamente la forma que emite infra.Traza.emitir en esta corrida?"""
    if set(evento) != CAMPOS_EVENTO:
        return "forma"
    if not (isinstance(evento["seq"], int) and isinstance(evento["t_ms"], int) and evento["t_ms"] >= t_previo):
        return "forma"
    if not (isinstance(evento["ts"], str) and RE_TS.match(evento["ts"])):
        return "forma"
    if evento["modo"] != "mock" or evento["escenario"] != escenario:
        return "forma"
    if not (isinstance(evento["componente"], str) and isinstance(evento["resumen"], str) and isinstance(evento["datos"], dict)):
        return "forma"
    codigo = evento["codigo"]
    if codigo is not None and not (isinstance(codigo, dict) and set(codigo) <= {"archivo", "funcion", "region"}):
        return "forma"
    return None


def _validar(linea, esperado, etapa, escenario="normal", t_previo=0):
    """Busca un evento del motor en la línea. Devuelve (evento, texto_del_programa, motivo_de_rechazo).

    Garantía limitada (sin tocar el motor): rechaza lo que no tiene la forma exacta de un evento de esta corrida
    o no sigue la secuencia. Un motivo «seq_repetido» indica que dos líneas dijeron ser el mismo evento:
    una de ellas la imprimió el programa, y el registro deja de ser confiable.
    """
    inicio, prefijo = 0, "@@ORIGAMI@@ "
    primero = linea.find(prefijo)
    if primero < 0:
        return None, linea, None
    motivo = "json_invalido"
    while True:
        i = linea.find(prefijo, inicio)
        if i < 0:
            return None, linea, motivo
        try:
            evento = json.loads(linea[i + len(prefijo):])
        except ValueError:
            inicio = i + 1
            continue
        antes = linea[:i]
        if not isinstance(evento, dict) or evento.get("v") != 1:
            return None, linea, "version"
        if evento.get("tipo") not in TIPOS:
            return None, linea, "tipo_desconocido"
        if evento.get("etapa") != etapa:
            return None, linea, "etapa"
        if isinstance(evento.get("seq"), int) and evento["seq"] < esperado and _forma_valida(evento, etapa, escenario, 0) is None:
            return None, linea, "seq_repetido"
        if evento.get("seq") != esperado:
            return None, linea, "seq"
        forma = _forma_valida(evento, etapa, escenario, t_previo)
        if forma:
            return None, linea, forma
        return evento, antes, None


def _limpiar_corridas():
    metas = sorted(p for p in EVENTOS.glob("*.meta.json") if RE_CORRIDA.match(p.name[:-len(".meta.json")]))
    for meta in metas[:-CORRIDAS_GUARDADAS]:
        ident = meta.name[:-len(".meta.json")]
        for ruta in (meta, EVENTOS / (ident + ".jsonl")):
            try:
                ruta.unlink()
            except OSError:
                pass


def cmd_ver(args):
    import infra
    import simulador

    if args.escenario not in simulador.ESCENARIOS:
        print("Escenario desconocido. Los escenarios son: {}.".format(", ".join(sorted(simulador.ESCENARIOS))))
        return 2
    etapa = "W0{}".format(args.etapa)
    ident = "{}-{}".format(datetime.now().strftime("%Y%m%dT%H%M%S"), os.getpid())
    EVENTOS.mkdir(parents=True, exist_ok=True)
    ruta_eventos = EVENTOS / (ident + ".jsonl")
    ruta_meta = EVENTOS / (ident + ".meta.json")
    argumentos = ["--step", str(args.etapa), "--mock", "--eventos", "--escenario", args.escenario,
                  "--presupuesto", str(args.presupuesto), "--personas", str(args.personas), "--modalidad", args.modalidad]
    comando = "python comprobar.py ver {}".format(args.etapa) + ("" if args.escenario == "normal" else " --escenario " + args.escenario)
    for nombre, base in (("presupuesto", 500), ("personas", 2), ("modalidad", "virtual")):
        if getattr(args, nombre) != base:
            comando += " --{} {}".format(nombre, getattr(args, nombre))
    if args.continuo:
        comando += " --continuo"
    meta = {"v": 1, "run": ident, "etapa": etapa, "comando": comando, "modo": "mock", "escenario": args.escenario,
            "parametros": {"presupuesto": args.presupuesto, "personas": args.personas, "modalidad": args.modalidad},
            "paso_a_paso": not args.continuo, "estado": "en_curso", "inicio": ahora(), "fin": None, "eventos": 0,
            "rechazadas": [], "lineas_programa": 0, "puerta": None, "codigo_salida": None, "incompleto": False}
    escribir_json(ruta_meta, meta)
    escribir_json(EVENTOS / "actual.json", {"run": ident})
    _limpiar_corridas()

    print(negrita("Observa al agente · {} en modo simulado".format(etapa)))
    print(gris("EJECUCIÓN SIMULADA — SIN MODELO DE IA REAL · escenario: {}".format(args.escenario)))
    if args.continuo:
        print(gris("Sin pausas. La página dibuja cada evento real a medida que llega."))
    else:
        print(gris("En cada pausa el agente se detiene de verdad: mira la página y pulsa Enter aquí para seguir."))
    print()

    entorno = {k: v for k, v in os.environ.items() if k != "API_KEY"}
    entorno.update({"PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
    proceso = subprocess.Popen([sys.executable, "-u", str(RAIZ / "agent.py")] + argumentos, cwd=str(RAIZ), env=entorno,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                               encoding="utf-8", errors="replace", shell=False)
    errores = []
    estado = {"en_pausa": False, "activo": 0.0, "agotado": False}
    candado = threading.Lock()

    def leer_errores():
        for linea in proceso.stderr:
            errores.append(linea)
            del errores[:-200]

    def vigilar():
        anterior = time.monotonic()
        while proceso.poll() is None:
            time.sleep(0.25)
            momento = time.monotonic()
            with candado:
                if not estado["en_pausa"]:
                    estado["activo"] += momento - anterior
                pasado = estado["activo"] > SEGUNDOS_ACTIVOS
            anterior = momento
            if pasado:
                estado["agotado"] = True
                proceso.kill()
                return

    threading.Thread(target=leer_errores, daemon=True).start()
    threading.Thread(target=vigilar, daemon=True).start()

    esperado, fin_recibido, interrumpida, t_previo = 1, False, False, 0
    try:
        with open(ruta_eventos, "a", encoding="utf-8") as registro:
            for linea in proceso.stdout:
                linea = linea.rstrip("\r\n")
                evento, antes, motivo = _validar(linea, esperado, etapa, args.escenario, t_previo)
                programa = antes if evento else linea
                if motivo:
                    meta["rechazadas"].append({"motivo": motivo, "texto": infra.limpiar(linea, 200)})
                    del meta["rechazadas"][50:]
                    if motivo == "seq_repetido":
                        meta["conflicto_seq"] = True
                if programa and programa.strip():
                    meta["lineas_programa"] += 1
                    print(gris("  [tu programa] ") + infra.limpiar(programa, 300))
                if not evento:
                    continue
                registro.write(json.dumps(infra.limpiar(evento, 100000), ensure_ascii=False) + "\n")
                registro.flush()
                esperado += 1
                t_previo = evento["t_ms"]
                meta["eventos"] += 1
                try:
                    infra._imprimir(evento)
                except Exception:  # La terminal nunca se cae por un evento que no sabe mostrar.
                    print("[{:>7} ms] {:<22} {}".format(evento.get("t_ms"), evento.get("tipo"), infra.limpiar(evento.get("resumen", ""), 200)))
                if evento["tipo"] == "run_finished":
                    fin_recibido = True
                if evento["tipo"] == "gate_waiting":
                    if args.continuo:
                        proceso.stdin.write("continuar\n")
                        proceso.stdin.flush()
                        continue
                    meta["puerta"] = {"seq": evento["seq"], "resumen": evento.get("resumen")}
                    meta["estado"] = "en_pausa"
                    escribir_json(ruta_meta, meta)
                    print()
                    print(amarillo("{} PAUSA · {}".format(T.pausa, evento.get("resumen"))))
                    print("  Mira la página: el diagrama se detuvo aquí. Pulsa Enter para continuar (Ctrl+C cancela).")
                    with candado:
                        estado["en_pausa"] = True
                    try:
                        input()
                    except EOFError:
                        print("No hay más entradas: la corrida se cancela en esta pausa.")
                        proceso.stdin.close()
                        continue
                    finally:
                        with candado:
                            estado["en_pausa"] = False
                    meta["puerta"] = None
                    meta["estado"] = "en_curso"
                    escribir_json(ruta_meta, meta)
                    proceso.stdin.write("continuar\n")
                    proceso.stdin.flush()
        proceso.wait()
    except KeyboardInterrupt:
        interrumpida = True
        proceso.kill()
        proceso.wait()
    except (BrokenPipeError, OSError):
        proceso.kill()
        proceso.wait()

    codigo = proceso.returncode
    meta["codigo_salida"] = codigo
    meta["fin"] = ahora()
    meta["puerta"] = None
    if interrumpida:
        meta["estado"] = "interrumpida"
    elif estado["agotado"]:
        meta["estado"] = "tiempo_agotado"
    else:
        meta["estado"] = ESTADO_CORRIDA.get(codigo, "error")
    meta["incompleto"] = not fin_recibido or bool(meta["rechazadas"])
    if not fin_recibido and errores:
        meta["error_proceso"] = infra.limpiar("".join(errores)[-3000:], 3000)
    escribir_json(ruta_meta, meta)

    print()
    if interrumpida:
        print(amarillo("Corrida interrumpida con Ctrl+C. El registro quedó incompleto y la página lo indica."))
        return 3
    if estado["agotado"]:
        print(rojo("Tiempo agotado: más de {} s de ejecución. Se detuvo el proceso.".format(SEGUNDOS_ACTIVOS)))
    elif codigo == 3:
        print(amarillo("Corrida cancelada en una pausa: no llegó el Enter. El registro quedó incompleto."))
    elif not fin_recibido:
        print(rojo("El agente terminó sin cerrar la corrida (código {}).".format(codigo)))
        if errores:
            print(gris(infra.limpiar("".join(errores)[-1200:], 1200)))
    if meta.get("conflicto_seq"):
        print("Registro guardado: .origami/eventos/{}.jsonl · {} evento(s); no todos son confiables.".format(ident, meta["eventos"]))
    else:
        print("Registro guardado: .origami/eventos/{}.jsonl · {} evento(s) reales del agente.".format(ident, meta["eventos"]))
    if meta.get("conflicto_seq"):
        print(rojo("{} Dos líneas dijeron ser el mismo evento: una la imprimió tu programa. Este registro no es confiable.".format(T.mal)))
        print("   Quita los print que imitan eventos (@@ORIGAMI@@) y vuelve a ejecutar.")
    elif meta["rechazadas"]:
        print(amarillo("{} línea(s) parecían eventos pero no lo eran: quedaron fuera del registro.".format(len(meta["rechazadas"]))))
    print(gris("En la página, la sección «Observa al agente» muestra esta corrida."))
    if codigo == 4:
        print("Falta completar un TODO: comprueba tus microdesafíos con python comprobar.py {}".format(args.etapa))
    return codigo if codigo in (0, 3, 4, 5) else 1


# --- Estado ---------------------------------------------------------------------------------
ETIQUETA = {"sin_empezar": "sin empezar", "en_curso": "en curso", "superado": "superado",
            "al_dia_por_checkpoint": "al día por checkpoint"}


def cmd_estado():
    mapa = cargar_mapa()
    resultados = leer_resultados()
    entorno = resultados.get("entorno")
    print(negrita("Tu progreso en ORIGAMI"))
    print("  Entorno: {}".format("listo" if entorno and entorno.get("ok") else
                                 "sin comprobar · python comprobar.py entorno" if not entorno else "con fallas"))
    for etapa, datos in mapa["etapas"].items():
        print("  {} · {}".format(datos["id"], datos["titulo"]))
        for clave in datos["retos"]:
            r = resultados["retos"].get(clave) or {}
            estado = r.get("estado") or "sin_empezar"
            marca = verde(T.ok) if estado in ("superado", "al_dia_por_checkpoint") else gris(T.punto)
            print("    {} {}.{} {} · {} · intentos: {}".format(marca, datos["id"], clave.split(".")[1],
                                                         mapa["retos"][clave]["titulo"], ETIQUETA[estado], r.get("intentos", 0)))
    for clave, extra in (mapa.get("extras") or {}).items():
        r = resultados["extras"].get(clave) or {}
        estado = r.get("estado") or "sin_empezar"
        marca = verde(T.ok) if estado == "superado" else gris(T.punto)
        print("  {} Extra {} {} · opcional · {} · intentos: {}".format(marca, clave, extra["titulo"],
                                                                      ETIQUETA.get(estado, estado), r.get("intentos", 0)))
    return 0


# --- Entrada --------------------------------------------------------------------------------
def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["__pruebas__"] and len(argv) >= 3:
        _ejecutar_pruebas_interno(argv[1], argv[2:])
        return 0
    _preparar_salida()
    T.configurar()
    if sys.version_info < VERSION_MINIMA:
        print("Se requiere Python 3.11 o superior; se encontró {}. Prueba con python3 o py -3.".format(
            sys.version.split()[0]))
        return 1
    parser = argparse.ArgumentParser(prog="comprobar.py", description="ORIGAMI · comprobar tu código y observar al agente.",
                                     formatter_class=argparse.RawDescriptionHelpFormatter,
                                     epilog="Ejemplos:\n  python comprobar.py entorno\n  python comprobar.py 1.1\n"
                                            "  python comprobar.py ver 1\n  python comprobar.py extra 1\n"
                                            "  python comprobar.py recuperar 1\n"
                                            "  python comprobar.py estado\n  python comprobar.py reiniciar")
    parser.add_argument("orden", help="entorno · N.M o N · ver · extra · recuperar · estado · reiniciar")
    parser.add_argument("etapa", nargs="?", type=int, choices=range(1, 7), metavar="N",
                        help="Etapa (1–6) para ver y recuperar; número del ejercicio para extra.")
    parser.add_argument("--continuo", action="store_true", help="ver: sin pausas.")
    parser.add_argument("--escenario", default="normal", help="ver: escenario del simulador.")
    parser.add_argument("--presupuesto", type=int, default=500, help="ver: MXN, de 1 a 10000.")
    parser.add_argument("--personas", type=int, default=2, choices=range(1, 11), metavar="1-10", help="ver: personas.")
    parser.add_argument("--modalidad", default="virtual", choices=("virtual", "presencial"), help="ver: modalidad.")
    parser.add_argument("--si", action="store_true", help="recuperar y reiniciar: no pedir confirmación.")
    if not argv:
        parser.print_help()
        print()
        return cmd_estado()
    args = parser.parse_args(argv)
    if not 1 <= args.presupuesto <= 10000:
        parser.error("--presupuesto debe estar entre 1 y 10000")
    if args.orden == "entorno":
        return cmd_entorno()
    if args.orden == "estado":
        return cmd_estado()
    if args.orden == "reiniciar":
        if args.etapa is not None:
            parser.error("reiniciar no lleva etapa: python comprobar.py reiniciar")
        return cmd_reiniciar(args.si)
    if args.orden == "extra":
        if args.etapa is None:
            parser.error("indica el ejercicio, por ejemplo: python comprobar.py extra 1")
        return cmd_extra(args.etapa)
    if args.orden in ("ver", "recuperar"):
        if args.etapa is None:
            parser.error("indica la etapa, por ejemplo: python comprobar.py {} 1".format(args.orden))
        return cmd_ver(args) if args.orden == "ver" else cmd_recuperar(args.etapa, args.si)
    if RE_RETO.match(args.orden):
        if args.etapa is not None:
            parser.error("para comprobar, escribe solo el microdesafío: python comprobar.py 1.1")
        return cmd_comprobar(args.orden)
    parser.error("no conozco «{}». Usa entorno, un microdesafío como 1.1, ver N, extra N, recuperar N, estado o reiniciar.".format(args.orden))


if __name__ == "__main__":
    sys.exit(main())
