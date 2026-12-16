# Contrato de eventos v1 · ORIGAMI — Agent Playground

> **Estado: implementado (15-dic-2026).** Lo emiten `infra.py` (traza) y `visualizer/server.py`; lo consume `visualizer/events.js`. Lo comprueban `visualizer/tests/test_api.py` (orden, IDs, ausencia de la clave) y `visualizer/tests/test_reductor.py` (eventos reales aplicados al reducer).
> Requisitos: PM §12; W3 «la traza registra eventos observables, no pensamientos del modelo». Arquitectura en `docs/ARQUITECTURA.md` §5 (repositorio de facilitación).

## 1. Qué es y qué no es

- Un evento describe algo que **ya ocurrió** en el proceso de Python (o que está a punto de ocurrir, en el caso de `gate_waiting`). La interfaz no crea eventos ni los deduce: solo los dibuja.
- No es streaming del proveedor. El modelo responde siempre completo; los eventos son el registro de nuestra aplicación.
- Nunca contiene: la clave, cabeceras HTTP, razonamientos internos del modelo ni datos fuera de la allowlist de cada tipo.

## 2. Transporte

1. `agent.py … --eventos` escribe cada evento en stdout en una línea: `@@ORIGAMI@@ {json}`. Cualquier otra línea de stdout se convierte en `console_output`; stderr, en `run_error` con el traceback sanitizado.
2. `visualizer/server.py` añade el campo `run`, guarda hasta 3000 eventos por ejecución en memoria y los entrega en `GET /api/eventos?desde=N`, donde `N` es la posición en la lista. La interfaz consulta cada 250 ms mientras hay ejecución y deja de hacerlo al recibir `terminada: true`. Después de `run_finished` el servidor descarta cualquier evento más de esa ejecución.
3. Sin `--eventos`, los mismos eventos se imprimen como texto legible en la terminal.

El punto 2 describe la interfaz anterior, que solo queda en el repositorio de facilitación (`/playground`). En la plataforma del curso (D-79, D-80), el transporte es un archivo:

4. `python comprobar.py ver N` ejecuta `agent.py --step N --mock --eventos` y lee su stdout. Solo pasan al registro las líneas que tienen la forma exacta de un evento del motor en esa corrida: los 16 campos del sobre, `v: 1`, un tipo de §4, la etapa, el modo y el escenario de la corrida, `seq` consecutivo y `t_ms` creciente. El resto se muestra en la terminal como `[tu programa]` y se cuenta en `lineas_programa`. Si dos líneas dicen ser el mismo `seq`, una la imprimió el programa: la corrida queda marcada `conflicto_seq` y la terminal y la página dicen que no es confiable (D-91).
5. Archivos en `.origami/eventos/`: `<run>.jsonl` (un evento por línea, en orden), `<run>.meta.json` (estado, `paso_a_paso`, `incompleto`, `rechazadas`, `lineas_programa`, `conflicto_seq`) y `actual.json` (la corrida más reciente). Se guardan las últimas 20 corridas.
6. El servidor solo lee esos archivos: `GET /api/curso/corrida?id=…&desde=N` y `GET /api/curso/corridas`. Ignora una última línea a medio escribir y tacha claves al servir. La página consulta cada 1,5 s.

## 3. Sobre común

```json
{
  "v": 1,
  "seq": 7,
  "run": "r-003",
  "ts": "2026-12-15T18:42:01.123Z",
  "t_ms": 834,
  "modo": "mock",
  "escenario": "normal",
  "etapa": "W05",
  "concepto": "W03",
  "iteracion": 1,
  "tipo": "tool_call_received",
  "componente": "proveedor",
  "nodo": "solicitud",
  "resumen": "El modelo solicita buscar_talleres (call_sim_001).",
  "datos": {},
  "origen": {"archivo": "agent.py", "linea": 57, "funcion": "ciclo"}
}
```

| Campo | Tipo | Regla |
|---|---|---|
| `v` | int | Versión del contrato. Siempre 1 en esta versión |
| `seq` | int | Empieza en 1 y aumenta de uno en uno dentro de una ejecución. Lo asigna el emisor (`infra.Traza`). El servidor no lo reordena; las pruebas comprueban que llega creciente y sin repeticiones. Los eventos que añade el servidor (`console_output`, y `run_error`/`run_finished` cuando el proceso muere o se agota el tiempo) no llevan `seq` |
| `run` | str | Identificador de ejecución, `r-NNN`, contador del servidor desde que arrancó. Lo añade el servidor; no aparece en la línea emitida por `agent.py` |
| `ts` | str | ISO-8601 en UTC con milisegundos |
| `t_ms` | int | Milisegundos desde `run_started`. Las duraciones que muestra la interfaz salen de aquí; nunca se inventan |
| `modo` | str | `mock` o `live` |
| `escenario` | str o null | Nombre del escenario en modo simulado; `null` en modo real |
| `etapa` | str | Etapa que se está ejecutando: `PREP`, `W01`…`W06` |
| `concepto` | str o null | Etapa que introduce el concepto del evento (por ejemplo, una tool call es concepto `W03` aunque ocurra en `W05`). Lo usa el Code Inspector |
| `iteracion` | int o null | Número de petición al modelo dentro de la ejecución (1–4) |
| `tipo` | str | Uno de la tabla §4 |
| `componente` | str | `usuario`, `aplicacion`, `proveedor`, `validacion`, `herramienta`, `verificador`, `sistema` |
| `nodo` | str o null | ID del nodo del Agent Flow que corresponde al evento (ver INTERFAZ.md §2) |
| `resumen` | str | Una frase en español, como máximo 160 caracteres |
| `datos` | object | Solo los campos de la allowlist de su tipo; cadenas recortadas a 2000 caracteres con la marca `…[recortado]` |
| `origen` | object o null | Archivo, línea y función reales del código que provocó el evento. `null` si no aplica |
| `codigo` | object o null | Opcional. Función del repositorio que el Code Inspector debe mostrar cuando `origen` apunta a otra (por ejemplo `tools.py cotizar` en `tool_executed`): {`archivo`, `funcion`}. Se añadió en el MVP |

## 4. Tipos de evento

| `tipo` | Emite | `nodo` | `datos` (allowlist) |
|---|---|---|---|
| `run_started` | infra | — | `comando` (sin variables de entorno), `python`, `parametros` {`presupuesto`, `personas`, `modalidad`} |
| `case_started` | infra | — | `caso`, `titulo` y datos del caso (por ejemplo `presupuesto`). Separa las corridas de una misma ejecución: los dos turnos de W02, la llamada construida a mano de W04 y las dos corridas de W06. La interfaz reinicia el diagrama en cada uno |
| `check_result` | infra (PREP) | — | `comprobacion`, `ok`, `detalle`, `archivo` (si aplica). En `--check --live`, además los datos de la clave y del modelo sin la clave |
| `user_request` | infra | `usuario` | `pregunta` |
| `history_updated` | traza | `historial` | `agregados`: lista de mensajes resumidos (§5); `total` |
| `iteration_started` | traza | `aplicacion` | `iteracion`, `maximo` (4) |
| `gate_waiting` | traza | según `antes_de` | `antes_de`: `provider_request`, `tool_dispatch` o `verificacion` (W06); `tool_call_id` si aplica |
| `provider_request` | traza | `modelo` | `endpoint`, `model`, `num_mensajes`, `herramientas` (solo nombres), `limite_salida` {`campo`, `valor`}, `require_parameters`, `payload_abreviado` (§5) |
| `provider_response` | traza | `modelo` | `finish_reason`, `native_finish_reason`, `atendido_por` (campo `provider` de OpenRouter), `usage` {`prompt_tokens`, `completion_tokens`, `total_tokens`, `cost`}, `contenido` (texto del mensaje, recortado), `num_tool_calls`, `duracion_ms`, `respuesta_cruda` (el JSON que devolvió `enviar()`, tal cual, limpio de claves; D-95), `extraido` (lo que devolvió `extraer()`: `message`, `finish_reason`, `usage`; D-95) |
| `provider_error` | traza | `modelo` | `tipo_error` (`http`, `proveedor` = objeto `error` en el cuerpo aunque el estado sea 200, `red`, `timeout`, `json_invalido`, `respuesta_incompleta`, `respuesta_grande`, `configuracion`), `estado_http`, `codigo_proveedor`, `mensaje`, `respuesta_cruda` (solo si `enviar()` llegó a devolver un cuerpo, por ejemplo un error dentro de un 200; D-95) |
| `fixture_used` | infra (W03/W04, modo real) | `solicitud` | `archivo`, `descripcion`, `contenido_del_modelo`: el modelo real no pidió herramientas y se muestra la fixture rotulada |
| `tool_call_received` | traza | `solicitud` | `tool_call_id`, `nombre`, `argumentos_texto` (cadena JSON tal como llegó), `argumentos` (objeto o `null` si no es JSON válido) |
| `tool_validated` | traza | `validacion` | `tool_call_id`, `nombre`, `argumentos` |
| `tool_rejected` | traza | `validacion` | `tool_call_id`, `nombre`, `codigo`, `mensaje`, `campo` |
| `tool_executed` | traza | `ejecucion` | `tool_call_id`, `nombre`, `resultado` (recortado), `duracion_ms` |
| `tool_result_appended` | traza | `resultado` | `tool_call_id`, `indice_mensaje`, `ok` |
| `final_response` | run | `respuesta_final` | `contenido`, `formato` (`json`, `json_invalido`, `texto_libre`) |
| `limit_reached` | run | `aplicacion` | `limite` (`peticiones` o `llamadas_por_respuesta`), `valor`, `maximo` |
| `run_error` | run / servidor | `aplicacion` | `codigo` (`respuesta_truncada`, `filtro_contenido`, `generacion_interrumpida`, `error_protocolo`, `proveedor`, `configuracion`, `excepcion`; del servidor: `proceso`, `tiempo_agotado`), `mensaje`, `tipo` (tipo de error del proveedor), `traceback` (sanitizado, solo para `excepcion` y `proceso`) |
| `todo_pending` | run | `aplicacion` | `etapa_todo` (`W01`…`W05`), `archivo`, `funcion`, `linea`, `mensaje`. El campo `codigo` del evento apunta a esa función |
| `step_summary` | infra (W01–W04) | — | Resumen de la etapa para el panel Resultado. W01: `mensaje`, `finish_reason`, `usage`. W02: `sin_historial` y `con_historial`, cada uno {`messages`, `respuesta`}. W03: `llamadas`, `ejecutadas` (0), `fixture`. W04: `resultados`, `siguiente_propuesta`, `manual` {`llamada`, `resultado`}, `fixture` |
| `verification_completed` | infra (W06) | `verificador` | `veredicto` (`coincide`, `contradice`, `sin_respaldo`, `requiere_revision`, o `sin_respuesta` cuando el ciclo terminó sin respuesta final), `presupuesto`, `personas`, `esperado` {`candidatos`, `sin_opcion`}, `obtenido` {`id`, `total`, `formato`}, `comprobaciones`: [{`nombre`, `esperado`, `obtenido`, `ok`}] |
| `console_output` | servidor | — | `texto` (recortado, sanitizado) |
| `run_finished` | infra / servidor | — | `estado` (`final` en W05/W06, `completado` en W01–W04, `error`, `limite`, `todo_pendiente`, `check_ok`, `check_fallo`, `cancelado`, `tiempo_agotado`), `duracion_ms`, `peticiones`. Siempre es el último evento de la ejecución y aparece una sola vez |

Reglas de orden por cada petición al modelo:

```text
history_updated* → tool_result_appended* → iteration_started → gate_waiting → provider_request
→ provider_response | provider_error → tool_call_received*
→ por cada llamada: gate_waiting → tool_validated | tool_rejected → tool_executed (solo si fue validada)
```

`tool_result_appended` aparece **antes de la petición siguiente**, porque se detecta al comparar el historial con el de la petición anterior. `final_response`, `limit_reached`, `run_error` o `todo_pending` cierran la ejecución, seguidos siempre de `run_finished`.

## 5. Formas abreviadas

**Mensaje resumido** (en `history_updated.agregados`):

```json
{"indice": 3, "role": "assistant", "content": null,
 "tool_calls": [{"id": "call_sim_001", "nombre": "buscar_talleres",
                 "argumentos": "{\"modalidad\": \"virtual\", \"nivel\": \"inicial\", \"personas\": 2}"}],
 "tool_call_id": null, "iteracion": 1}
```

**Payload abreviado** (en `provider_request.payload_abreviado`): el payload real con `messages` sustituido por `[{"role", "content" recortado a 120 caracteres, "tool_calls" con id y nombre, "tool_call_id"}]` y `tools` sustituido por los nombres. Nunca contiene cabeceras.

## 6. Sanitización

1. Allowlist de campos de `datos` por tipo (tabla §4); cualquier otro campo se descarta.
2. Recorte de cadenas a 2000 caracteres (`content` de mensajes: 120 en el payload abreviado).
3. Redacción: el valor exacto de `API_KEY` (si existe en el entorno del proceso) y las cadenas con forma de clave (`sk-or-v1-` seguido de 64 caracteres hexadecimales, formato de OpenRouter, o `sk-` seguido de 16 o más caracteres válidos) se sustituyen por `[REDACTADO]` en todo el evento, incluido el traceback.
4. Sin campos de razonamiento: OpenRouter puede devolver `reasoning` y `reasoning_details` dentro del mensaje. Los eventos solo copian `role`, `content`, `tool_calls` y `tool_call_id`; cualquier otro campo del mensaje se ignora (D-42).

## 7. Compatibilidad

- Un cambio que añade un campo opcional mantiene `v: 1`. Quitar o renombrar un campo, o cambiar su significado, exige `v: 2` y actualizar este documento, `events.js` y sus pruebas.
- La interfaz muestra los tipos desconocidos en la traza con su nombre, sin cambiar ningún nodo.

## 8. Ejemplo completo (escenario `normal`, modo simulado, `--step 5`)

```text
seq tipo                    nodo             resumen
 1  run_started             —                agent.py --step 5 --mock
 2  user_request            usuario          ¿Qué taller virtual inicial tiene cupo para dos personas…?
 3  history_updated         historial        2 mensajes: system, user
 4  iteration_started       aplicacion       Petición 1 de 4
 5  gate_waiting            modelo           Antes de enviar la petición 1
 6  provider_request        modelo           2 mensajes, 2 herramientas declaradas
 7  provider_response       modelo           finish_reason: tool_calls · 1 llamada
 8  tool_call_received      solicitud        buscar_talleres (call_sim_001)
 9  gate_waiting            validacion       Antes de ejecutar call_sim_001
10  tool_validated          validacion       buscar_talleres permitida; argumentos válidos
11  tool_executed           ejecucion        2 talleres: T01, T02
12  history_updated         historial        +2 mensajes: assistant (tool_calls), tool
13  tool_result_appended    resultado        Resultado de call_sim_001 en el mensaje 4
14  iteration_started       aplicacion       Petición 2 de 4
 …  (cotizar T01 y T02 en una misma respuesta: dos llamadas, dos resultados en orden)
 …  iteration_started       aplicacion       Petición 3 de 4
 …  provider_response       modelo           finish_reason: stop
 …  final_response          respuesta_final  {"id": "T01", "total": 360}
 …  run_finished            —                estado: final · 3 peticiones
```

La secuencia exacta depende de lo que responda el proveedor; esta es la del simulador con sus reglas documentadas, no una secuencia que la interfaz pueda suponer.
