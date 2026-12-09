# Estudio — construir una aplicación con Claude, en visual

Para que alguien que **no es desarrolladora** construya una aplicación con
Claude Code en iteraciones muy visuales, con reglas que mantienen el proyecto
pequeño, entendible y en un solo servidor.

## Qué aporta

Guía a Claude para construir una aplicación en visual, con la persona que la
encarga revisando y aprobando cada paso desde una web local.

Tres piezas:

- **Reglas** (`metodo/`): una aplicación, un VPS, Docker Compose, nada
  distribuido sin su sí; lenguaje llano y siempre una recomendada; y cinco
  estándares mínimos (git por iteración, pruebas, migraciones, secretos fuera,
  copia de la base).
- **Skills** (`skills/`): `estudio` (cómo hablarle por el estudio: tarjetas,
  páginas y componentes), `iterar-en-visual` (definir → maqueta clicable →
  construir con capturas a 390 y 1200 px → cierre), `elegir-tecnologia` y
  `publicar-en-vps`.
- **El estudio** (`herramientas/estudio.py`): una web en `127.0.0.1:8795`
  donde ella habla con Claude, abre las páginas que él dibuja (diagramas,
  maquetas de teléfono y computadora, decisiones con medidores) y contesta.
  Sale del prototipo aprobado; sólo usa la librería estándar de Python 3.10+.
- **Publicar en su servidor, dentro del chat** (`herramientas/servidores.py`,
  `herramientas/servidor.sh` y `servidor/`): la tarjeta del servidor (agregar
  el suyo, su llave pública con «Copiar» y «Ya la pegué» para comprobar que
  entra) y, con su clic en «Publicar», las órdenes que usa Claude en ese
  mismo chat —mirar qué hay, instalar lo que falte, preparar la carpeta y el
  puerto de la app, subirla con un gancho que la construye con límites de
  memoria y el compose revisado, el `.env` escrito sin leerlo, el sitio en
  Caddy y quitarla—. En el servidor sólo hace falta root por SSH, Ubuntu
  22.04+ o Debian 12, git y python3.
- **Una puerta pública, decidida por ella** (`servidor/puertos.sh`, 0.19):
  para un servicio que termina su propio TLS y no puede ir detrás del proxy
  (un receptor con mTLS, por ejemplo), un puerto TCP abierto a internet. No
  la da el compose ni Claude: la abre su «Sí, ábrela» en la tarjeta
  `confirmar --que puerto`, con el servicio y el puerto exactos y el aviso
  del estudio. El servidor la apunta (de root, en 600, una línea) y sólo
  levanta ese servicio si cumple condiciones duras —imagen fijada, sin
  root, `read_only`, `cap_drop: [ALL]`, montajes de sólo lectura— y con
  128 MB y un cuarto de CPU. Sin ufw: Docker publica por encima. Se cierra
  desde el chat o quitando la app. Todo lo demás, sólo en 127.0.0.1.
- **Subir los cambios a su repositorio, con su botón** (`herramientas/repo.py`,
  0.17): «⬆️ Subir cambios al repo», en el bloque «Tu repositorio». Le enseña
  qué se sube y a dónde, guarda lo que falte con un mensaje propuesto, pide
  su sí y nunca sube a la fuerza; conecta el repositorio la primera vez y,
  si tiene `gh`, entra en su GitHub con un código de un solo uso. Claude
  sigue sin poder hacer `git push`: le señala el botón. Se recorre en un
  navegador con `python tests/navegador_repo.py`.

## Cómo se usa

```bash
bash install.sh                 # servicio de usuario de systemd en el 8795
# o, sin servicio:
python3 herramientas/estudio.py servir [--puerto 8795]
```

Después, en `http://127.0.0.1:8795/`: «Proyecto nuevo» (crea la carpeta con
git, `CLAUDE.md`, permisos, `.gitignore`, las skills y `estudio/`) o «Añadir
proyecto» (una carpeta que ya existe; sólo se le añade `estudio/`). Lo mismo
por línea de órdenes:

```bash
python3 herramientas/estudio.py nuevo ~/proyectos/mi-app --nombre "Mi app"
python3 herramientas/estudio.py registrar ~/proyectos/otra [--nombre …]
python3 herramientas/estudio.py lista
```

Con el hub, el kit se aplica como cualquier otro (`aplica el kit estudio`) y
el hub enlaza el estudio como herramienta opcional: sólo le pregunta
`GET /api/salud` y `GET /api/proyectos` (sin rutas ni conversación). **El
estudio funciona sin el hub.**

Variables: `ESTUDIO_PUERTO` (8795), `ESTUDIO_HOME` (registro de proyectos,
`~/.local/share/estudio/`), `ESTUDIO_CLAUDE` (qué `claude` lanzar; si no, el
del `PATH`), `ESTUDIO_USO` (dónde leer el uso semanal; por omisión
`~/.claude/ultimo-uso.json`), `ESTUDIO_SILENCIO_MIN` (cuánto puede pasar
Claude sin dar señales antes de cortar el turno; 20), `ESTUDIO_PLAZO_MIN`
(tope absoluto de un turno; 480, es decir 8 h, y al menos 60 con el permiso
de su servidor abierto),
`ESTUDIO_SSH` (dónde están su `config` y sus llaves; por omisión `~/.ssh`:
sólo para las pruebas, porque `ssh` no lee el de `$HOME`).

🔴 **Si lo arrancas en otro puerto** (`--puerto`), el hub no lo encuentra
solo: necesita `ESTUDIO_PUERTO=<ese puerto>` en su entorno (en su servicio).

## Cómo funciona por dentro

- **Un turno = un proceso** `claude -p --output-format stream-json --verbose
  --model opus [--resume <sesión>] --permission-mode acceptEdits
  --append-system-prompt <reglas del estudio> --settings <permisos>`, con el
  mensaje por stdin y el proyecto como carpeta de trabajo. Uno a la vez por
  proyecto; lo que ella manda mientras tanto espera en la cola (en disco) y va
  junto en el turno siguiente.
- **Todo en `<proyecto>/estudio/`**: `estado.json` (escritura atómica con
  `fsync` y renombrado), `conversacion.jsonl` y `respuestas.jsonl` (sólo se
  añaden líneas, con `fsync`), `paginas/` (lo que dibuja Claude, con
  `indice.json` para el menú) y `capturas/`. Un `flock` por proyecto para que
  el servicio y la orden `tarjeta` no se pisen.
- **Si se va la luz** a mitad de turno: al volver, el estudio dice «Se
  interrumpió: la PC se apagó o el estudio se reinició», ofrece «Retomar» y
  atiende la cola. **En un apagado ordenado** (SIGTERM de systemd; el claude
  real sale con 143) no se toma nada más de la cola y el turno queda
  apuntado igual. «Retomar» manda «continúa donde te quedaste» con
  `--resume` si el turno llegó a su `init`; si no, reenvía el mensaje
  cortado.
- **«Parar»** en la cabecera del chat corta el turno. Solo, el estudio corta
  un turno cuando Claude lleva **20 min sin dar señales** (ninguna línea de
  su `stream-json`: ni texto, ni herramienta, ni resultado, ni subagente; su
  herramienta Bash corta cada orden a los 10 min, así que eso es estar
  atascado) o cuando pasa del **tope de 8 h**. Una instrucción larga que
  avanza no se corta: antes de la 0.16 había un plazo fijo de 30 min que la
  dejaba a medias. Todos lo dejan interrumpido, con su mensaje y un aviso
  que dice cuál de los cortes fue, para «Retomar». Si `claude` no arranca, el mensaje queda igual para
  «Retomar» y el aviso dice por qué. Un turno
  huérfano se reconoce por una marca en su entorno (`/proc/<pid>/environ`) y
  se para; un pid reutilizado por otro programa no se toca.
- **Las páginas** se sirven encerradas (`sandbox="allow-scripts"` sin
  `allow-same-origin`, CSP que no deja pedir nada), con `componentes.css` y
  `componentes.js` incrustados. Hablan con el estudio por `postMessage`; el
  estudio comprueba que el mensaje viene de su marco y hace el POST.
- **Seguridad**: sólo `127.0.0.1`. Todo POST comprueba `Origin` (si viene) y
  `Host`; todo GET, `Host` (contra DNS rebinding). Nada de lo que llega va a
  una shell (listas de argumentos). El id del proyecto y el nombre de cada
  página se validan con una expresión cerrada y se resuelven dentro de su
  carpeta.

## Lo medido (26-nov, Claude Code 2.1.322)

- **`--model opus`** → `init.model = claude-opus-5-5` con el `claude` de npm
  global (2.1.322). Ojo: el `/usr/bin/claude` de la misma máquina (2.1.112)
  resuelve `opus` a `claude-opus-4-7`. Por eso `install.sh` elige el `claude`
  más reciente que encuentra y lo fija en `ESTUDIO_CLAUDE`, y el estudio
  enseña el modelo que dice `init`, no el alias.
- **Una prueba real, por el estudio, con haiku** («responde sólo: listo»):
  eventos `init` → `assistant` → `rate_limit_event` → `result`; el chat quedó
  `trabajando` → «listo» → «Te toca»; `modelo_real = claude-haiku-5-5`,
  ventana de 1 000 000 tokens (de `modelUsage.contextWindow`), memoria 3 %.
- **`/compact` en modo `-p` sí compacta**: por stdin con `--resume`, emite
  `compact_boundary` con `trigger: manual`, de 27 197 a 8 242 tokens, misma
  sesión. «Compactar ahora» manda eso y marca el corte; el plan B (resumen y
  sesión nueva) está escrito detrás de `COMPACT_EN_P` por si una versión
  futura dejara de hacerlo.
- **El uso semanal sí viene en la salida** con 2.1.322:
  `rate_limit_event.rate_limit_info.unifiedWindows.seven_day.utilization`
  (0,69 = el 69 % de la barra de estado). Con 2.1.112 no venía. El estudio
  usa la medida más reciente entre ésa y `~/.claude/ultimo-uso.json`, y dice
  de cuándo es; si no hay ninguna, «No disponible en este equipo».
- **`CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`** existe en el binario de 2.1.322 (y en
  el `cli.js` de 2.1.112): «Compactar sola al 50 %» la pasa a 50.

## Pruebas

```bash
python3 -m unittest discover -s tests     # 36 pruebas, ~12 s, con un claude falso
python tests/navegador.py [carpeta]       # con Playwright: 1440, 1280 y 390 px
ESTUDIO_PY_SSH=<python con asyncssh> python3 -m unittest tests.test_servidor   # publicar, por SSH de verdad
```

`tests/test_servidor.py` prueba las órdenes de `servidor/` con un `docker`
falso, y de punta a punta contra `tests/servidor_ssh_falso.py`: un servidor
SSH real (asyncssh, sólo llave) en 127.0.0.1 que ejecuta las órdenes en una
carpeta temporal. Cubre entrar con la llave, subir el kit, `git push` con su
gancho, el `.env` escrito sin que el valor salga, `scp` y quitar. No prueba
Docker, Caddy, systemd ni ufw de verdad: eso, en un VPS de usar y tirar.

El servidor se arranca de verdad en un puerto libre, con `tests/claude_falso.py`
(emite el `stream-json` medido). Cubren: turno completo (texto, rótulo que se
actualiza sin repetirse, memoria, sesión), `--resume` en el segundo turno,
matar el servidor a mitad de turno (aviso, turno huérfano parado, cola
atendida y «Retomar»), avisos de `permission_denials` e `is_error`,
autocompactar, la sugerencia de compactar una sola vez, tarjetas con opciones
que vuelven como mensaje, alfileres que esperan, Origin/Host ajenos → 403,
páginas con `../` → 404, la orden `tarjeta` esperando al cerrojo, escritura
atómica, una línea cortada por un apagón, `nuevo` y el inicio sin modelo.

## Estado

**Sin consumidores medidos todavía.** Probado con el `claude` falso, en
navegador y con una sola llamada real (haiku). Falta lo que pide el método de
kits antes de publicar: aplicarlo a un proyecto real con la deriva vista en
verde y en rojo, la sala limpia, y `publicacion.revisar` sobre el kit.

## Decisiones tomadas al construirlo (sin poder preguntar)

Dentro del diseño aprobado; cada una se puede deshacer.

1. **La orden del estudio va con su ruta absoluta** en las instrucciones de
   Claude, y los permisos van también en cada turno con `--settings`, iguales
   a los del `settings.json` del proyecto: un proyecto añadido (no creado por
   el estudio) no lo tiene, y el permiso se concede por el texto literal de la
   orden. **Permisos estrechos** (decisión de la revisión): nada que ejecute
   lo que le den (`python3`, `uv run`, `docker compose run`), sólo órdenes
   concretas, más `npx playwright screenshot` para las capturas; `deny` de
   editar `.claude/` y `.git/`. No se ha medido con el `claude` de verdad que
   `Edit(./.claude/**)` frene una edición: el uso semanal no daba para un
   encargo con herramientas.
2. **La orden encuentra su proyecto sola** (`--proyecto`, o
   `$ESTUDIO_PROYECTO`, o subiendo desde la carpeta actual hasta
   `estudio/estado.json`).
3. **Lo que ella manda mientras Claude trabaja va junto** en el turno
   siguiente: un turno, no tres.
4. **Las notas de alfiler no despiertan a Claude**: se guardan y viajan con lo
   siguiente que mande, para no gastar un turno por nota. El estudio lo dice
   («Nota apuntada: va con lo próximo que mandes»).
5. **Las respuestas rápidas del inicio** («No sé cuál elegir», «¿Qué pasa
   después?», «Explícamelo más simple») las contesta el estudio sin modelo,
   como las dos preguntas del inicio.
6. **«Retomar» se ofrece hasta que ella hace algo**: pulsarlo o mandar un
   mensaje nuevo. La cola que quedó de antes del corte se atiende igual al
   arrancar, pero no lo quita. Tras «Parar» o un corte, la cola **no** se
   atiende sola: espera a lo próximo que mande.
7. **Una tarjeta se da por contestada** si ella contesta en el chat o, si
   llevaba a una página, si después aprueba, elige o escribe en el «¿Así es?»
   de esa página.
8. **Orden `iteracion`** (no estaba en el diseño): Claude dice en qué etapa va
   la iteración y, si quiere, la dirección de la app de prueba. Así «Iteración
   en curso» y «A mano» salen de un dato y no de un número inventado; el
   anillo dice «2/4» (etapa de cuatro), no un porcentaje.
9. **Capturas servidas por el estudio** (`estudio/capturas/`, citadas como
   `../capturas/x.png`) además de `data:`: meter capturas de 1200 px en base64
   dentro del HTML sería pesado.
10. **Se versionan las páginas y las respuestas**, no la conversación ni el
    estado: `nuevo` deja `estudio/conversacion.jsonl` y `estado.json` en
    `.gitignore`, para que un `git push` futuro no publique el chat.
11. **`nuevo` copia las skills al proyecto** (como haría el hub al aplicar el
    kit), para que funcione sin el hub, y hace un primer commit si git tiene
    usuario configurado.
12. **Textos neutros**: la bienvenida del prototipo decía «juntas»; el kit no
    sabe quién lo usará, así que dice «paso a paso».
13. **`momento` en `/api/proyectos` es un rótulo** para personas («Al
    empezar», «Definiendo la idea», «Iteración 2 · …»): el hub lo pinta tal
    cual.
14. **`--enlace` sólo admite** `http(s)://127.0.0.1` o `localhost`.

## Versiones

`major.minor`. **Un tag publicado no se mueve**: si hay que corregir algo, se
publica la siguiente.

- `major` — rompe: quien lo use tiene que migrar. Dilo en el `CHANGELOG`.
- `minor` — añade o corrige sin romper.
