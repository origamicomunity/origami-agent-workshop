"""Servidor local de ORIGAMI: lectura de lo que hace tu terminal (solo uso local, no es infraestructura de producción).

La terminal ejecuta, la página enseña (D-76, D-77). La página vive en la plataforma publicada (otro origen, HTTPS)
y lee, a través de este servidor, lo que dejó `python comprobar.py` en .origami/ (resultados, actividad y eventos),
el código de tus regiones TODO y los checkpoints. Este servidor no inicia procesos, no escribe archivos del
repositorio y no lee .env (D-75). Solo escribe su propio token en .origami/servidor.json al arrancar (D-106).

Seguridad (D-105 a D-107):
- Escucha solo en 127.0.0.1 y rechaza cualquier Host que no sea 127.0.0.1:PUERTO o localhost:PUERTO.
- CORS explícito: solo responde a los orígenes de plataforma.json (y a los que pases con --origen). Sin comodines.
- La API pide el token de la sesión en la cabecera X-Origami-Token. /api/salud no lo pide y no devuelve datos tuyos.
- Lista cerrada de rutas y de archivos; sin enlaces simbólicos; tamaño máximo por archivo; claves tachadas.

En el repositorio de facilitación existe además visualizer/facilitacion.py: si está, el servidor también sirve el
playground anterior en /playground, con sus rutas de ejecución. La copia del participante no lo incluye (D-78).

Uso:  python visualizer/server.py                (desde la raíz del repositorio)
      python visualizer/server.py --puerto 8766  (si el 8765 está ocupado)
      Abre el enlace que imprime: conecta la página de la plataforma con este servidor.
"""
import argparse
import ast
import json
import re
import secrets
import stat
import sys
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

AQUI = Path(__file__).resolve().parent
REPO = AQUI.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(AQUI))

import comprobar  # noqa: E402  (solo funciones puras para leer regiones; no ejecuta nada)
import infra  # noqa: E402  (constantes y patrones de claves; el servidor no lee .env)

try:
    import facilitacion  # Solo en el repositorio de facilitación.
except ImportError:
    facilitacion = None

Ejecucion = facilitacion.Ejecucion if facilitacion else None
Sesion = facilitacion.Sesion if facilitacion else None

# La lección vive en la plataforma (repositorio origami-agent-playground). Aquí solo hay datos de lectura.
ESTATICOS = dict(facilitacion.ESTATICOS) if facilitacion else {}
ARCHIVOS_TODO = ("agent.py", "provider.py")
ARCHIVOS_EXTRA = comprobar.ARCHIVOS_EXTRA  # El ejercicio extra de W01 (opcional, D-136).
VERSION_API = 1  # Contrato con la plataforma: si cambia de forma incompatible, sube este número.
RE_TOKEN = re.compile(r"^[0-9a-f]{32}$")
RE_CORRIDA = comprobar.RE_CORRIDA
RE_RETO = re.compile(r"^[1-6]\.[1-9]$")
RE_EXTRA = re.compile(r"^extra-([1-9])$")
MAX_EVENTOS = 3000
TOPE_REGISTRO = 2 * 1024 * 1024
TOPE_RESULTADOS = 256 * 1024
TOPE_META = 64 * 1024
TOPE_CODIGO = 512 * 1024
TOPE_ACTIVIDAD = 4 * 1024
SEGUNDOS_ACTIVIDAD = 120  # Una comprobación «en curso» más vieja que esto quedó interrumpida (Ctrl+C, terminal cerrada).
CLAVES = [re.compile(r"sk-or-v1-[0-9a-f]{64}"), re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
          re.compile(r"(Bearer\s+)[A-Za-z0-9_\-\.]{8,}")]


# --- Lectura segura ---------------------------------------------------------------------------
def tachar(texto):
    """Si alguien pega una clave en su código, la página (y el proyector) no la muestra."""
    for patron in CLAVES:
        texto = patron.sub(lambda m: (m.group(1) if m.groups() else "") + "[REDACTADO]", texto)
    return texto


def tachar_json(valor):
    """Tacha claves en cualquier texto de una estructura JSON (resultados de pruebas, eventos)."""
    return json.loads(tachar(json.dumps(valor, ensure_ascii=False)))


def abrir_seguro(ruta, base, tope):
    """Lee un archivo regular dentro de `base`, sin seguir enlaces simbólicos y con tamaño máximo.

    Devuelve el texto, o None si no existe. Lanza ValueError si no es un archivo permitido o es demasiado grande.
    """
    base = base.resolve()
    if ruta.parent.resolve() != base and base not in ruta.parent.resolve().parents:
        raise ValueError("Ruta fuera de la carpeta permitida.")
    try:
        info = ruta.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("No es un archivo normal.")
    if info.st_size > tope:
        raise ValueError("El archivo supera el tamaño máximo que muestra la página.")
    return ruta.read_text(encoding="utf-8", errors="replace")


def leer_json_seguro(ruta, base, tope):
    texto = abrir_seguro(ruta, base, tope)
    if texto is None:
        return None
    try:
        valor = json.loads(texto)
    except ValueError:
        raise ValueError("El archivo no es JSON válido.") from None
    return valor if isinstance(valor, dict) else None


# --- Curso: microdesafíos, progreso y corridas (solo lectura) ------------------------------------
def mapa():
    return json.loads((REPO / "tests" / "microdesafios.json").read_text(encoding="utf-8"))


def mapa_publico():
    """El mapa sin los identificadores de las pruebas: lo que la página necesita mostrar."""
    datos = mapa()
    retos = {}
    for clave, r in datos["retos"].items():
        retos[clave] = {k: r[k] for k in ("etapa", "titulo", "archivo", "funcion", "region", "requiere")}
        retos[clave]["evidencia"] = [p["que"] for p in r["evidencia"]]
        retos[clave]["contexto"] = [p["que"] for p in r.get("contexto", [])]
    extras = {}
    for clave, r in (datos.get("extras") or {}).items():
        extras[clave] = {k: r[k] for k in ("titulo", "archivo", "funcion", "region")}
        extras[clave]["evidencia"] = [p["que"] for p in r["evidencia"]]
    return {"etapas": datos["etapas"], "retos": retos, "extras": extras}


def _buscar(clave):
    """(reto, es_extra) para «1.2» o «extra-1»; (None, False) si no existe."""
    if RE_RETO.match(clave):
        return mapa()["retos"].get(clave), False
    m = RE_EXTRA.match(clave)
    if m:
        return (mapa().get("extras") or {}).get(m.group(1)), True
    return None, False


def _archivo_de(reto, extra=False):
    """Solo agent.py o provider.py (u otro_proveedor.py para un extra), aunque alguien edite tests/microdesafios.json
    (nunca .env ni otro archivo)."""
    if reto.get("archivo") not in (ARCHIVOS_EXTRA if extra else ARCHIVOS_TODO):
        raise ValueError("Archivo no permitido en el mapa de microdesafíos.")
    return REPO / reto["archivo"]


def _region_actual(reto, extra=False):
    texto = abrir_seguro(_archivo_de(reto, extra), REPO, TOPE_CODIGO) or ""
    return comprobar.region_de(reto, texto), texto


def _estado_de(reto, guardado, extra=False):
    """Lo guardado por comprobar.py más el estado actual de la región."""
    try:
        region, _ = _region_actual(reto, extra)
    except ValueError:
        region = None
    if region is None:
        actual = {"estado": "sin_marcas"}
    else:
        h = comprobar.huella(region["cuerpo"])
        actual = {"estado": "sin_empezar" if comprobar.sin_empezar(region) else "modificada", "huella": h,
                  "cambio_sin_comprobar": bool(guardado.get("huella")) and guardado.get("huella") != h}
    return dict(guardado, region=actual)


def progreso():
    """Lo que dejó `python comprobar.py`, más el estado actual de cada región (¿cambió desde la última comprobación?)."""
    try:
        datos = leer_json_seguro(REPO / ".origami" / "resultados.json", REPO / ".origami", TOPE_RESULTADOS) or {}
    except ValueError as e:
        datos = {"error": str(e)}
    retos_guardados = datos.get("retos") if isinstance(datos.get("retos"), dict) else {}
    extras_guardados = datos.get("extras") if isinstance(datos.get("extras"), dict) else {}
    datos_mapa = mapa()
    retos, extras = {}, {}
    for clave, reto in datos_mapa["retos"].items():
        guardado = retos_guardados.get(clave) if isinstance(retos_guardados.get(clave), dict) else {}
        retos[clave] = _estado_de(reto, guardado)
    for clave, reto in (datos_mapa.get("extras") or {}).items():
        guardado = extras_guardados.get(clave) if isinstance(extras_guardados.get(clave), dict) else {}
        extras[clave] = _estado_de(reto, guardado, extra=True)
    entorno = datos.get("entorno") if isinstance(datos.get("entorno"), dict) else None
    secuencia = datos.get("secuencia") if isinstance(datos.get("secuencia"), int) else 0
    return tachar_json({"actualizado": datos.get("actualizado"), "secuencia": secuencia, "entorno": entorno, "retos": retos,
                        "extras": extras, "actividad": actividad(), "error": datos.get("error")})


def actividad():
    """¿La terminal está comprobando algo ahora? Lo marca comprobar.py al empezar y al terminar."""
    try:
        datos = leer_json_seguro(REPO / ".origami" / "actividad.json", REPO / ".origami", TOPE_ACTIVIDAD)
    except ValueError:
        return None
    if not datos:
        return None
    resultado = {k: datos.get(k) for k in ("orden", "objetivo", "estado", "inicio", "fin", "codigo_salida")}
    if resultado["estado"] == "en_curso":
        try:
            inicio = datetime.fromisoformat(str(resultado["inicio"]).replace("Z", "+00:00"))
            if (datetime.now(timezone.utc) - inicio).total_seconds() > SEGUNDOS_ACTIVIDAD:
                resultado["estado"] = "interrumpida"
        except ValueError:
            resultado["estado"] = "interrumpida"
    return resultado


def codigo_de_reto(clave):
    """La función del participante que contiene la región del microdesafío (o del extra), con la región señalada."""
    reto, extra = _buscar(clave)
    if reto is None:
        return None
    texto = abrir_seguro(_archivo_de(reto, extra), REPO, TOPE_CODIGO) or ""
    lineas = texto.splitlines()
    region = comprobar.region_de(reto, texto)
    respuesta = {"reto": clave, "archivo": reto["archivo"], "funcion": reto["funcion"], "region": None,
                 "estado_region": "sin_marcas"}
    if region:
        respuesta["region"] = {"inicio": region["marca_inicio"], "fin": region["marca_fin"]}
        respuesta["estado_region"] = "sin_empezar" if comprobar.sin_empezar(region) else "modificada"
    inicio = fin = None
    try:
        for nodo in ast.parse(texto).body:
            if isinstance(nodo, ast.FunctionDef) and nodo.name == reto["funcion"]:
                inicio, fin = nodo.lineno, nodo.end_lineno
    except SyntaxError as e:
        respuesta["error_sintaxis"] = {"linea": e.lineno, "mensaje": e.msg}
    if inicio is None and region:  # Sin ast (error de sintaxis): alrededor de la región.
        inicio, fin = max(1, region["marca_inicio"] - 6), min(len(lineas), region["marca_fin"] + 4)
    if inicio is None:
        inicio, fin = 1, min(len(lineas), 40)
    if region and inicio <= region["marca_inicio"] and region["marca_fin"] > fin:
        fin = region["marca_fin"]  # ast no cuenta el comentario de cierre como parte de la función.
    respuesta.update({"inicio": inicio, "fin": fin, "lineas": [tachar(l) for l in lineas[inicio - 1:fin]]})
    return respuesta


def solucion_de_reto(clave):
    """La región resuelta del checkpoint, solo después de un intento (D-73, propuesta v2 §3.4)."""
    datos = mapa()
    reto, extra = _buscar(clave)
    if reto is None:
        return None
    estado = progreso()
    guardado = (estado["extras"].get(RE_EXTRA.match(clave).group(1)) if extra else estado["retos"].get(clave)) or {}
    intentos = guardado.get("intentos") if isinstance(guardado.get("intentos"), int) else 0
    if intentos < 1 and guardado.get("estado") not in ("superado", "al_dia_por_checkpoint"):
        return {"reto": clave, "disponible": False,
                "motivo": "La solución se habilita después de tu primer intento: escribe algo en tu región y ejecuta "
                          "python comprobar.py {}.".format("extra " + clave.split("-")[1] if extra else clave)}
    if extra:
        try:
            texto = comprobar.leer_solucion_extra(_archivo_de(reto, True).name, REPO)
        except (OSError, ValueError):
            texto = ""
        region = comprobar.region_de(reto, texto)
        return {"reto": clave, "disponible": True, "checkpoint": "extra", "lineas": region["cuerpo"] if region else []}
    checkpoint = datos["etapas"][clave.split(".")[0]]["checkpoint"]
    if not re.fullmatch(r"w0[1-6]", str(checkpoint)):
        raise ValueError("Checkpoint no permitido en el mapa de microdesafíos.")
    try:  # La carpeta checkpoints/ (facilitación) o checkpoints.dat (participante), con topes de tamaño (D-115).
        texto = comprobar.leer_checkpoint(checkpoint, _archivo_de(reto).name, REPO)
    except (OSError, ValueError):
        texto = ""
    region = comprobar.region_de(reto, texto)
    return {"reto": clave, "disponible": True, "checkpoint": checkpoint, "lineas": region["cuerpo"] if region else []}


def _carpeta_eventos():
    carpeta = REPO / ".origami" / "eventos"
    for parte in (REPO / ".origami", carpeta):
        if parte.is_symlink():
            raise ValueError("La carpeta de registros no puede ser un enlace simbólico.")
    return carpeta


def corrida(ident, desde):
    """Meta y eventos de una corrida que dejó `python comprobar.py ver N`."""
    carpeta = _carpeta_eventos()
    if ident == "actual":
        actual = leer_json_seguro(carpeta / "actual.json", carpeta, 4096) or {}
        ident = actual.get("run")
        if ident is None:
            return {"run": None}
    if not isinstance(ident, str) or not RE_CORRIDA.match(ident):
        raise ValueError("Identificador de corrida inválido.")
    meta = leer_json_seguro(carpeta / (ident + ".meta.json"), carpeta, TOPE_META)
    if meta is None:
        return {"run": None}
    texto = abrir_seguro(carpeta / (ident + ".jsonl"), carpeta, TOPE_REGISTRO) or ""
    eventos = []
    for linea in texto.split("\n")[:-1][:MAX_EVENTOS]:  # La última, sin salto de línea, puede estar a medio escribir.
        try:
            evento = json.loads(linea)
        except ValueError:
            continue
        if isinstance(evento, dict):
            eventos.append(evento)
    # Lo escribió un proceso que ejecuta código del participante: se tachan claves en todo el registro.
    return tachar_json({"run": ident, "meta": meta, "total": len(eventos), "eventos": eventos[desde:]})


def corridas():
    carpeta = _carpeta_eventos()
    lista = []
    if carpeta.is_dir():
        for ruta in sorted(carpeta.glob("*.meta.json"), reverse=True)[:20]:
            ident = ruta.name[:-len(".meta.json")]
            if not RE_CORRIDA.match(ident):
                continue
            try:
                meta = leer_json_seguro(ruta, carpeta, TOPE_META) or {}
            except ValueError:
                continue
            lista.append({k: meta.get(k) for k in ("run", "etapa", "estado", "inicio", "eventos", "comando", "escenario", "incompleto")})
    return {"corridas": lista}


# --- Token de la sesión (D-106) ------------------------------------------------------------------
def token_de_sesion(nuevo=False):
    """El token se guarda en .origami/servidor.json (permisos 0600): si reinicias el servidor, la página sigue conectada.

    `python comprobar.py reiniciar` borra .origami/ y con eso el token: la página pide conectarse de nuevo.
    """
    ruta = REPO / ".origami" / "servidor.json"
    if not nuevo:
        datos = comprobar.leer_json(ruta, 4096) or {}
        if isinstance(datos.get("token"), str) and RE_TOKEN.match(datos["token"]):
            return datos["token"]
    token = secrets.token_hex(16)
    comprobar.escribir_json(ruta, {"token": token, "creado": comprobar.ahora()})
    return token


def enlace_de_conexion(url, puerto, token):
    return "{}/#conectar={}-{}".format(url, puerto, token)


PAGINA_RAIZ = """<!doctype html><html lang="es"><meta charset="utf-8"><title>ORIGAMI · servidor local</title>
<h1>Servidor local de ORIGAMI</h1>
<p>Este servidor solo lee lo que hace tu terminal. La lección está en la plataforma{plataforma}.</p>
<p>Para conectarla, abre el enlace que imprimió esta terminal al iniciar el servidor.</p>
</html>"""


# --- HTTP ----------------------------------------------------------------------------------------
def crear_manejador(token, puerto, ejecucion=None, sesion=None, origenes=(), plataforma_url=None):
    hosts = {"127.0.0.1:{}".format(puerto), "localhost:{}".format(puerto)}
    # Las páginas que sirve este mismo servidor (playground de facilitación) también son un origen permitido.
    permitidos = set(origenes) | {"http://127.0.0.1:{}".format(puerto), "http://localhost:{}".format(puerto)}
    # localhost y 127.0.0.1 son la misma computadora: un origen local se acepta escrito de las dos formas.
    for origen in list(permitidos):
        for uno, otro in (("//localhost:", "//127.0.0.1:"), ("//127.0.0.1:", "//localhost:")):
            if origen.startswith("http:" + uno):
                permitidos.add(origen.replace(uno, otro, 1))
    con_facilitacion = facilitacion is not None and ejecucion is not None
    raiz = PAGINA_RAIZ.format(plataforma=": " + plataforma_url if plataforma_url else "").encode("utf-8")

    class Manejador(BaseHTTPRequestHandler):
        server_version = "Origami"
        sys_version = ""
        # Errores de la propia biblioteca (petición mal formada, cabecera demasiado larga): JSON fijo, sin eco de la petición.
        error_content_type = "application/json; charset=utf-8"
        error_message_format = '{"error": "Petición no válida.", "codigo": %(code)d}'

        def log_message(self, formato, *args):
            pass

        def _origen_permitido(self):
            """Sin cabecera Origin (curl, navegación directa): sí; con Origin, solo si está en la lista explícita."""
            origen = self.headers.get("Origin")
            return origen is None or origen in permitidos

        def _cabeceras_cors(self):
            origen = self.headers.get("Origin")
            if origen is not None and origen in permitidos:
                self.send_header("Access-Control-Allow-Origin", origen)
                self.send_header("Vary", "Origin")

        def _responder(self, codigo, cuerpo, tipo="application/json; charset=utf-8"):
            datos = cuerpo if isinstance(cuerpo, bytes) else json.dumps(cuerpo, ensure_ascii=False).encode("utf-8")
            self.send_response(codigo)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(datos)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; "
                             "connect-src 'self'; frame-ancestors 'none'")
            self._cabeceras_cors()
            if codigo == 405:
                self.send_header("Allow", "GET, OPTIONS")
            self.end_headers()
            self.wfile.write(datos)

        def _permitido(self, api):
            if self.headers.get("Host") not in hosts:
                self._responder(403, {"error": "Host no permitido"})
                return False
            if not self._origen_permitido():
                self._responder(403, {"error": "Origen no permitido: este servidor solo responde a la plataforma de plataforma.json."})
                return False
            if api and not secrets.compare_digest(self.headers.get("X-Origami-Token", ""), token):
                self._responder(401, {"error": "El código de conexión no coincide. Abre el enlace que imprimió el servidor."})
                return False
            return True

        def do_OPTIONS(self):
            """Preflight de CORS: solo GET con la cabecera del token, solo para los orígenes permitidos."""
            if self.headers.get("Host") not in hosts:
                return self._responder(403, {"error": "Host no permitido"})
            origen = self.headers.get("Origin")
            pedidas = {h.strip().lower() for h in self.headers.get("Access-Control-Request-Headers", "").split(",") if h.strip()}
            if (origen is None or origen not in permitidos or self.headers.get("Access-Control-Request-Method") != "GET"
                    or not pedidas <= {"x-origami-token"}):
                return self._responder(403, {"error": "Preflight no permitido"})
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", origen)
            self.send_header("Access-Control-Allow-Methods", "GET")
            self.send_header("Access-Control-Allow-Headers", "X-Origami-Token")
            self.send_header("Access-Control-Max-Age", "600")
            if self.headers.get("Access-Control-Request-Private-Network") == "true":
                self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Vary", "Origin, Access-Control-Request-Method, Access-Control-Request-Headers")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            try:
                return self._get()
            except Exception:  # Nunca una traza en la respuesta: puede contener rutas o código del participante.
                return self._responder(500, {"error": "Error interno del servidor local. Revisa la terminal donde corre."})

        def _get(self):
            url = urlparse(self.path)
            if not url.path.startswith("/api/"):
                if not self._permitido(False):
                    return
                if url.path == "/":
                    return self._responder(200, raiz, "text/html; charset=utf-8")
                if url.path not in ESTATICOS:
                    return self._responder(404, {"error": "No encontrado"})
                nombre, tipo = ESTATICOS[url.path]
                return self._responder(200, (AQUI / nombre).read_bytes(), tipo)
            if url.path == "/api/salud":  # Sin token: la página sabe si hay un servidor ORIGAMI antes de conectarse.
                if not self._permitido(False):
                    return
                return self._responder(200, {"origami": "servidor-local", "api": VERSION_API, "puerto": puerto,
                                             "taller": "W01", "token_requerido": True})
            if not self._permitido(True):
                return
            consulta = parse_qs(url.query)

            def uno(nombre):
                return consulta.get(nombre, [""])[0]

            try:
                if url.path == "/api/curso/retos":
                    return self._responder(200, mapa_publico())
                if url.path == "/api/curso/progreso":
                    return self._responder(200, progreso())
                if url.path == "/api/curso/codigo":
                    clave = uno("reto")
                    resultado = codigo_de_reto(clave) if RE_RETO.match(clave) or RE_EXTRA.match(clave) else None
                    return self._responder(200 if resultado else 404, resultado or {"error": "Microdesafío desconocido"})
                if url.path == "/api/curso/solucion":
                    clave = uno("reto")
                    resultado = solucion_de_reto(clave) if RE_RETO.match(clave) or RE_EXTRA.match(clave) else None
                    return self._responder(200 if resultado else 404, resultado or {"error": "Microdesafío desconocido"})
                if url.path == "/api/curso/corrida":
                    try:
                        desde = max(0, min(MAX_EVENTOS, int(uno("desde") or "0")))
                    except ValueError:
                        desde = 0
                    return self._responder(200, corrida(uno("id") or "actual", desde))
                if url.path == "/api/curso/corridas":
                    return self._responder(200, corridas())
            except ValueError as e:
                return self._responder(400, {"error": str(e)})
            if url.path == "/api/servidor":
                return self._responder(200, {"facilitacion": con_facilitacion, "python": sys.version.split()[0],
                                             "api": VERSION_API})
            if con_facilitacion:
                resultado = facilitacion.manejar_get(url.path, consulta, ejecucion, sesion)
                if resultado:
                    return self._responder(*resultado)
            return self._responder(404, {"error": "No encontrado"})

        def do_POST(self):
            if not con_facilitacion:  # La copia del participante es de solo lectura (D-76, D-78).
                if self._permitido(False):
                    self._responder(405, {"error": "Este servidor es de solo lectura: la terminal ejecuta, la página enseña."})
                return
            if not self._permitido(True):
                return
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                return self._responder(415, {"error": "Se espera application/json"})
            try:
                largo = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                largo = 8 * 1024 + 1
            if largo > 8 * 1024:
                return self._responder(413, {"error": "Cuerpo demasiado grande"})
            try:
                datos = json.loads(self.rfile.read(largo) or b"{}")
                if not isinstance(datos, dict):
                    raise ValueError
            except ValueError:
                return self._responder(400, {"error": "JSON inválido"})
            return self._responder(*facilitacion.manejar_post(urlparse(self.path).path, datos, ejecucion, sesion, REPO))

        def do_HEAD(self):
            self._solo_lectura()

        def _solo_lectura(self):
            if self._permitido(False):
                self._responder(405, {"error": "Método no permitido"})

        do_PUT = do_DELETE = do_PATCH = _solo_lectura

    return Manejador


def main(argv=None):
    parser = argparse.ArgumentParser(description="Servidor local de ORIGAMI (solo lectura, solo uso local)")
    parser.add_argument("--puerto", type=int, default=comprobar.PUERTO_SERVIDOR, help="Puerto en 127.0.0.1 (por defecto 8765).")
    parser.add_argument("--origen", action="append", default=[], metavar="URL",
                        help="Otro origen permitido, además de plataforma.json (para desarrollo: http://localhost:5173).")
    parser.add_argument("--nuevo-token", action="store_true", help="Genera un token nuevo: la página tendrá que conectarse otra vez.")
    args = parser.parse_args(argv)
    if sys.version_info < (3, 11):
        print("Se requiere Python 3.11 o superior; se encontró {}.".format(sys.version.split()[0]))
        return 1
    if not 1024 <= args.puerto <= 65535:
        parser.error("--puerto debe estar entre 1024 y 65535")
    plataforma = comprobar.cargar_plataforma()
    origenes = list(plataforma["origenes"])
    for origen in args.origen:
        origen = origen.strip().rstrip("/").lower()
        if not comprobar.RE_ORIGEN.match(origen):
            parser.error("--origen {} no es un origen válido (https://dominio o http://localhost:PUERTO)".format(origen))
        origenes.append(origen)
    ejecucion = Ejecucion() if facilitacion else None
    sesion = Sesion() if facilitacion else None
    try:
        token = token_de_sesion(args.nuevo_token)
    except OSError as e:
        print("No pude guardar el token en .origami/: {}. ¿La carpeta es de solo lectura?".format(e))
        return 1
    try:
        servidor = ThreadingHTTPServer(("127.0.0.1", args.puerto), crear_manejador(
            token, args.puerto, ejecucion, sesion, origenes, plataforma["url"]))
    except OSError:
        print("El puerto {} está ocupado. ¿Ya hay un servidor abierto? Ciérralo o usa --puerto {}.".format(
            args.puerto, args.puerto + 1))
        return 1
    print("ORIGAMI · servidor local en http://127.0.0.1:{} (no es infraestructura de producción)".format(args.puerto))
    print("Solo lectura: la página muestra lo que hace tu terminal. No ejecuta nada ni lee .env.")
    if facilitacion:
        live = facilitacion.estado_live()
        print("Versión de facilitación: incluye el playground anterior en http://127.0.0.1:{}/playground#t={}".format(args.puerto, token))
        print("Modo real del playground: {}".format("disponible · MODEL_ID = {}".format(live["modelo"]) if live["disponible"]
                                                    else "no disponible (faltan {})".format(", ".join(live["faltan"]))))
    if plataforma["url"]:
        print()
        print("Conecta la página: abre este enlace en tu navegador (Ctrl o Cmd + clic)")
        print("  " + enlace_de_conexion(plataforma["url"], args.puerto, token))
        print("O pega este código en «Prepara tu entorno → 7. Conectar»:  {}-{}".format(args.puerto, token))
    else:
        print()
        print("AVISO · plataforma.json no tiene plataforma_url: ninguna página publicada podrá conectarse.")
        for problema in plataforma["problemas"]:
            print("  · " + problema)
        print("Quien facilita el taller debe completarlo. Código de conexión: {}-{}".format(args.puerto, token))
    for origen in args.origen:
        print("Origen adicional permitido (--origen): {}".format(origen))
    print()
    print("Deja esta terminal abierta mientras haces el taller. Usa otra terminal para python comprobar.py.")
    print("Ctrl+C cierra el servidor.", flush=True)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if ejecucion:
            ejecucion.detener()
        servidor.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
