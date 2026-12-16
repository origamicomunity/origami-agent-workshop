"""Infraestructura preparada: CLI, comprobación del entorno, traza de eventos y puertas.

No forma parte de lo que se enseña. Observa al agente desde fuera: el código
del participante no llama a nada de este archivo.
Sintaxis compatible con Python 3.9 para poder avisar de la versión mínima.

Códigos de salida: 0 bien · 1 configuración o entorno · 2 argumentos inválidos (argparse)
3 cancelada en una puerta · 4 falta completar un TODO · 5 terminó sin respuesta final válida.
"""
import argparse
import json
import os
import re
import sys
import time
import traceback
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
PREFIJO = "@@ORIGAMI@@ "
VERSION_MINIMA = (3, 11)
MODALIDADES = ("virtual", "presencial")
PRESUPUESTO_MIN, PRESUPUESTO_MAX = 1, 10000
PRESUPUESTO_NEGATIVO = 300
PALABRAS_PERSONAS = {
    1: "una persona", 2: "dos personas", 3: "tres personas", 4: "cuatro personas", 5: "cinco personas",
    6: "seis personas", 7: "siete personas", 8: "ocho personas", 9: "nueve personas", 10: "diez personas",
}
ETAPAS = {1: "W01", 2: "W02", 3: "W03", 4: "W04", 5: "W05", 6: "W06"}
# Peticiones máximas al modelo por etapa (para avisar del costo en modo real).
PETICIONES_POR_ETAPA = {1: 1, 2: 3, 3: 1, 4: 2, 5: 4, 6: 8}
SALIDA = {"ok": 0, "configuracion": 1, "cancelada": 3, "todo": 4, "sin_final": 5}

CAMPOS_CATALOGO = (("id", str), ("nombre", str), ("modalidad", str), ("nivel", str), ("precio_mxn", int), ("cupos", int))
FIXTURES = {
    "provider_success.json": lambda d: isinstance(d["body"]["choices"][0]["message"], dict),
    "provider_tool_call.json": lambda d: bool(d["body"]["choices"][0]["message"]["tool_calls"]),
    "provider_error.json": lambda d: isinstance(d["casos"], dict) and len(d["casos"]) > 0,
    "provider_limit.json": lambda d: {"truncada", "filtro_contenido", "generacion_interrumpida"} <= set(d["casos"]),
}
OPENROUTER_API = "https://openrouter.ai/api/v1"

_CLAVES = [re.compile(r"sk-or-v1-[0-9a-f]{64}"), re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
           re.compile(r"(Bearer\s+)[A-Za-z0-9_\-\.]{8,}")]
_SIN_MOSTRAR = ("reasoning", "reasoning_details")


def construir_pregunta(presupuesto=500, personas=2, modalidad="virtual", nivel="inicial"):
    return "¿Qué taller {} {} tiene cupo para {} y cuesta en total hasta {} MXN?".format(
        modalidad, nivel, PALABRAS_PERSONAS[personas], presupuesto
    )


# --- Variables de entorno y .env ----------------------------------------------------
def leer_env(ruta=None):
    """Lee un archivo .env (NOMBRE=valor). No modifica el entorno. Devuelve un dict."""
    ruta = Path(ruta) if ruta else RAIZ / ".env"
    valores = {}
    if not ruta.is_file():
        return valores
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        nombre, valor = linea.split("=", 1)
        nombre = nombre.strip()
        if nombre.startswith("export "):
            nombre = nombre[len("export "):].strip()
        valor = valor.strip()
        if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in "\"'":
            valor = valor[1:-1]
        if re.fullmatch(r"[A-Z_][A-Z0-9_]*", nombre):
            valores[nombre] = valor
    return valores


def cargar_env(ruta=None):
    """Carga .env sin sobrescribir variables que ya existen. Devuelve los nombres cargados (nunca valores)."""
    cargadas = []
    for nombre, valor in leer_env(ruta).items():
        if nombre not in os.environ and valor:
            os.environ[nombre] = valor
            cargadas.append(nombre)
    return cargadas


def faltantes_live(entorno=None):
    entorno = os.environ if entorno is None else entorno
    return [n for n in ("API_KEY", "MODEL_ID") if not entorno.get(n)]


# --- Sanitización -------------------------------------------------------------------
def limpiar(valor, tope=2000):
    """Quita claves, cabeceras Bearer y razonamiento del modelo; recorta cadenas largas."""
    if isinstance(valor, str):
        clave = os.environ.get("API_KEY", "")
        if len(clave) >= 8:
            valor = valor.replace(clave, "[REDACTADO]")
        for patron in _CLAVES:
            if patron.groups:
                valor = patron.sub(lambda m: m.group(1) + "[REDACTADO]", valor)
            else:
                valor = patron.sub("[REDACTADO]", valor)
        return valor if len(valor) <= tope else valor[:tope] + "…[recortado]"
    if isinstance(valor, dict):
        return {k: limpiar(v, tope) for k, v in valor.items() if k not in _SIN_MOSTRAR}
    if isinstance(valor, (list, tuple)):
        return [limpiar(v, tope) for v in valor]
    return valor


def _origen(frame):
    """Archivo, línea y función reales que provocaron el evento (None si es esta infraestructura)."""
    archivo = Path(frame.f_code.co_filename).name
    if archivo == "infra.py":
        return None
    return {"archivo": archivo, "linea": frame.f_lineno, "funcion": frame.f_code.co_name}


def _json_o_nada(texto):
    try:
        return json.loads(texto) if isinstance(texto, str) else texto
    except ValueError:
        return None


def _resumir_mensajes(messages):
    """Mensajes abreviados: rol, contenido recortado e IDs. Sin campos vacíos."""
    resumen = []
    for m in messages:
        contenido = m.get("content")
        breve = {"role": m.get("role")}
        if isinstance(contenido, str) and contenido:
            breve["content"] = contenido if len(contenido) <= 160 else contenido[:160] + "…"
        elif contenido is not None and not isinstance(contenido, str):
            breve["content"] = "[contenido no textual]"
        if m.get("tool_calls"):
            breve["tool_calls"] = [c.get("id") for c in m["tool_calls"]]
        if m.get("tool_call_id"):
            breve["tool_call_id"] = m["tool_call_id"]
        resumen.append(breve)
    return resumen


# --- Traza --------------------------------------------------------------------------
class Traza:
    """Emite eventos (JSON con prefijo para el visualizador, o texto para la terminal)."""

    def __init__(self, etapa, escenario, modo="mock", eventos=False, ciclo=False, puertas=None):
        self.etapa = etapa
        self.escenario = escenario if modo == "mock" else None
        self.modo = modo
        self.eventos = eventos
        self.puertas = eventos if puertas is None else puertas
        self.ciclo = ciclo
        self.seq = 0
        self.t0 = time.monotonic()
        self.max_peticiones = 4
        self.peticiones_totales = 0
        self.nuevo_caso_interno()

    def nuevo_caso_interno(self):
        self.peticiones = 0
        self.historial_visto = 0
        self.pendientes = []
        self.ejecutadas = []

    def nuevo_caso(self, caso, titulo, datos=None):
        """Empieza una conversación nueva dentro de la misma ejecución (W02, W04, W06)."""
        self.nuevo_caso_interno()
        self.emitir("case_started", "sistema", None, titulo, dict({"caso": caso, "titulo": titulo}, **(datos or {})))

    def emitir(self, tipo, componente, nodo, resumen, datos=None, origen=None, concepto=None, codigo=None):
        self.seq += 1
        evento = {
            "v": 1,
            "seq": self.seq,
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "t_ms": int((time.monotonic() - self.t0) * 1000),
            "modo": self.modo,
            "escenario": self.escenario,
            "etapa": self.etapa,
            "concepto": concepto,
            "iteracion": self.peticiones or None,
            "tipo": tipo,
            "componente": componente,
            "nodo": nodo,
            "resumen": limpiar(resumen, 160),
            "datos": limpiar(datos or {}),
            "origen": origen,
            "codigo": codigo,
        }
        if self.eventos:
            sys.stdout.write(PREFIJO + json.dumps(evento, ensure_ascii=False) + "\n")
            sys.stdout.flush()
        else:
            _imprimir(evento)

    def puerta(self, antes_de, nodo, datos=None):
        """Paso a paso: espera la orden 'continuar' del servidor. Sin --eventos no espera."""
        if not self.puertas:
            return
        detalle = {"antes_de": antes_de}
        detalle.update(datos or {})
        textos = {
            "provider_request": "Antes de enviar la petición {} al modelo".format(self.peticiones),
            "tool_dispatch": "Antes de validar y ejecutar {}".format(detalle.get("tool_call_id")),
            "verificacion": "Antes de verificar la respuesta",
        }
        self.emitir("gate_waiting", "sistema", nodo, textos.get(antes_de, "En espera"), detalle)
        orden = sys.stdin.readline().strip()
        if orden != "continuar":
            raise SystemExit(SALIDA["cancelada"])

    def sincronizar_historial(self, messages, codigo=None):
        nuevos = messages[self.historial_visto:]
        if not nuevos:
            return
        agregados = []
        for indice, m in enumerate(nuevos, start=self.historial_visto):
            agregados.append({
                "indice": indice,
                "role": m.get("role"),
                "content": m.get("content"),
                "tool_calls": [
                    {"id": c.get("id"), "nombre": (c.get("function") or {}).get("name"),
                     "argumentos": (c.get("function") or {}).get("arguments")}
                    for c in (m.get("tool_calls") or [])
                ],
                "tool_call_id": m.get("tool_call_id"),
                "despues_de_peticion": self.peticiones,
            })
        roles = ", ".join(str(a["role"]) for a in agregados)
        self.emitir("history_updated", "aplicacion", "historial",
                    "+{} mensaje(s) en el historial: {}".format(len(agregados), roles),
                    {"agregados": agregados, "total": len(messages)}, concepto="W02", codigo=codigo)
        for a in agregados:
            if a["role"] == "tool":
                contenido = _json_o_nada(a["content"]) or {}
                self.emitir("tool_result_appended", "aplicacion", "resultado",
                            "Resultado de {} en el mensaje {}".format(a["tool_call_id"], a["indice"]),
                            {"tool_call_id": a["tool_call_id"], "indice_mensaje": a["indice"], "ok": contenido.get("ok")},
                            concepto="W04", codigo={"archivo": "agent.py", "funcion": "mensaje_resultado"})
        self.historial_visto = len(messages)

    def observar_proveedor(self, provider):
        return _ProveedorObservado(self, provider)

    def observar_dispatch(self, dispatch):
        traza = self

        def ejecutar(name, args):
            origen = _origen(sys._getframe(1))
            llamada = traza.pendientes.pop(0) if traza.pendientes else {"id": None, "nombre": name}
            traza.puerta("tool_dispatch", "validacion", {"tool_call_id": llamada["id"]})
            inicio = time.monotonic()
            resultado = dispatch(name, args)
            duracion = int((time.monotonic() - inicio) * 1000)
            if not isinstance(resultado, dict):
                resultado = {"ok": False, "error": {"codigo": "resultado_invalido",
                                                    "mensaje": "dispatch no devolvió un diccionario."}}
            base = {"tool_call_id": llamada["id"], "nombre": name}
            if resultado.get("ok"):
                traza.emitir("tool_validated", "validacion", "validacion",
                             "{} está permitida y sus argumentos son válidos.".format(name),
                             dict(base, argumentos=_json_o_nada(args)), origen, "W04",
                             {"archivo": "agent.py", "funcion": "dispatch"})
                traza.emitir("tool_executed", "herramienta", "ejecucion",
                             _resumir_resultado(name, resultado.get("resultado")),
                             dict(base, resultado=resultado.get("resultado"), duracion_ms=duracion), origen, "W04",
                             {"archivo": "tools.py", "funcion": name if name in ("buscar_talleres", "cotizar") else "catalogo"})
            else:
                error = resultado.get("error") or {}
                traza.emitir("tool_rejected", "validacion", "validacion", error.get("mensaje", "Rechazada"),
                             dict(base, codigo=error.get("codigo"), mensaje=error.get("mensaje"), campo=error.get("campo")),
                             origen, "W04", {"archivo": "agent.py", "funcion": "dispatch"})
            traza.ejecutadas.append(dict(base, ok=bool(resultado.get("ok")), resultado=resultado.get("resultado")))
            return resultado

        return ejecutar


class _ProveedorObservado:
    """Envuelve el módulo provider para emitir eventos. No cambia lo que hace."""

    def __init__(self, traza, provider):
        self.traza = traza
        self.provider = provider
        self.ErrorProveedor = provider.ErrorProveedor

    def request(self, messages, tools=None):
        t, p = self.traza, self.provider
        origen = _origen(sys._getframe(1))
        t.sincronizar_historial(messages)
        t.peticiones += 1
        if t.ciclo:
            t.emitir("iteration_started", "aplicacion", "aplicacion",
                     "Petición {} de {}".format(t.peticiones, t.max_peticiones),
                     {"iteracion": t.peticiones, "maximo": t.max_peticiones}, origen, "W05")
        t.puerta("provider_request", "modelo")
        payload = p.construir_payload(messages, tools)
        abreviado = {"model": payload.get("model"), "messages": _resumir_mensajes(payload.get("messages", []))}
        if payload.get("tools"):
            abreviado["tools"] = [h.get("function", {}).get("name") for h in payload["tools"]]
        abreviado.update({k: v for k, v in payload.items() if k not in ("model", "messages", "tools")})
        t.emitir("provider_request", "aplicacion", "modelo",
                 "Se envían {} mensaje(s) y {} herramienta(s) declarada(s)".format(
                     len(payload.get("messages", [])), len(payload.get("tools") or [])),
                 {"endpoint": p.ENDPOINT, "model": payload.get("model"), "num_mensajes": len(payload.get("messages", [])),
                  "herramientas": abreviado.get("tools") or [],
                  "limite_salida": {"campo": p.CAMPO_LIMITE, "valor": payload.get(p.CAMPO_LIMITE)},
                  "require_parameters": (payload.get("provider") or {}).get("require_parameters"),
                  "payload_abreviado": abreviado},
                 origen, "W01", {"archivo": "provider.py", "funcion": "construir_payload"})
        inicio = time.monotonic()
        # Solo observa: guarda el JSON que devolvió enviar() para mostrarlo tal cual llegó. No cambia lo que hace.
        cruda = {}
        enviar_original = p.enviar

        def enviar_observado(cuerpo_peticion):
            cuerpo = enviar_original(cuerpo_peticion)
            cruda["respuesta"] = cuerpo
            return cuerpo

        p.enviar = enviar_observado
        try:
            respuesta = p.request(messages, tools)
        except p.ErrorProveedor as e:
            t.peticiones_totales += 1  # Se intentó enviar: cuenta aunque haya fallado.
            datos_error = {"tipo_error": e.tipo, "estado_http": e.estado_http, "codigo_proveedor": e.codigo_proveedor,
                           "mensaje": e.mensaje}
            if "respuesta" in cruda:
                datos_error["respuesta_cruda"] = cruda["respuesta"]
            t.emitir("provider_error", "proveedor", "modelo", e.mensaje, datos_error, origen, "W01",
                     {"archivo": "provider.py", "funcion": "enviar"})
            raise
        finally:
            p.enviar = enviar_original
        t.peticiones_totales += 1
        mensaje = respuesta.get("message") or {}
        crudas = mensaje.get("tool_calls") or []
        meta = respuesta.get("meta") or {}
        t.emitir("provider_response", "proveedor", "modelo",
                 "finish_reason: {} · {} llamada(s) a herramientas".format(respuesta.get("finish_reason"), len(crudas)),
                 {"finish_reason": respuesta.get("finish_reason"), "native_finish_reason": meta.get("native_finish_reason"),
                  "atendido_por": meta.get("provider"), "modelo_respuesta": meta.get("model"),
                  "usage": respuesta.get("usage"), "contenido": mensaje.get("content"), "num_tool_calls": len(crudas),
                  "duracion_ms": int((time.monotonic() - inicio) * 1000),
                  "respuesta_cruda": cruda.get("respuesta"),
                  "extraido": {k: respuesta.get(k) for k in ("message", "finish_reason", "usage")}},
                 origen, "W01", {"archivo": "provider.py", "funcion": "extraer"})
        t.pendientes = []
        return respuesta

    def extraer_llamadas(self, mensaje, manual=False):
        """Las llamadas que leyó el código del participante; se muestran tal como las devolvió."""
        t = self.traza
        origen = _origen(sys._getframe(1))
        llamadas = self.provider.extraer_llamadas(mensaje)
        t.pendientes = []
        for llamada in llamadas or []:
            texto = llamada.get("argumentos")
            t.emitir("tool_call_received", "proveedor", "solicitud",
                     "El modelo solicita {} ({}). Todavía no se ejecutó nada.".format(llamada.get("nombre"), llamada.get("id")),
                     {"tool_call_id": llamada.get("id"), "nombre": llamada.get("nombre"),
                      "argumentos_texto": texto if isinstance(texto, str) else json.dumps(texto, ensure_ascii=False),
                      "argumentos": _json_o_nada(texto)},
                     origen, "W03", {"archivo": "provider.py", "funcion": "extraer_llamadas"})
            t.pendientes.append({"id": llamada.get("id"), "nombre": llamada.get("nombre")})
        return llamadas


def _resumir_resultado(nombre, resultado):
    try:
        if nombre == "buscar_talleres":
            ids = ", ".join(t["id"] for t in resultado) or "ninguno"
            return "{} taller(es) con cupo: {}".format(len(resultado), ids)
        if nombre == "cotizar":
            return "{}: {} × {} = {} MXN".format(resultado["id"], resultado["precio_mxn"], resultado["personas"],
                                               resultado["total"])
    except (KeyError, TypeError):
        pass
    return "Ejecutada"


# --- Impresión en terminal (sin --eventos) ------------------------------------------
def _compacto(valor, tope=700):
    texto = json.dumps(valor, ensure_ascii=False)
    return texto if len(texto) <= tope else texto[:tope] + "…"


def _imprimir(e):
    tipo, d = e["tipo"], e["datos"]
    if tipo == "case_started":
        print("\n=== {} ===".format(e["resumen"]))
        return
    if tipo == "check_result":
        print("{} · {}".format("OK   " if d.get("ok") else "FALLA", e["resumen"]))
        return
    print("[{:>6} ms] {:<22} {}".format(e["t_ms"], tipo, e["resumen"]))
    sangria = " " * 12
    if tipo == "provider_request":
        print(sangria + "payload: " + _compacto(d.get("payload_abreviado")))
    elif tipo == "provider_response":
        if d.get("contenido"):
            print(sangria + "contenido: " + str(d["contenido"])[:400])
        print(sangria + "usage: {} · atendido por: {}".format(_compacto(d.get("usage"), 200), d.get("atendido_por")))
    elif tipo == "history_updated":
        for a in d.get("agregados", []):
            extra = ""
            if a.get("tool_calls"):
                extra = " · tool_calls: " + ", ".join("{} {}".format(c["id"], c["nombre"]) for c in a["tool_calls"])
            elif a.get("tool_call_id"):
                extra = " · tool_call_id: {}".format(a["tool_call_id"])
            contenido = (a.get("content") or "")[:90]
            print(sangria + "[{}] {}{} {}".format(a["indice"], a["role"], extra, contenido))
    elif tipo == "tool_call_received":
        print(sangria + "argumentos: {}".format(d.get("argumentos_texto")))
    elif tipo == "verification_completed":
        for c in d.get("comprobaciones", []):
            print(sangria + "{} {}: esperado {} · obtenido {}".format(
                "OK   " if c["ok"] else "FALLA", c["nombre"], c["esperado"], c["obtenido"]))


# --- Preparación: --check ----------------------------------------------------------
def comprobar_entorno(traza):
    """python agent.py --check: entorno listo, sin red, sin clave y sin ejecutar el agente."""
    resultados = []

    def anotar(nombre, ok, detalle, archivo=None):
        resultados.append(ok)
        traza.emitir("check_result", "sistema", None, detalle,
                     {"comprobacion": nombre, "ok": ok, "detalle": detalle, "archivo": archivo})

    version = sys.version.split()[0]
    if sys.version_info >= VERSION_MINIMA:
        anotar("python", True, "Python {} (se requiere 3.11 o superior)".format(version))
    else:
        anotar("python", False, "Python {} encontrado; se requiere 3.11 o superior. Prueba con python3 o py -3.".format(version))

    ruta = RAIZ / "catalog.json"
    catalogo = None
    try:
        catalogo = json.loads(ruta.read_text(encoding="utf-8"))
        if not isinstance(catalogo, list):
            raise ValueError("no es una lista")
        anotar("catalogo_lectura", True, "catalog.json se puede leer y es una lista", "catalog.json")
    except (OSError, ValueError) as e:
        anotar("catalogo_lectura", False, "catalog.json no se puede leer como lista JSON: {}".format(e), "catalog.json")
    if isinstance(catalogo, list):
        ids = [t.get("id") for t in catalogo if isinstance(t, dict)]
        ok = len(catalogo) == 4 and len(ids) == 4 and len(set(ids)) == 4
        anotar("catalogo_ids", ok, "catalog.json: {} talleres, IDs {}".format(len(catalogo), ", ".join(map(str, ids)))
               + ("" if ok else " (se esperan cuatro IDs únicos)"), "catalog.json")
        problemas = []
        for i, taller in enumerate(catalogo):
            if not isinstance(taller, dict):
                problemas.append("registro {} no es un objeto".format(i + 1))
                continue
            for campo, tipo in CAMPOS_CATALOGO:
                valor = taller.get(campo)
                if campo not in taller:
                    problemas.append("{} sin «{}»".format(taller.get("id", i + 1), campo))
                elif isinstance(valor, bool) or not isinstance(valor, tipo):
                    problemas.append("{}.{} debe ser {}".format(taller.get("id", i + 1), campo,
                                                               "texto" if tipo is str else "entero"))
                elif tipo is int and valor < 0:
                    problemas.append("{}.{} no puede ser negativo".format(taller.get("id", i + 1), campo))
        anotar("catalogo_campos", not problemas,
               "catalog.json: campos requeridos y tipos correctos" if not problemas
               else "catalog.json: " + "; ".join(problemas[:5]), "catalog.json")

    for nombre, estructura in FIXTURES.items():
        archivo = "fixtures/" + nombre
        try:
            datos = json.loads((RAIZ / "fixtures" / nombre).read_text(encoding="utf-8"))
        except OSError:
            anotar("fixture", False, "{} no existe".format(archivo), archivo)
            continue
        except ValueError as e:
            anotar("fixture", False, "{} no es JSON válido: {}".format(archivo, e), archivo)
            continue
        try:
            ok = bool(estructura(datos))
        except (KeyError, IndexError, TypeError):
            ok = False
        anotar("fixture", ok, "{} existe y es JSON válido".format(archivo) + ("" if ok else ", pero le falta la estructura esperada"),
               archivo)

    todo_ok = all(resultados)
    if not traza.eventos:
        print("CHECK OK" if todo_ok else "CHECK FALLÓ: revisa los puntos marcados con FALLA")
        if todo_ok:
            print("El entorno está listo. Esto no comprueba que el agente funcione: eso lo muestran las etapas.")
    traza.emitir("run_finished", "sistema", None, "CHECK OK" if todo_ok else "CHECK FALLÓ",
                 {"estado": "check_ok" if todo_ok else "check_fallo", "duracion_ms": int((time.monotonic() - traza.t0) * 1000),
                  "peticiones": 0})
    return SALIDA["ok"] if todo_ok else SALIDA["configuracion"]


def _get_openrouter(ruta, clave):
    solicitud = urllib.request.Request(OPENROUTER_API + ruta, method="GET",
                                       headers={"Authorization": "Bearer " + clave})
    with urllib.request.urlopen(solicitud, timeout=15) as respuesta:
        return json.loads(respuesta.read(5_000_000).decode("utf-8"))


def comprobar_conexion(traza, provider):
    """python agent.py --check --live: clave, límites y modelo. No le pide nada al modelo (sin costo)."""
    resultados = []

    def anotar(nombre, ok, detalle, datos=None):
        resultados.append(ok)
        traza.emitir("check_result", "sistema", None, detalle,
                     dict({"comprobacion": nombre, "ok": ok, "detalle": detalle}, **(datos or {})))

    cargadas = cargar_env()
    if cargadas:
        anotar("env", True, "Variables leídas de .env: {}".format(", ".join(cargadas)))
    faltan = faltantes_live()
    if faltan:
        anotar("variables", False, "Faltan variables de entorno: {}. Defínelas en .env (ver .env.example).".format(", ".join(faltan)))
        return _fin_check(traza, resultados)
    clave, modelo = os.environ["API_KEY"], os.environ["MODEL_ID"]
    anotar("variables", True, "API_KEY definida (no se muestra) y MODEL_ID = {}".format(modelo))
    if not clave.startswith("sk-or-"):
        anotar("formato_clave", False, "API_KEY no empieza con sk-or-: no parece una clave de OpenRouter.")

    try:
        info = _get_openrouter("/key", clave).get("data") or {}
        anotar("clave", True, "OpenRouter acepta la clave · nivel gratuito: {} · límite: {} · usado: {}".format(
            "sí" if info.get("is_free_tier") else "no", info.get("limit") if info.get("limit") is not None else "sin límite",
            info.get("usage")), {"is_free_tier": info.get("is_free_tier"), "limit": info.get("limit"),
                                 "limit_remaining": info.get("limit_remaining"), "usage": info.get("usage")})
    except urllib.error.HTTPError as e:
        e.close()
        anotar("clave", False, "OpenRouter rechazó la clave (HTTP {}).".format(e.code))
        return _fin_check(traza, resultados)
    except (urllib.error.URLError, OSError, ValueError):
        anotar("clave", False, "No se pudo consultar OpenRouter (red o respuesta inválida).")
        return _fin_check(traza, resultados)

    try:
        modelos = _get_openrouter("/models?supported_parameters=tools", clave).get("data") or []
    except (urllib.error.URLError, OSError, ValueError):
        anotar("modelo", False, "No se pudo consultar la lista de modelos de OpenRouter.")
        return _fin_check(traza, resultados)
    elegido = next((m for m in modelos if m.get("id") == modelo), None)
    if elegido is None:
        anotar("modelo", False, "El modelo {} no aparece entre los que admiten herramientas. "
                                "Elige otro MODEL_ID (con «tools» en supported_parameters).".format(modelo))
        return _fin_check(traza, resultados)
    parametros = elegido.get("supported_parameters") or []
    precios = elegido.get("pricing") or {}
    anotar("modelo", True, "{} admite herramientas · precio entrada/salida por token: {} / {}".format(
        modelo, precios.get("prompt"), precios.get("completion")),
        {"gratuito": modelo.endswith(":free"), "pricing": {"prompt": precios.get("prompt"), "completion": precios.get("completion")}})
    if provider.CAMPO_LIMITE in parametros:
        anotar("limite_salida", True, "El modelo acepta {} (límite de salida configurado).".format(provider.CAMPO_LIMITE))
    else:
        alternativo = next((c for c in ("max_completion_tokens", "max_tokens") if c in parametros), None)
        anotar("limite_salida", False, "El modelo no declara {}{}. Con require_parameters, la petición fallaría: "
                                       "cambia CAMPO_LIMITE en provider.py.".format(
                                           provider.CAMPO_LIMITE, "; declara " + alternativo if alternativo else ""))
    return _fin_check(traza, resultados, live=True)


def _fin_check(traza, resultados, live=False):
    todo_ok = bool(resultados) and all(resultados)
    if not traza.eventos:
        print("CHECK LIVE OK · no se hizo ninguna petición al modelo (sin costo)" if todo_ok
              else "CHECK LIVE FALLÓ: revisa los puntos marcados con FALLA")
    traza.emitir("run_finished", "sistema", None, "CHECK LIVE OK" if todo_ok else "CHECK LIVE FALLÓ",
                 {"estado": "check_ok" if todo_ok else "check_fallo",
                  "duracion_ms": int((time.monotonic() - traza.t0) * 1000), "peticiones": 0})
    return SALIDA["ok"] if todo_ok else SALIDA["configuracion"]


# --- Etapas -------------------------------------------------------------------------
class Contexto:
    def __init__(self, agent, provider, tools, traza, args):
        self.agent = agent
        self.provider = provider
        self.tools = tools
        self.traza = traza
        self.args = args
        self.pregunta = construir_pregunta(args.presupuesto, args.personas, args.modalidad)


def _final_de_texto(ctx, respuesta, nota=None):
    import verify

    contenido = (respuesta.get("message") or {}).get("content") or ""
    datos = {"contenido": contenido, "formato": verify.leer_respuesta_final(contenido)["formato"],
             "finish_reason": respuesta.get("finish_reason")}
    if nota:
        datos["nota"] = nota
    ctx.traza.emitir("final_response", "aplicacion", "respuesta_final", "Respuesta del modelo: " + contenido, datos,
                     concepto="W01")


def _no_final(ctx, respuesta):
    """Para W01–W04: length, content_filter y error no son una respuesta válida."""
    motivo = respuesta.get("finish_reason")
    codigos = {"length": "respuesta_truncada", "content_filter": "filtro_contenido", "error": "generacion_interrumpida"}
    if motivo in codigos:
        ctx.traza.emitir("run_error", "aplicacion", "aplicacion", _MOTIVOS[codigos[motivo]],
                         {"codigo": codigos[motivo], "mensaje": _MOTIVOS[codigos[motivo]]}, concepto="W05")
        return True
    return False


def paso_1(ctx):
    """W01: [user: pregunta], sin herramientas ni mensaje de sistema (D-28)."""
    t = ctx.traza
    t.emitir("user_request", "usuario", "usuario", ctx.pregunta, {"pregunta": ctx.pregunta}, concepto="W01")
    messages = [{"role": "user", "content": ctx.pregunta}]
    respuesta = t.observar_proveedor(ctx.provider).request(messages)
    if _no_final(ctx, respuesta):
        return "error"
    _final_de_texto(ctx, respuesta, "La respuesta no se juzga en esta etapa: el modelo no tiene nuestro catálogo.")
    t.emitir("step_summary", "sistema", None, "Petición y respuesta visibles: model, messages, finish_reason y usage.",
             {"etapa": "W01", "mensaje": respuesta.get("message"), "finish_reason": respuesta.get("finish_reason"),
              "usage": respuesta.get("usage")}, concepto="W01")
    return "completado"


def paso_2(ctx):
    """W02: el turno 2 se envía sin historial y con historial."""
    import simulador

    t, obs = ctx.traza, ctx.traza.observar_proveedor(ctx.provider)
    respuestas = {}

    t.nuevo_caso("turno_1", "Turno 1", {"pregunta": simulador.TURNO_1})
    t.emitir("user_request", "usuario", "usuario", simulador.TURNO_1, {"pregunta": simulador.TURNO_1}, concepto="W02")
    conversacion = [{"role": "user", "content": simulador.TURNO_1}]
    r1 = obs.request(conversacion)
    if _no_final(ctx, r1):
        return "error"
    _final_de_texto(ctx, r1)
    respuestas["turno_1"] = r1

    t.nuevo_caso("sin_historial", "Turno 2 sin historial", {"pregunta": simulador.TURNO_2})
    t.emitir("user_request", "usuario", "usuario", simulador.TURNO_2, {"pregunta": simulador.TURNO_2}, concepto="W02")
    sin_historial = [{"role": "user", "content": simulador.TURNO_2}]
    r2 = obs.request(sin_historial)
    if _no_final(ctx, r2):
        return "error"
    _final_de_texto(ctx, r2, "Esta petición solo lleva un mensaje: el proveedor no sabe de qué hablamos antes.")

    t.nuevo_caso("con_historial", "Turno 2 con historial", {"pregunta": simulador.TURNO_2})
    t.emitir("user_request", "usuario", "usuario", simulador.TURNO_2, {"pregunta": simulador.TURNO_2}, concepto="W02")
    ctx.agent.agregar_turno(conversacion, r1["message"], simulador.TURNO_2)
    t.sincronizar_historial(conversacion, codigo={"archivo": "agent.py", "funcion": "agregar_turno"})
    r3 = obs.request(conversacion)
    if _no_final(ctx, r3):
        return "error"
    _final_de_texto(ctx, r3, "La lista lleva la pregunta y la respuesta anteriores: la continuidad está en nuestro código.")

    t.emitir("step_summary", "sistema", None, "Dos payloads para la misma pregunta: sin historial y con historial.",
             {"etapa": "W02",
              "sin_historial": {"messages": _resumir_mensajes(sin_historial), "respuesta": (r2["message"] or {}).get("content")},
              "con_historial": {"messages": _resumir_mensajes(conversacion), "respuesta": (r3["message"] or {}).get("content")}},
             concepto="W02")
    return "completado"


def _fixture_si_falta(ctx, mensaje):
    """Modo real: si el modelo no pidió herramientas, se muestra la fixture ROTULADA (W03)."""
    if mensaje.get("tool_calls") or ctx.args.modo != "live":
        return mensaje, False
    import simulador

    fixture = simulador.cargar_fixture("provider_tool_call.json")
    ctx.traza.emitir("fixture_used", "sistema", "solicitud",
                     "El modelo real no pidió herramientas. Se muestra la FIXTURE provider_tool_call.json: no la produjo el modelo.",
                     {"archivo": "fixtures/provider_tool_call.json", "descripcion": fixture["descripcion"],
                      "contenido_del_modelo": mensaje.get("content")})
    return fixture["body"]["choices"][0]["message"], True


def paso_3(ctx):
    """W03: [system, user] + tools. Se identifican las llamadas; no se ejecuta nada."""
    t = ctx.traza
    obs = t.observar_proveedor(ctx.provider)
    t.emitir("user_request", "usuario", "usuario", ctx.pregunta, {"pregunta": ctx.pregunta}, concepto="W01")
    messages = [ctx.agent.mensaje_sistema(), {"role": "user", "content": ctx.pregunta}]
    respuesta = obs.request(messages, ctx.tools.HERRAMIENTAS)
    if _no_final(ctx, respuesta):
        return "error"
    mensaje, es_fixture = _fixture_si_falta(ctx, respuesta["message"] or {})
    llamadas = obs.extraer_llamadas(mensaje)
    if not llamadas:
        _final_de_texto(ctx, respuesta, "El modelo respondió con texto y no pidió herramientas.")
    t.emitir("step_summary", "sistema", None,
             "{} llamada(s) identificada(s): nombre, argumentos e ID. Todavía no se ejecutó nada.".format(len(llamadas)),
             {"etapa": "W03", "llamadas": llamadas, "ejecutadas": 0, "fixture": es_fixture}, concepto="W03")
    return "completado"


def paso_4(ctx):
    """W04: ejecuta las llamadas con dispatch, devuelve resultados con su ID y reenvía una vez."""
    t, agent = ctx.traza, ctx.agent
    obs = t.observar_proveedor(ctx.provider)
    ejecutar = t.observar_dispatch(agent.dispatch)

    t.nuevo_caso("llamadas_del_modelo", "Llamadas que propone el modelo", {"pregunta": ctx.pregunta})
    t.emitir("user_request", "usuario", "usuario", ctx.pregunta, {"pregunta": ctx.pregunta}, concepto="W01")
    messages = [agent.mensaje_sistema(), {"role": "user", "content": ctx.pregunta}]
    respuesta = obs.request(messages, ctx.tools.HERRAMIENTAS)
    if _no_final(ctx, respuesta):
        return "error"
    mensaje, es_fixture = _fixture_si_falta(ctx, respuesta["message"] or {})
    llamadas = obs.extraer_llamadas(mensaje)
    resultados = []
    if len(llamadas) > agent.MAX_LLAMADAS_POR_RESPUESTA:
        t.emitir("limit_reached", "aplicacion", "aplicacion",
                 "El modelo pidió {} herramientas en una respuesta; el máximo es {}. No se ejecutó ninguna.".format(
                     len(llamadas), agent.MAX_LLAMADAS_POR_RESPUESTA),
                 {"limite": "llamadas_por_respuesta", "valor": len(llamadas), "maximo": agent.MAX_LLAMADAS_POR_RESPUESTA},
                 concepto="W05")
        return "limite"
    if es_fixture:
        # La fixture no forma parte de la conversación real: se ejecuta, pero no se reenvía al modelo.
        for llamada in llamadas:
            resultados.append({"tool_call_id": llamada["id"], "resultado": ejecutar(llamada["nombre"], llamada["argumentos"])})
        siguiente = []
    else:
        messages.append(mensaje)
        for llamada in llamadas:
            resultado = ejecutar(llamada["nombre"], llamada["argumentos"])
            messages.append(agent.mensaje_resultado(llamada["id"], resultado))
            resultados.append({"tool_call_id": llamada["id"], "resultado": resultado})
        t.sincronizar_historial(messages, codigo={"archivo": "agent.py", "funcion": "mensaje_resultado"})
        siguiente = []
        if llamadas:
            respuesta2 = obs.request(messages, ctx.tools.HERRAMIENTAS)
            if _no_final(ctx, respuesta2):
                return "error"
            siguiente = obs.extraer_llamadas(respuesta2["message"] or {})
            if not siguiente:
                _final_de_texto(ctx, respuesta2)

    t.nuevo_caso("llamada_manual", "Llamada construida a mano (no la pidió el modelo)",
                 {"nota": "Se pasa a dispatch y no se agrega al historial."})
    manual = {"id": "manual_001", "nombre": "reservar_taller",
              "argumentos": json.dumps({"id": "T01", "personas": ctx.args.personas})}
    t.emitir("tool_call_received", "sistema", "solicitud",
             "Llamada construida a mano: reservar_taller (manual_001). No la pidió el modelo.",
             {"tool_call_id": manual["id"], "nombre": manual["nombre"], "argumentos_texto": manual["argumentos"],
              "argumentos": _json_o_nada(manual["argumentos"]), "manual": True}, concepto="W04")
    t.pendientes = [{"id": manual["id"], "nombre": manual["nombre"]}]
    rechazo = ejecutar(manual["nombre"], manual["argumentos"])

    t.emitir("step_summary", "sistema", None,
             "Cada resultado vuelve con el ID de su llamada. La llamada desconocida no ejecutó nada.",
             {"etapa": "W04", "resultados": resultados, "siguiente_propuesta": siguiente,
              "manual": {"llamada": manual, "resultado": rechazo}, "fixture": es_fixture}, concepto="W04")
    return "completado"


_MOTIVOS = {
    "respuesta_truncada": "La respuesta se cortó por el límite de tokens (finish_reason: length). No es una respuesta final válida.",
    "filtro_contenido": "El proveedor bloqueó la respuesta (finish_reason: content_filter). No es una respuesta final válida.",
    "generacion_interrumpida": "La generación se interrumpió (finish_reason: error). El texto parcial no es una respuesta final válida.",
    "error_protocolo": "La respuesta no trae herramientas ni un final normal.",
}
_VEREDICTOS = {
    "coincide": "COINCIDE con el cálculo independiente.",
    "contradice": "CONTRADICE el cálculo independiente.",
    "sin_respaldo": "El dato coincide, pero ninguna cotización lo respalda.",
    "requiere_revision": "La respuesta no es el JSON esperado: requiere revisión manual.",
    "sin_respuesta": "No hay respuesta final que verificar.",
}


def _una_corrida(ctx, presupuesto, verificar):
    import tools
    import verify

    t, args = ctx.traza, ctx.args
    pregunta = construir_pregunta(presupuesto, args.personas, args.modalidad)
    t.emitir("user_request", "usuario", "usuario", pregunta, {"pregunta": pregunta, "presupuesto": presupuesto}, concepto="W01")
    resultado = ctx.agent.run(pregunta, ctx.provider, observador=t)
    t.sincronizar_historial(resultado["messages"])
    estado = resultado["estado"]
    if estado == "todo_pendiente":
        raise resultado["excepcion"]
    if estado == "final":
        formato = verify.leer_respuesta_final(resultado["respuesta"])["formato"]
        t.emitir("final_response", "aplicacion", "respuesta_final", "Respuesta final: " + resultado["respuesta"],
                 {"contenido": resultado["respuesta"], "formato": formato}, concepto="W05")
    elif estado == "limite":
        if resultado["motivo"] == "peticiones":
            texto = "Se alcanzó el máximo de {} peticiones sin respuesta final. Esto no es un éxito.".format(resultado["valor"])
            maximo = ctx.agent.MAX_PETICIONES
        else:
            texto = "El modelo pidió {} herramientas en una respuesta; el máximo es {}. No se ejecutó ninguna.".format(
                resultado["valor"], ctx.agent.MAX_LLAMADAS_POR_RESPUESTA)
            maximo = ctx.agent.MAX_LLAMADAS_POR_RESPUESTA
        t.emitir("limit_reached", "aplicacion", "aplicacion", texto,
                 {"limite": resultado["motivo"], "valor": resultado["valor"], "maximo": maximo}, concepto="W05")
    else:
        motivo = resultado.get("motivo")
        texto = resultado.get("mensaje") or _MOTIVOS.get(motivo, "Error: {}".format(motivo))
        if motivo == "proveedor":
            texto = texto.rstrip(". ") + ". Esto es un fallo de la API, no una respuesta del modelo."
        t.emitir("run_error", "aplicacion", "aplicacion", texto,
                 {"codigo": motivo, "mensaje": texto, "tipo": resultado.get("tipo")}, concepto="W05")

    if verificar:
        t.puerta("verificacion", "verificador")
        catalogo = tools.catalogo()
        esperado = verify.expected(catalogo, args.personas, presupuesto, args.modalidad, "inicial")
        if estado == "final":
            comparacion = verify.comparar(resultado["respuesta"], catalogo, args.personas, presupuesto,
                                          args.modalidad, "inicial", t.ejecutadas)
        else:
            comparacion = {"veredicto": "sin_respuesta", "comprobaciones": [], "esperado": esperado, "obtenido": None}
        t.emitir("verification_completed", "verificador", "verificador",
                 "Presupuesto {} MXN · {}".format(presupuesto, _VEREDICTOS[comparacion["veredicto"]]),
                 dict(comparacion, presupuesto=presupuesto, personas=args.personas, modalidad=args.modalidad),
                 concepto="W06", codigo={"archivo": "verify.py", "funcion": "comparar"})
    return estado


def paso_agente(ctx, verificar):
    """W05: run(pregunta, provider). W06: run y verificación con el presupuesto elegido y con 300."""
    args = ctx.args
    if not verificar:
        return _una_corrida(ctx, args.presupuesto, False)
    presupuestos = [args.presupuesto] + ([PRESUPUESTO_NEGATIVO] if args.presupuesto != PRESUPUESTO_NEGATIVO else [])
    estados = []
    for n, presupuesto in enumerate(presupuestos, start=1):
        if args.modo == "mock":
            import simulador

            simulador.activar(args.escenario)
        ctx.traza.nuevo_caso("presupuesto_{}".format(presupuesto),
                             "Corrida {} de {} · presupuesto {} MXN{}".format(
                                 n, len(presupuestos), presupuesto,
                                 " (caso negativo)" if presupuesto == PRESUPUESTO_NEGATIVO else ""),
                             {"presupuesto": presupuesto, "corrida": n, "corridas": len(presupuestos)})
        estados.append(_una_corrida(ctx, presupuesto, True))
    return next((e for e in estados if e != "final"), "final")


def describir_todo(error):
    """Qué TODO falta, a partir del NotImplementedError del esqueleto."""
    marcos = [m for m in traceback.extract_tb(error.__traceback__) if Path(m.filename).name in ("agent.py", "provider.py")]
    marco = marcos[-1] if marcos else traceback.extract_tb(error.__traceback__)[-1]
    etapa = re.search(r"TODO (W0\d)", str(error))
    return {"etapa_todo": etapa.group(1) if etapa else None, "archivo": Path(marco.filename).name,
            "funcion": marco.name, "linea": marco.lineno, "mensaje": str(error)}


def ejecutar_paso(agent, args, traza):
    import provider
    import tools

    provider.MODO = args.modo
    if args.modo == "mock":
        import simulador

        simulador.activar(args.escenario)
    ctx = Contexto(agent, provider, tools, traza, args)
    comando = "agent.py --step {} --{}".format(args.step, args.modo)
    parametros = {"presupuesto": args.presupuesto, "personas": args.personas, "modalidad": args.modalidad}
    datos = {"comando": comando, "python": sys.version.split()[0], "parametros": parametros, "paso": args.step}
    if args.modo == "mock":
        import simulador

        datos["escenario_descripcion"] = simulador.ESCENARIOS[args.escenario][0]
    else:
        datos["modelo"] = os.environ.get("MODEL_ID")
    traza.emitir("run_started", "sistema", None,
                 comando + (" · escenario {}".format(args.escenario) if args.modo == "mock" else ""), datos)
    pasos = {1: paso_1, 2: paso_2, 3: paso_3, 4: paso_4}
    try:
        if args.step in pasos:
            estado = pasos[args.step](ctx)
        else:
            estado = paso_agente(ctx, verificar=(args.step == 6))
    except NotImplementedError as e:
        info = describir_todo(e)
        traza.emitir("todo_pending", "aplicacion", "aplicacion",
                     "Falta completar: TODO {} en {} · {}".format(info["etapa_todo"] or "?", info["archivo"], info["funcion"]),
                     info, origen={"archivo": info["archivo"], "linea": info["linea"], "funcion": info["funcion"]},
                     codigo={"archivo": info["archivo"], "funcion": info["funcion"]})
        estado = "todo_pendiente"
    except provider.ErrorProveedor as e:
        texto = e.mensaje.rstrip(". ") + ". Esto es un fallo de la API, no una respuesta del modelo."
        traza.emitir("run_error", "aplicacion", "aplicacion", texto,
                     {"codigo": "proveedor", "mensaje": texto, "tipo": e.tipo}, concepto="W01")
        estado = "error"
    except SystemExit:
        raise
    except Exception as e:  # Un error en el código: se muestra, sanitizado, sin ocultarlo.
        texto = "Excepción {}: {}".format(type(e).__name__, e)
        traza.emitir("run_error", "aplicacion", "aplicacion", texto,
                     {"codigo": "excepcion", "mensaje": texto, "traceback": "".join(traceback.format_exc(limit=6))[-3000:]})
        estado = "error"
    traza.emitir("run_finished", "sistema", None,
                 "Estado: {} · {} petición(es) al modelo".format(estado, traza.peticiones_totales),
                 {"estado": estado, "duracion_ms": int((time.monotonic() - traza.t0) * 1000),
                  "peticiones": traza.peticiones_totales})
    if estado in ("final", "completado"):
        return SALIDA["ok"]
    if estado == "todo_pendiente":
        return SALIDA["todo"]
    return SALIDA["sin_final"]


def main(agent, argv):
    import simulador

    parser = argparse.ArgumentParser(prog="agent.py", description="ORIGAMI — Agent Playground · Workshop 01")
    modo = parser.add_mutually_exclusive_group()
    modo.add_argument("--mock", action="store_true", help="Modo simulado: sin clave, sin red y sin costo (predeterminado).")
    modo.add_argument("--live", action="store_true", help="Modo real: OpenRouter con API_KEY y MODEL_ID del entorno o de .env.")
    parser.add_argument("--check", action="store_true",
                        help="Comprueba el entorno sin red ni clave. Con --live: clave y modelo, sin pedirle nada al modelo.")
    parser.add_argument("--step", type=int, choices=sorted(ETAPAS), metavar="N", help="Etapa a ejecutar (1–6).")
    parser.add_argument("--escenario", default="normal", choices=sorted(simulador.ESCENARIOS),
                        help="Solo en modo simulado.")
    parser.add_argument("--presupuesto", type=int, default=500, help="MXN, de 1 a 10000 (predeterminado 500).")
    parser.add_argument("--personas", type=int, default=2, help="De 1 a 10 (predeterminado 2).")
    parser.add_argument("--modalidad", default="virtual", choices=MODALIDADES)
    parser.add_argument("--eventos", action="store_true", help="Eventos JSON para el visualizador.")
    args = parser.parse_args(argv)
    args.modo = "live" if args.live else "mock"

    if args.check:
        traza = Traza("PREP", None, args.modo, args.eventos)
        traza.emitir("run_started", "sistema", None, "agent.py --check" + (" --live" if args.live else ""),
                     {"comando": "agent.py --check" + (" --live" if args.live else ""), "python": sys.version.split()[0]})
        if args.live:
            import provider

            return comprobar_conexion(traza, provider)
        return comprobar_entorno(traza)

    if args.step is None:
        parser.print_help()
        return SALIDA["configuracion"]
    if sys.version_info < VERSION_MINIMA:
        print("Se requiere Python 3.11 o superior; se encontró {}. Prueba con python3 o py -3.".format(
            sys.version.split()[0]))
        return SALIDA["configuracion"]
    if not PRESUPUESTO_MIN <= args.presupuesto <= PRESUPUESTO_MAX:
        parser.error("--presupuesto debe estar entre {} y {}".format(PRESUPUESTO_MIN, PRESUPUESTO_MAX))
    if args.personas not in PALABRAS_PERSONAS:
        parser.error("--personas debe estar entre 1 y 10")
    if args.live and args.escenario != "normal":
        parser.error("los escenarios solo existen en modo simulado (--mock)")

    traza = Traza(ETAPAS[args.step], args.escenario, args.modo, args.eventos, ciclo=args.step >= 5)
    if args.live:
        cargar_env()
        faltan = faltantes_live()
        if faltan:
            texto = ("Faltan variables de entorno: {}. El modo real no puede iniciar; usa el modo simulado "
                     "(--mock) o define las variables en .env.").format(", ".join(faltan))
            traza.emitir("run_error", "aplicacion", "aplicacion", texto, {"codigo": "configuracion", "mensaje": texto})
            traza.emitir("run_finished", "sistema", None, "Estado: configuracion",
                         {"estado": "error", "duracion_ms": 0, "peticiones": 0})
            return SALIDA["configuracion"]
        if not args.eventos:
            print("EJECUCIÓN REAL — PROVEEDOR DE IA REAL · modelo: {} · hasta {} petición(es) a OpenRouter".format(
                os.environ["MODEL_ID"], PETICIONES_POR_ETAPA[args.step]))
    elif not args.eventos:
        print("EJECUCIÓN SIMULADA — SIN MODELO DE IA REAL · escenario: {}".format(args.escenario))
    return ejecutar_paso(agent, args, traza)
