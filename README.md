# origami-agent-workshop

Repositorio de ejercicios del **Workshop 01 de ORIGAMI · AI Engineering**. Aquí está el código real del agente que vas a completar, las pruebas de cada microdesafío y `comprobar.py`, la herramienta que usas en la terminal.

La **plataforma web de ORIGAMI** te guía paso a paso: explica cada idea, te dice qué archivo tocar, muestra el resultado de tus comprobaciones y dibuja lo que hizo el agente. **La terminal ejecuta, la página enseña:** escribes en estos archivos con tu editor, compruebas en tu terminal y la página lee los resultados. La página nunca ejecuta tu código ni cambia tus archivos.

> El modelo propone; Python ejecuta; la aplicación conserva el contexto y controla el ciclo; un verificador independiente comprueba el resultado.

## Requisitos

- **Python 3.11 o más nuevo.** Solo la biblioteca estándar: **no hay nada que instalar** (no uses `pip install`).
- **Git**, para clonar este repositorio (o descárgalo como ZIP).
- **Un editor**: VS Code o el que prefieras.
- **Un navegador**: Chrome, Edge, Brave o Firefox 153+. Safari todavía no deja que una página publicada lea tu servidor local.

El comando de Python se llama distinto según tu sistema. En esta guía se escribe `python`; usa el tuyo:

| Sistema | Comando |
|---|---|
| macOS y Linux | `python3` |
| Windows | `py -3` |

## Empezar

```bash
git clone <dirección de este repositorio>
cd origami-agent-workshop
code .
```

En la terminal, dentro de la carpeta:

```bash
python comprobar.py entorno
```

Revisa la versión de Python, los archivos, la configuración y el puerto del servidor local. No usa internet ni clave de API. Cada `FALLA` trae debajo cómo resolverla.

Después, inicia el servidor local y **deja esa terminal abierta** durante todo el taller:

```bash
python visualizer/server.py
```

Imprime un enlace a la plataforma que termina en `#conectar=` y un código. Ábrelo (Ctrl o Cmd + clic) y la página queda conectada a tu terminal. Si el navegador pregunta si la página puede acceder a dispositivos de tu red local, **permítelo**: solo lee `127.0.0.1`, que es tu propia computadora.

Para tus comandos, abre **otra** terminal en la misma carpeta (en VS Code: Terminal → Nueva terminal).

## Comandos del taller

| Comando | Qué hace |
|---|---|
| `python comprobar.py entorno` | Comprueba tu entorno |
| `python comprobar.py 1.1` | Comprueba el microdesafío W01.1 (también `1.2` y `1.3`) |
| `python comprobar.py 1` | Comprueba los tres microdesafíos de W01, en orden |
| `python comprobar.py ver 1` | Ejecuta el agente de W01 en modo simulado; Enter libera cada pausa |
| `python comprobar.py ver 1 --continuo` | La misma corrida, sin pausas |
| `python comprobar.py extra 1` | Ejercicio opcional del Cierre: `normalizar()` en `otro_proveedor.py`. No cuenta para tu progreso |
| `python comprobar.py estado` | Muestra tu progreso |
| `python comprobar.py recuperar 1` | Copia la solución de W01 sobre tu código (guarda antes una copia en `.respaldos/`) |
| `python comprobar.py reiniciar` | Vuelve a empezar desde cero (guarda antes una copia en `.respaldos/`) |
| `python agent.py --step 1 --mock` | Ejecuta el agente solo en la terminal, sin dejar registro para la página |

En W01 trabajas en un solo archivo: **`provider.py`**. Las regiones que completas están entre `# >>> TODO W01` y `# <<< TODO W01`.

## Qué hay en la carpeta

| Archivo o carpeta | Qué es |
|---|---|
| `provider.py` | La petición al proveedor del modelo. **Aquí trabajas en W01** |
| `agent.py` | El agente: el ciclo que conecta todo. Sus TODO son de etapas siguientes |
| `otro_proveedor.py` | Ejercicio opcional del Cierre: leer la respuesta de otro proveedor. No cuenta para tu progreso |
| `tools.py`, `verify.py`, `catalog.json` | La herramienta que ejecuta Python, el verificador y los datos del caso |
| `infra.py`, `simulador.py` | Infraestructura preparada: configuración, eventos y el proveedor simulado |
| `comprobar.py` | La herramienta de la terminal: comprueba, ejecuta y guarda resultados en `.origami/` |
| `visualizer/server.py` | El servidor local que deja a la plataforma leer `.origami/` y tus regiones de código |
| `plataforma.json` | La dirección de la plataforma a la que responde el servidor local. La completa quien facilita |
| `tests/` | Las pruebas de cada microdesafío |
| `checkpoints.dat` | La solución de cada etapa, empaquetada para que no la veas por accidente. La usan `python comprobar.py recuperar N` y «Ver la solución» de la página, que se habilita después de tu primer intento |
| `fixtures/` | Las respuestas simuladas del proveedor |
| `docs/` | Guía del participante, modos de ejecución y contrato de eventos |

## Qué hace (y qué no) el servidor local

- Escucha **solo en tu computadora** (`127.0.0.1`), puerto 8765 por defecto.
- **Solo lee**: tus resultados (`.origami/`), tus regiones TODO de `provider.py` y `agent.py`, y los eventos del agente.
- **No ejecuta nada, no cambia tus archivos y no lee tu `.env`** ni ninguna clave.
- Solo responde a la dirección de la plataforma que está en `plataforma.json` y pide el código de conexión que imprime al arrancar. Ese código se guarda en `.origami/servidor.json` para que la página se reconecte sola si reinicias el servidor; `python visualizer/server.py --nuevo-token` genera uno nuevo.

Detener el servidor: **Ctrl+C** en su terminal. Otro puerto: `python visualizer/server.py --puerto 8766`.

## Modo real (opcional, no necesario para el taller)

El taller entero funciona en **modo simulado**: sin clave, sin internet y sin costo. Si quieres probar con un modelo real, el modo real usa OpenRouter y puede tener costo. Solo se ejecuta desde tu terminal (`python agent.py --step 1 --live`) con tu clave en un archivo `.env`, que nunca se sube a Git. Instrucciones en [docs/MODOS.md](docs/MODOS.md). La plataforma nunca lo inicia ni lee tu clave.

## Si algo sale distinto

| Lo que ves | Qué hacer |
|---|---|
| `can't open file 'comprobar.py'` | Tu terminal no está en la carpeta del repositorio: `cd origami-agent-workshop` |
| `El puerto 8765 está ocupado` | Ya hay un servidor abierto (ciérralo con Ctrl+C) o usa `--puerto 8766` |
| La página dice «Sin conexión» | La terminal del servidor debe seguir abierta. Revisa el permiso de red local en el candado de la barra de direcciones |
| La página dice que el código no coincide | Abre el último enlace que imprimió el servidor |
| `FALLA · plataforma.json no indica plataforma_url` | Avisa a quien facilita: falta la dirección de la plataforma |

Más detalle en [docs/GUIA-PARTICIPANTE.md](docs/GUIA-PARTICIPANTE.md).
