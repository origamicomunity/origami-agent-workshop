# Guía para participantes · ORIGAMI — Agent Playground

No hace falta saber de IA, de agentes ni de APIs. Sí hace falta poder ejecutar Python, editar una función y reconocer listas, diccionarios y JSON.

**No se espera que memorices el código.** Lo importante es entender quién hace qué: el modelo propone, Python ejecuta, la aplicación conserva el contexto y controla el ciclo, y un verificador comprueba el resultado.

> **En esta versión, la plataforma cubre W01.** W02 a W06 se trabajan en la terminal (sección 4) hasta que sus lecciones lleguen a la página.

## 1. Instalación

1. Comprueba que tienes **Python 3.11 o superior**:

   | Sistema | Comando |
   |---|---|
   | macOS y Linux | `python3 --version` |
   | Windows | `py -3 --version` |

   Si la versión es menor, instala una más reciente desde [python.org](https://www.python.org/downloads/). No hay paquetes que instalar: todo usa la biblioteca estándar.

2. Abre la carpeta `origami-agent-workshop` (la que contiene `agent.py`) en VS Code o en tu editor, y abre una terminal en ella.

3. Comprueba el entorno:

   ```bash
   python comprobar.py entorno
   ```

   En esta guía se escribe `python`. Usa `python3` o `py -3` si así se llama en tu equipo.

   Por dentro ejecuta `python agent.py --check`: Python, catálogo y fixtures, sin red y sin clave. «Entorno listo» significa que puedes empezar; **no** significa que tu agente ya funcione.

## 2. Cómo se trabaja: la terminal ejecuta, la página enseña

| Dónde | Qué haces ahí |
|---|---|
| **La página** | Lees la lección y los microdesafíos, pides pistas, ves tu progreso y lo que hizo el agente. Solo lee: no ejecuta nada ni modifica tus archivos |
| **Tu editor** | Escribes el código real, en `provider.py` y `agent.py` |
| **La terminal** | Compruebas cada microdesafío y ejecutas al agente con `comprobar.py` |

La página es una dirección web que te da quien facilita el taller (empieza con `https://`). La página no puede ver tu computadora por sí sola: le das acceso de lectura arrancando un servidor local, en una terminal aparte:

```bash
python visualizer/server.py
```

El servidor imprime un enlace (`https://…/#conectar=8765-…`) y un **código de conexión** (`8765-…`). Abre el enlace con Ctrl o Cmd + clic, o pega el código en «Prepara tu entorno → 7. Conectar y confirmar». La página lo guarda en tu navegador y se reconecta sola.

- La primera vez, el navegador pregunta si la página puede acceder a otros dispositivos o apps de tu computadora o red local. **Permítelo**: solo lee `127.0.0.1`, que es tu propia computadora.
- Funciona en Chrome, Edge, Brave y Firefox. **Safari no** puede leer `127.0.0.1` desde una página `https://`.
- Deja esa terminal abierta y usa otra para los comandos. La página se actualiza sola cada vez que la terminal termina algo.
- El servidor solo escucha en `127.0.0.1`, solo responde a la dirección de la plataforma escrita en `plataforma.json` y nunca lee `.env`.

## 3. W01 en la plataforma

El recorrido: **Preparación → Introducción → Aprende (6 ideas) → W01.1 → W01.2 → W01.3 → Observa al agente → Cierre**. La barra lateral marca dónde estás y qué completaste. Nada se bloquea: puedes ir a cualquier parte.

### Aprende

Seis páginas cortas, una idea cada una: el modelo vive en otra computadora, petición y respuesta, JSON, el payload, la respuesta y cuando algo falla. No hace falta saber de APIs ni de HTTP antes. Cada página sigue el mismo orden:

**El problema → La idea → Un ejemplo → Parte por parte → Cómo se conecta → Dónde lo usas.**

En los ejemplos, los números ① ② ③ señalan cada parte; al pasar el cursor por una explicación, se marca su parte en el ejemplo. Los JSON que ves son los que produce el simulador de verdad. Cuando una comprobación falla, la terminal y la página te dicen qué idea repasar.

### Cada microdesafío

1. La página dice qué archivo y qué función abrir, y muestra tu código actual con la región que te toca resaltada.
2. Elige cómo resolverlo:
   - **Con huecos**: una plantilla con espacios `___` para completar.
   - **Desde cero**: solo los requisitos.

   La página sugiere una ruta; puedes cambiar cuando quieras. Las dos se comprueban con las mismas pruebas.
3. Escribe en tu editor, **dentro** de los marcadores:

   ```python
   # >>> TODO W01: instrucción de lo que falta
   raise NotImplementedError("TODO W01: completa la parte marcada en construir_payload")
   # <<< TODO W01
   ```

   Sustituye la línea `raise NotImplementedError(...)` por tu código.
4. Compruébalo:

   ```bash
   python comprobar.py 1.1
   ```

   La terminal y la página dicen qué se esperaba, qué ocurrió, dónde mirar, qué probar y qué idea repasar. También muestran lo que ya funciona. Si cambias el archivo después de comprobar, la página te avisa que falta volver a ejecutar el comando.

### Ayuda

- **Pista 1** dice dónde mirar. **Pista 2** muestra la forma de la solución.
- **La solución de la región** se habilita después de tu primer intento.
- **Un intento** cuenta solo si cambiaste el código de la región desde la última comprobación. Agregar un comentario no cuenta.
- Si vas **Desde cero** y fallas dos veces seguidas, la página te sugiere pasar a **Con huecos**.
- No hay puntaje ni ranking. Pedir ayuda no queda registrado como nada malo.

### Observa al agente

```bash
python comprobar.py ver 1
```

El agente se detiene de verdad antes de enviar la petición al modelo, y la página muestra esa pausa («En vivo · en pausa»). Pulsa **Enter** en la terminal para seguir; **Ctrl+C** cancela. Al terminar, la página pasa a **«Repaso · ejecución terminada»**: recorres con ◀ ▶ (o las flechas ← →) eventos que ya ocurrieron. Los controles no mueven al agente.

Elige un evento para ver qué componente actuó, qué función de tu código lo produjo, qué pasa y por qué, y los datos reales: el payload que salió, el JSON que trajo tu `enviar()` junto a lo que sacó tu `extraer()`, los tokens y el tiempo. Si un dato no vino en el evento, la página dice «No disponible» en vez de inventarlo.

- `python comprobar.py ver 1 --continuo` hace la misma corrida sin pausas.
- **Provoca un fallo por capa:** `python comprobar.py ver 1 --escenario timeout` (también `error_401`, `json_invalido`, `incompleta`, `error_en_200` y `truncada`). Antes de ejecutar, la página te pide predecir en qué capa falla; después, analizar la corrida en el diagrama.
- `python agent.py --step 1 --mock` sigue funcionando, pero solo en la terminal: **la página dibuja únicamente lo que corre con `comprobar.py ver`**.

### Comandos

| Comando | Qué hace |
|---|---|
| `python comprobar.py entorno` | Comprueba Python, el catálogo y las fixtures |
| `python comprobar.py 1.1` (`1.2`, `1.3`) | Comprueba un microdesafío con tu código |
| `python comprobar.py 1` | Los tres microdesafíos de W01, en orden |
| `python comprobar.py ver 1` | Ejecuta al agente de W01 en modo simulado; Enter libera cada pausa |
| `python comprobar.py extra 1` | Ejercicio opcional del Cierre: `normalizar()` en `otro_proveedor.py`. No cuenta para tu progreso |
| `python comprobar.py estado` | Tu progreso, en la terminal |
| `python comprobar.py recuperar 1` | Reemplaza tu código con la solución de W01 (checkpoint), con respaldo |
| `python comprobar.py reiniciar` | Empiezas W01 de nuevo: regiones pendientes y progreso borrado, con respaldo |

Para detener el servidor, **Ctrl+C** en su terminal. Al iniciarlo otra vez, la página se reconecta sola: el código de conexión se conserva en `.origami/servidor.json` y tu progreso vive en `.origami/resultados.json`. Si borras `.origami/`, el código cambia y tienes que volver a abrir el enlace.

**Tu progreso tiene dos partes.** Lo que aprobaste lo decide la terminal y queda en `.origami/` de tu repositorio. La página solo recuerda en este navegador por dónde ibas, la ruta que elegiste y las pistas que abriste. «Reiniciar recorrido» (barra lateral) borra solo eso; `python comprobar.py reiniciar` borra los resultados de la terminal. Una ventana privada empieza un recorrido aparte.

Todo es modo simulado: sin clave, sin red y sin costo. `comprobar.py` quita `API_KEY` del entorno antes de ejecutar tu código.

## 4. W02 a W06 en esta versión

Sus lecciones todavía no están en la página. Se trabajan en la terminal:

```bash
python agent.py --step 2 --mock
python -m unittest discover -s tests -p "test_w02*.py" -v
```

Cambia el número según la etapa. Si una parte que te toca escribir todavía no está, la terminal muestra, por ejemplo, `Falta completar: TODO W02 en agent.py · agregar_turno` y termina con `Estado: todo_pendiente`. No es un fallo del entorno: es lo siguiente que te toca. W06 no tiene partes por escribir: ejecutas el verificador y lees su veredicto.

Experimentos (desde W04):

| Comando | Qué deberías ver |
|---|---|
| `python agent.py --step 6 --mock --presupuesto 500` | T01, 360 MXN; el verificador dice COINCIDE |
| `python agent.py --step 6 --mock --presupuesto 300` | Ningún taller cumple; no se inventa una alternativa |
| `python agent.py --step 6 --mock --personas 7` | Ningún taller tiene cupo |
| `python agent.py --step 4 --mock --escenario herramienta_desconocida` | Python rechaza `reservar_taller` sin ejecutar nada |
| `python agent.py --step 4 --mock --escenario argumentos_invalidos` | Error estructurado que explica qué argumento falló |
| `python agent.py --step 5 --mock --escenario llamadas_infinitas` | El ciclo se detiene al llegar a 4 peticiones: no es un éxito |
| `python agent.py --step 6 --mock --escenario respuesta_falsa` | El ciclo termina normalmente y aun así el verificador dice CONTRADICE |

Los escenarios solo existen en el modo simulado y siempre están rotulados como provocados a propósito.

## 5. Si te atoras

Es normal no resolverlo a la primera, y no hace falta ir al ritmo de nadie.

1. Lee el mensaje: dice qué condición no se cumplió, no solo que algo falló.
2. Pide la Pista 1, después la Pista 2 y, tras un intento, mira la solución de la región.
3. Recupera el checkpoint de la etapa y sigue desde ahí:

   ```bash
   python comprobar.py recuperar 1
   ```

   Pide confirmación y antes guarda tus archivos en `.respaldos/AAAAMMDD-HHMMSS/`: nada se pierde. Funciona con cualquier etapa, del 1 al 6.
4. Pregunta cuando quieras: no se califica nada.

## 6. Modo real (opcional)

El modo real usa OpenRouter y puede tener costo. Solo se ejecuta desde tu terminal (`python agent.py --step N --live`), con la clave en tu archivo `.env`, que no se sube a Git. La página nunca lo inicia ni lee tu clave. Instrucciones en [MODOS.md](MODOS.md). Nunca compartas tu clave ni la pegues en la página.
