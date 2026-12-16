# Modo simulado y modo real · ORIGAMI — Agent Playground

Los dos modos ejecutan **el mismo código**: `provider.py` arma la petición, la envía con `urllib.request.urlopen`, revisa los errores y extrae la respuesta. Lo único que cambia es quién responde a `urlopen`.

| | Simulado (`--mock`, predeterminado) | Real (`--live`) |
|---|---|---|
| Quién responde | `simulador.py`, en tu equipo | OpenRouter, que envía la petición a la empresa que ejecuta el modelo |
| Clave | No se usa | `API_KEY` de OpenRouter (`sk-or-v1-…`) |
| Modelo | `modelo-simulado` (o `MODEL_ID` si existe, solo como nombre) | `MODEL_ID`, un modelo de OpenRouter que admita herramientas |
| Red | Bloqueada: cualquier conexión falla | Solo `openrouter.ai`, con TLS |
| Costo | Ninguno | El del modelo; la respuesta informa `usage.cost` |
| Rótulo en la interfaz | **EJECUCIÓN SIMULADA — SIN MODELO DE IA REAL** · SIMULATED EXECUTION — NO REAL AI MODEL | **EJECUCIÓN REAL — PROVEEDOR DE IA REAL** · LIVE EXECUTION — REAL AI PROVIDER |
| Escenarios de fallo | Sí (`--escenario`) | No: el modelo real responde lo que responde |

## Modo simulado

- Funciona sin clave, sin internet y sin costo.
- **No es un guion fijo.** El simulador lee el historial que le envías y decide con reglas documentadas en `simulador.py`:
  - Sin herramientas declaradas, responde con texto.
  - Con herramientas y sin resultados, pide `buscar_talleres`.
  - Con talleres, pide `cotizar` para los candidatos.
  - Con cotizaciones, responde el JSON final.
  
  Si tu código no agrega los resultados al historial, el simulador no los ve, y lo notarás.
- Sus respuestas tienen el mismo formato que las de OpenRouter y van rotuladas: las respuestas en texto libre empiezan con `[Respuesta simulada]`, y en todas el campo `provider` dice `Simulador local`. La respuesta final del ciclo es el JSON pequeño `{"id", "total"}`, sin prefijo, porque el verificador la lee.
- Los escenarios provocan a propósito un comportamiento concreto. Los que siguen son algunos; la lista completa sale con `python agent.py --help` o en el selector de la interfaz:

  | Escenario | Qué provoca |
  |---|---|
  | `respuesta_falsa` | El modelo declara un total de 180: el ciclo termina y el verificador lo contradice |
  | `herramienta_desconocida` | El modelo pide `reservar_taller`: Python lo rechaza sin ejecutar nada |
  | `argumentos_invalidos` | `personas: "dos"`: error estructurado |
  | `llamadas_infinitas` | El modelo nunca termina: el ciclo se corta en 4 peticiones |
  | `demasiadas_llamadas` | Tres llamadas en una respuesta: se supera el máximo de 2 |
  | `truncada`, `filtro_contenido`, `generacion_interrumpida` | `finish_reason` que no es una respuesta final válida |
  | `error_401`, `error_402`, `error_429`, `error_502`, `error_503`, `error_en_200`, `timeout`, `json_invalido`, `incompleta` | Fallos de la API, mostrados como fallos de la API y no como respuestas del modelo |

## Modo real con OpenRouter

### Configurar

1. Crea una clave en OpenRouter y, si vas a usar un modelo de pago, carga créditos. Una suscripción a ChatGPT u otro producto de chat **no** incluye créditos de API.
2. Copia `.env.example` como `.env`, en la misma carpeta que `agent.py`, y completa:

   ```text
   API_KEY=sk-or-v1-...
   MODEL_ID=autor/modelo
   MAX_OUTPUT_TOKENS=800
   ```

   `.env` está en `.gitignore`. No lo subas, no lo compartas y no pases la clave como argumento: `agent.py` no la acepta así.
3. Comprueba sin costo:

   ```bash
   python agent.py --check --live
   ```

   Consulta a OpenRouter tres cosas, sin pedirle nada al modelo:
   - que la clave es válida y sus límites;
   - que `MODEL_ID` aparece entre los modelos que admiten herramientas, y su precio;
   - que el modelo acepta el límite de salida que usamos (`max_completion_tokens`).
4. Ejecuta una etapa:

   ```bash
   python agent.py --step 5 --live
   ```

   En la interfaz, el botón **Real** solo se habilita si el servidor encuentra `API_KEY` y `MODEL_ID`. Antes de cada ejecución, la interfaz dice cuántas peticiones al modelo hará y pide confirmar el posible costo.

### Peticiones por etapa

| Etapa | Peticiones al modelo (máximo) |
|---|---:|
| W01 | 1 |
| W02 | 3 |
| W03 | 1 |
| W04 | 2 |
| W05 | 4 |
| W06 | 8 (dos ejecuciones: presupuesto elegido y 300 MXN) |

Un recorrido completo hace entre 16 y 19 peticiones.

### Modelos gratuitos (`:free`)

Según la documentación de OpenRouter:
- El límite es de 20 peticiones por minuto.
- Por día son 50 peticiones si la cuenta compró menos de 10 créditos, y 1000 si compró más.
- La política de datos permite proveedores que guardan los datos y pueden usarlos para entrenar.

El caso del taller es ficticio. Aun así, **no escribas datos personales**.

### Qué se envía y qué no

- **Se envía:**
  - el payload de Chat Completions (`model`, `messages`, `tools`, `max_completion_tokens`);
  - `provider.require_parameters: true`, para que OpenRouter solo use proveedores que acepten herramientas;
  - la cabecera `Authorization: Bearer`.
- **No se envía:**
  - las cabeceras opcionales de atribución de la app;
  - parámetros de razonamiento.
- **Nunca sale de tu equipo hacia la interfaz:**
  - la clave (el navegador solo sabe si existe);
  - las cabeceras;
  - el razonamiento interno que algunos modelos devuelven.

### Límites de ejecución

| Límite | Valor |
|---|---|
| Espera por petición | 15 s (`TIMEOUT_S` en `provider.py`) |
| Tamaño máximo de respuesta | 1 MB |
| Peticiones por ejecución del ciclo | 4 |
| Llamadas a herramientas por respuesta | 2 |
| Reintentos automáticos | Ninguno |
| Tiempo de trabajo por ejecución desde la interfaz | 150 s, sin contar las pausas del paso a paso |

Una petición que ya salió no se puede cancelar: **Reiniciar** detiene el proceso local, pero no la petición en OpenRouter.

### Si el modo real falla

El error se muestra como un fallo de la API: clave inválida (401), sin créditos (402), demasiadas peticiones (429), proveedor caído (502/503) o tiempo agotado. No se presenta como una respuesta del modelo. Vuelve al modo simulado y sigue con el taller; nada del recorrido depende del modo real.

### Aún sin confirmar con una clave real

Nada de esto se ha ejecutado contra OpenRouter todavía, porque falta una clave para probarlo. Antes del taller hay que confirmar con `--check --live` y una ejecución completa:
- el nombre del límite de salida que acepta el modelo elegido;
- que `require_parameters` no deja al modelo sin proveedor;
- que 15 s alcanzan.

Ver [LIMITACIONES.md](LIMITACIONES.md).
