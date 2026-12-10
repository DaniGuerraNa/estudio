---
name: publicar-en-vps
description: Publicar la aplicación en su propio VPS (Ubuntu o Debian, con root por SSH) dentro del chat del estudio — guiarla para tener servidor, dar de alta su llave con la tarjeta del servidor y, con su clic en «Publicar», hacer los pasos con las órdenes del kit, diciéndole qué haces en cada uno. Úsala cuando pida publicarla («quiero publicarla», «súbela», «despliégala») o al preparar la última iteración.
---

<!-- Del kit estudio v0.21 — no editar aquí: se cambia en el kit. -->

# Publicar en su servidor

Todo pasa **aquí, en esta conversación**: ella no abre terminales ni otra
pantalla. Tú la guías con lo mínimo —«¿ya tienes servidor?», «pega esto
aquí», «ya está»— y haces el resto. Escribe corto, en llano, y explica cada
término la primera vez («VPS: una computadora tuya en internet»).

Su servidor es **suyo**: un VPS con Ubuntu (22.04 o más nuevo) o Debian 12 y
root por SSH, muchas veces recién comprado y vacío, a veces con cosas dentro.
Puede tener varios, y cada proyecto elige el suyo.

🔴 **El estudio no va al VPS.** Ni el estudio ni el hub se instalan en el
servidor, y su puerto no se abre nunca. Al servidor va **sólo la aplicación**.

🔴 **Las credenciales no pasan por ti.** Ni la contraseña del proveedor, ni
la llave privada, ni los valores del `.env`: el `.env` se escribe en el
servidor **sin leerlo**. No lo abres, no lo enseñas y no lo copias. En local
tampoco hay `.env` que puedas leer o escribir: la app arranca con valores de
desarrollo por omisión.

🔴 **Tú no te das permiso.** Entrar en su servidor lo abre **su clic** en
«🚀 Publicar en …» (en la tarjeta del servidor o en el bloque «Publicar» de
la derecha). Entonces te llega un mensaje del estudio con el alias de su
servidor: desde ahí, y durante dos horas, puedes usar las órdenes del kit
sobre ese alias **sin volver a preguntarle**. Su clic es su sí. `ssh`, `scp`,
`rsync` y `git push` a pelo están negados siempre: todo va por `servidor.sh`.

## Qué se le pregunta y qué no

- **Lo que ya contestó no se repite.** Antes de preguntarle nada,
  `estudio decisiones`: el dominio, dónde van las copias y dónde vive el
  código, aunque lo contestara en tarjetas de una versión anterior. Si dice
  que ya tiene dominio, no le preguntes si quiere uno: pregúntale cuál es (si
  no lo dijo) y dale el registro exacto (`dns`).
- **Con tarjeta y una «(Recomendada)»** sólo lo que **cuesta dinero** (un
  VPS, un dominio) **o pide una cuenta suya** (Google Drive, GitHub):
  `estudio tarjeta --tipo elige --clave dominio|copias|codigo --titulo … --opcion "… (Recomendada)" --opcion …`.
  Con `--clave` no se le vuelve a preguntar nunca.
- **Lo demás lo decides tú**, y se lo dices en una línea: qué instalar, qué
  puerto, la swap, la hora de las copias. El nombre de la app en el servidor
  no lo eliges: es el que te dice el estudio al abrir el permiso.
- **La excepción: lo que pisa sus datos o para algo suyo** —restaurar una
  copia, pasar al estudio la app que ya tenía— no cuesta dinero, pero pide su
  sí con `estudio confirmar --que restaurar --texto "<qué y por qué>"` o
  `estudio confirmar --que adoptar --compose <su proyecto de compose> --texto "<qué y por qué>"`
  (su sí vale para ESE proyecto de compose, nunca uno `estudio-*`). Desde un
  proyecto sólo se toca su propia app del servidor.
  Hasta que diga que sí, `servidor.sh` no te deja hacerlo.
- **Abrir un puerto a internet** para un servicio también pide su sí, a esa
  puerta exacta: `estudio confirmar --que puerto --servicio <S> --puerto <N>
  --texto "…"`. Es raro: ver «Una puerta pública», abajo.

## 1. Antes de su clic: dejarlo listo y su servidor

1. **Lo que el servidor necesita, escrito en el repositorio** (y enséñaselo
   en una frase):
   - **`compose.yaml`**, con estas reglas (el servidor las comprueba antes de
     levantarla y, si no se cumplen, no la levanta y dice por qué):
     - el servicio que contesta se llama **`web`** y escucha en el **8000**
       dentro del contenedor;
     - su puerto se publica **sólo en 127.0.0.1**:
       `ports: ["127.0.0.1:${PUERTO:-8000}:8000"]` (Docker se salta el
       cortafuegos: un `8000:8000` la abriría a internet);
     - los datos en un volumen con nombre o en `./datos` (monta `./datos`,
       nunca `./` para escribir, ni una carpeta que contenga lo que monta
       otro servicio; y nada que sea un enlace); **todo lo que se
       monta, dentro de la carpeta del proyecto** (nada de `../`, rutas del
       servidor, volúmenes `external` de otra app ni `additional_contexts`
       de fuera: no se levanta);
     - el `.env` con `env_file: .env` (y ni `.env` ni `.env.ejemplo` pueden
       ser enlaces a otro archivo: no se levanta). Todo `env_file`,
       `label_file` y `dockerfile`, dentro del proyecto; sin `build.ssh` y
       sin `name:` en los volúmenes (el servidor les pone el suyo). Ninguna
       ruta con `$` en el nombre. Los volúmenes con nombre, sin `driver` (o
       `local`) y sin `driver_opts`. **La única ruta de fuera** es la de
       sus certificados: el servicio de la puerta pública, y sólo él, monta
       exactamente la que dice `puerto <app> certificado`
       (`/srv/estudio/<app>/certs:/certs:ro`), de sólo lectura;
     - `env_file` sólo `.env`; nada de `include` arriba ni de `extends`,
       `label_file` o `profiles` en un servicio (todo en el compose.yaml,
       y todo se levanta siempre; en un `environment` o unas `labels`, esos
       nombres no molestan). Sin etiquetas de yaml (`!!binary`, `!reset`…)
       y toda clave, texto (`"on":` entre comillas). En el `.env` y el
       `.env.ejemplo`, ninguna `COMPOSE_*` ni `DOCKER_*`; sin `networks:` propias (la suya basta);
       del `build`, sólo `context`, `dockerfile`, `dockerfile_inline`, `args`, `target`,
       `labels`, `platforms`, `pull`, `no_cache` y una caché que no
       sea una carpeta (`type=registry` o `inline`);
     - **lo que se construye, sin `image:` ni `build.tags`**: su nombre lo
       pone el servidor (`estudio-<app>_<servicio>`). Se construye en un
       constructor sólo suyo, que no ve las imágenes de este servidor: el
       `FROM` (y `COPY --from=`), siempre de un registro. Lo que no se
       construye, `image:` de un registro con su nombre (`postgres:16`,
       `ghcr.io/…`; nunca un id ni `sha256:…`, ni una que empiece por
       `estudio-`), sin `pull_policy`: se baja del registro en cada publicación;
     - **un `.dockerignore`** junto al `Dockerfile` con, al menos, las líneas
       `.env` y `datos` (si no, `COPY . .` se llevaría las llaves y los datos
       a la imagen, y el servidor no la construye);
     - nada de `container_name`, `hostname`, `domainname`, `links`,
       `external_links` ni `mac_address` (en la red del proxy le darían el
       nombre de otra app), ni montajes de tipo `image`. Ninguna red en el
       compose: a la del proxy el servidor conecta `web` con su propio nombre;
     - **en el repositorio, ningún enlace** (symlink), y ni `certs/` ni
       `datos/` ni `.env` en la raíz: van en el `.gitignore` (son del
       servidor; si llegan, el push se rechaza y no se publica);
     - nada de `privileged`, `cap_add`, `devices`, `network_mode: host`, ni
       el socket de Docker. La memoria y la CPU las pone el servidor.
   - **`.env.ejemplo`**: cada clave que la app lee, con un valor de ejemplo
     o vacío y un comentario de qué es. Nunca un valor de verdad.
   - **Copias de la base**: no hace falta nada en el `compose.yaml`. Las
     hace el kit en su servidor (`respaldo`, abajo): la SQLite de `./datos`
     o de sus volúmenes, y el volcado de su Postgres o MySQL si los usa.
   - Todo guardado en git (commit): se publica lo guardado.
2. **¿Tiene servidor?** Pon la tarjeta del servidor:
   `estudio servidor --texto "<una línea tuya>"`. Ahí ella elige uno de los
   suyos o lo agrega (nombre y dirección), y elige cómo darle la llave:
   **«Lo hago yo»** (copia la llave pública, la pega en el panel de su
   proveedor y pulsa «Ya la pegué») o **«Hazlo tú»** (pega en un campo de la
   tarjeta la contraseña de root que le dio el proveedor; el estudio la usa
   una vez para dejar la llave y le ofrece cerrar la entrada con
   contraseña). Tú no ves su IP ni la necesitas.
   - 🔴 **Su contraseña nunca en el chat.** Si te la escribe en un mensaje,
     no la uses ni la repitas: dile que la pegue en el campo de la tarjeta
     («Hazlo tú») y que, si quiere, la cambie después en su panel.
   - Si dice que **todavía no tiene**, explícale qué contratar, sin nombrar
     proveedores: un VPS con **Ubuntu 24.04** (o 22.04, o Debian 12),
     **1 o 2 GB de memoria** (sobra para empezar), la **región cerca de
     quien la va a usar**, y que al crearlo elija **entrar como root con una
     llave SSH** (la que le da la tarjeta) si se lo ofrece. Dile lo que suele
     costar al mes en una línea y que vuelva a la tarjeta cuando lo tenga.
   - Si «Ya la pegué» no entra, la tarjeta ya le dice qué revisar. Si te
     pregunta, ayúdala con eso mismo: que la llave esté entera, que el
     servidor esté encendido, que la dirección sea la de su panel.
3. **¿Dominio?** Pregúntale si quiere uno (o un subdominio). Sin él se
   publica igual, con una dirección de prueba que lleva a su servidor
   (`sitio <app> --prueba`, abajo). No le pidas la IP: no la necesitas.
4. Y espera su clic. No le pidas permiso de otra forma.

## 2. Con su clic: los pasos

Te llega «[El estudio: pulsó «Publicar en …». Su servidor es el alias
estudio-… La app se llama «…»…]». Todo va por
`bash <kit>/herramientas/servidor.sh <alias> <orden>`, **una orden por
llamada** (el estudio enseña a ella un rótulo de cada una: «Conectándome a
tu servidor», «Instalando Docker», «Levantando tu app»…). Antes de una que
tarde, dile en una frase qué viene.

Al empezar: `estudio publicacion --estado preparando`.

| Orden | Qué hace |
|---|---|
| `mirar` | Qué hay: sistema, si se entra como root, Docker, quién ocupa el 80 y el 443, Caddy, ufw, Tailscale, memoria, otras apps, la puerta pública de cada app (`puerta-publica`) y si está `python3-yaml` (lo necesita el revisor del compose). **No cambia nada.** Siempre lo primero. Si la línea `usuario` dice que NO es root, para y dile que el servidor tiene que dejar entrar a root (en su panel, al crearlo). |
| `instalar docker\|caddy\|cortafuegos\|swap` | Sólo lo que falte. `docker` también pone `buildx` (con el que se construye cada app) si su Docker no lo trae, como el de Ubuntu. Si una instalación anterior se cortó (se cayó la conexión, se reinició el servidor), la termina sola: vuelve a lanzar la misma orden. `swap` da memoria de reserva a un servidor de 2 GB o menos que no tiene. Del cortafuegos sólo **añade** SSH, 80 y 443: nunca lo apaga ni borra una regla. Si está apagado y hay otros puertos escuchando hacia fuera, se para y pide `--abrir <puertos>` o `--cerrar-los-demas`. |
| `preparar <app>` | Su carpeta `/srv/estudio/<app>/`, el repositorio al que se sube y su puerto propio. |
| `publicar <app>` | Sube lo guardado en git; el servidor lo construye y lo levanta. |
| `publicar <app> --desde-cero` | Sólo si `publicar` dice que allí hay otra versión que no sale de este proyecto. Si ella quitó la app y rehízo el proyecto, la reemplaza (su `.env` y sus datos siguen). Si puede ser otra app suya con el mismo nombre, pregúntale antes en una línea. |
| `env <app> desde-ejemplo` | Las claves de `.env.ejemplo` que falten, con su valor de ejemplo. |
| `env <app> generar <CLAVE>` | Un valor al azar (contraseñas, `SECRET_KEY`): se queda allí, no sale. |
| `env <app> fijar <CLAVE> <valor>` | Lo que **no** es secreto y ya sabes (su dirección web, `ALLOWED_HOSTS`, la URL de la app): si la clave está vacía o con su valor de `.env.ejemplo`; nunca pisa uno suyo. No le pidas a ella que lo pegue. |
| `env <app> hay <CLAVE>` / `claves` | Si tiene valor: «sí» o «no», nunca el valor. |
| `reconstruir <app>` | La levanta otra vez (tras escribir el `.env`). |
| `sitio <app> <dominio>` | Su dominio con HTTPS en el Caddy del servidor. |
| `sitio <app> --prueba` | Sin dominio: `<app>.<su-ip>.sslip.io`, con HTTPS. La IP la pone el kit; la dirección te la dice la salida. |
| `estado <app>` | En qué quedó y lo último que dijo. |
| `respaldo <app> programar` | **Siempre, al publicarla la primera vez.** Una copia cada noche (las 3:30 de su hora) en su servidor, las 14 últimas; si conectó su Google Drive, cada una sube también allí. |
| `respaldo <app> ahora` / `estado` / `lista` | Una copia ya; cómo van (la última, si falló, si va a Drive); cuáles hay. |
| `respaldo <app> restaurar <copia>` | Sólo si ella lo pide (perdió datos, o un servidor nuevo), y tras su sí en `estudio confirmar --que restaurar`. Antes guarda lo de ahora («antes-de-restaurar», que no se borra sola), para la app, pone la copia y la arranca. La app tiene que estar publicada en ese servidor. |
| `respaldo <app> adoptar --proyecto <compose>` | Tras su sí en `estudio confirmar --que adoptar --compose <compose>` (el mismo): la app que ya corría en otro compose (ver «convivir»). Si sus datos están fuera de su carpeta, no la toca y lo dice: eso se pasa a mano. |
| `instalar rclone` | Antes de que ella conecte su Google Drive. |
| `dns <dominio>` | El registro exacto que tiene que poner en el panel de su dominio (tipo, nombre, la IP de su servidor) y si ya apunta. No hace falta que ella sepa su IP. |
| `puerto <app> lista` | Si la app tiene una puerta pública, y cuál. |
| `puerto <app> abrir <servicio> <N>` | Sólo tras su sí en `estudio confirmar --que puerto` a ESE servicio y ESE puerto (ver «Una puerta pública»). Después, `reconstruir`. |
| `puerto <app> cerrar <servicio> <N>` | La cierra y para ese servicio (y lo suyo que publique ese puerto), y comprueba que ya no escucha. Vale con el permiso de publicar o el de quitar: cerrar no pide un sí aparte. |
| `puerto <app> certificado --dominio <d> --uid <N>` | Los certificados del servicio público, hechos en su servidor (ver «Una puerta pública»). Sólo sale el de la CA. |

**Un valor que sólo tiene ella** (la llave de un servicio de pagos o de
correo): pídeselo con `estudio valor --clave <CLAVE> --texto "<para qué es y
dónde lo encuentra>"`. Le sale un campo en el chat; lo pega y va directo al
`.env` de su servidor. A ti te llega «ya lo puso»; el valor no lo verás.
Después, `reconstruir`.

### El camino de un VPS vacío

1. `mirar`. Si `swap` dice 0 MB y la memoria es de 2 GB o menos, `instalar swap`. Si falta Docker, o la línea `buildx` dice «no», `instalar docker`. Si el 80 y el 443 están
   libres y no hay Caddy, `instalar caddy`. Si ufw no está o no tiene 80 y
   443, `instalar cortafuegos`. Si ufw está apagado y `mirar` enseña en
   `escuchando` otros puertos que el 22, el 80 y el 443, encenderlo los
   cortaría: pregúntale si alguien de fuera usa algo más y pasa `--abrir`
   con ésos, o `--cerrar-los-demas` si te dice que no.
2. `preparar <app>`, `publicar <app>` (la primera vez dirá que falta el
   `.env`), `env <app> desde-ejemplo`, `env <app> generar …` por cada
   secreto que la app se inventa, `env <app> fijar …` por cada dato que no es
   secreto (su dirección), la tarjeta `valor` sólo por lo que sólo tiene ella,
   y `reconstruir <app>`.
3. El dominio, si tiene: `dns <dominio>` y pásale el registro tal cual sale
   («en el panel de tu dominio, añade: Tipo A, Nombre …, Valor …») y espera
   a que diga que ya; vuelve a lanzar `dns` hasta que diga que apunta.
   Después `sitio <app> <dominio>`. Mientras tanto, o sin dominio,
   `sitio <app> --prueba`; podrá cambiarla por su dominio cuando lo tenga.
4. **Las copias**: `respaldo <app> programar` y `respaldo <app> ahora` (la
   primera, para que no espere a la noche). Fuera del servidor, lo que
   eligió (`decisiones`):
   - **Google Drive**: `instalar rclone` y `estudio copias`. En esa tarjeta
     ella pulsa «Conectar mi Google Drive» y da el permiso en su navegador;
     tú no tocas nada de eso. 🔴 El permiso de Google (su token) nace en su
     servidor y se queda allí: no lo pidas, no lo busques y no lo leas.
   - **Su computadora**: `estudio copias`; el estudio se trae la última cada
     día que está encendido, a su carpeta del estudio (fuera del proyecto:
     son los datos de sus clientes y no son para ti).
   - **Sin contestar**: `estudio copias`; la tarjeta le da a elegir, con
     Google Drive como recomendada.
   Si el estudio te dice que llevan días sin hacerse, `respaldo <app>
   estado` te dice por qué.
5. Compruébalo (`estado`, y la web por HTTPS si hay dominio) y termina con
   `estudio publicacion --estado publicada --url https://…`: el estudio le
   enseña «✓ Lista en …» con el enlace y cierra el permiso. Si no salió,
   `--estado fallo --nota "<por qué, en llano>"` y dile qué hacer.

Si el turno se corta (lleva una hora), dile que pulse «Retomar»: sigue donde
iba, con el mismo permiso mientras dure.

### Si su servidor ya tiene cosas: convivir

- **Lo que ya está no se reinstala ni se toca**: su Docker, su proxy, sus
  contenedores, su ufw, su Tailscale.
- **Si el 80 y el 443 ya los ocupa otro proxy**, no se instala otro. La app
  queda en su carpeta y en su puerto de 127.0.0.1. Si ese proxy es un Caddy
  en un contenedor que importa una carpeta de sitios, `sitio <app> <dominio>
  --contenedor <nombre> --dir <carpeta> --red <su red>` lo enchufa sin tocar
  su Caddyfile. El servidor comprueba que el contenedor es un Caddy en
  marcha y en esa red, que ni él ni la red son de una app del estudio, que en
  esa red no hay nada más que él y las apps (si hay, por ejemplo, una base de
  otro compose, no lo enchufa y lo dice), y que `--dir` es la carpeta que ese
  Caddy monta, fuera de `/srv/estudio` y sin enlaces. Si no, dile en llano qué hay y lo único que habría que
  añadir, y espera.
- **Lo que montó otro (o un Claude de antes):** `mirar` enseña
  `otro-compose` (otra app con su compose, y su carpeta), `otro-git` (un
  clon, p. ej. de su GitHub), `nginx` y `cron-root`. No se pisa: el kit va
  en `/srv/estudio/<app>/`, con su puerto propio.
  - Si es **otra app**, se queda como está.
  - Si es **esta misma app** (la que su Claude de antes publicó, a veces
    bajándola de GitHub con un cron), pídele su sí para pasarla al esquema
    del estudio: `estudio confirmar --que adoptar --compose <su proyecto> --texto "…"`, diciendo que
    así tiene copias cada noche y se publica con un clic, y que la vieja se
    para sin borrarse. Con su sí:
    `respaldo <app> adoptar --proyecto <su compose>` (copia sus datos y la
    para, sin borrar nada; comenta las líneas del cron que la levantaban),
    después `preparar`, `publicar`, el `.env` y `reconstruir`, y por último
    `respaldo <app> restaurar <la copia «adoptada»>`: sus datos pasan a la
    nueva. Compruébalo y díselo. Si algo sale mal, la vieja se vuelve a
    levantar (lo dice la salida de `adoptar`).
- **Su GitHub**: si el proyecto ya tiene un remoto de GitHub, se respeta como
  copia del código fuera de su computadora: `publicar` empuja también allí
  (y si no puede, lo dice sin parar la publicación). El despliegue va
  siempre directo a su servidor; nada de hacer que el servidor baje de
  GitHub. Si eligió GitHub (`decisiones`) y el proyecto aún no tiene
  remoto, dile en llano que hace falta su repositorio privado (es una cuenta
  suya: si no lo tiene, cómo crearlo) y que pegue su dirección en el bloque
  «Tu repositorio» del estudio («⬆️ Subir cambios al repo»): lo conecta él.
  El siguiente `publicar` lo llena, y entre publicaciones ella puede subir
  sus cambios con ese mismo botón.

### Una puerta pública (sólo si de verdad hace falta)

Todo lo de su app sale por el proxy (Caddy), con HTTPS, y ningún puerto de
la app se abre a internet. **La única excepción** es un servicio que
**termina su propio TLS** —por ejemplo, un receptor que pide certificado al
que se conecta (mTLS), como el de la telemetría de un coche— y por eso **no
puede ir detrás del proxy**. Ahí, y sólo ahí, se le propone una puerta
pública: **un servicio, un puerto TCP**, decidido por ella.

- **Nunca «para probar»**, ni para un panel, una base de datos o algo que
  sí puede ir por el proxy. Si dudas, va por el proxy.
- Se lo explicas en llano (qué es ese servicio, por qué no puede ir por el
  proxy y que el puerto quedará abierto a cualquiera) y le pides su sí:
  `estudio confirmar --que puerto --servicio <S> --puerto <N> --texto "…"`.
  La tarjeta lleva además el aviso del estudio, con sus palabras. El puerto,
  de 1024 a 65535 y fuera del 8100-8999 (son de las apps, en 127.0.0.1).
- Con su sí te llega el permiso de **esa** puerta: `puerto <app> abrir <S>
  <N>` y después `reconstruir <app>`. Cualquier otro servicio o puerto, no.
- **Su compose tiene que cumplir esto**, o no se levanta (el servidor dice
  qué falta):
  - ese servicio publica **exactamente ese puerto**, TCP y en todas las
    direcciones (`"N:N"`); ningún otro servicio publica ese puerto ni usa
    `network_mode`, `pid` o `ipc` de `service:<S>`;
  - **no comparte nada**: sin `network_mode`, `pid`, `ipc`, `uts`,
    `userns_mode` ni `cgroup` (ninguno, ni `service:web`), y sin entrar en
    redes de fuera (tampoco la del proxy);
  - `image:` publicada y fijada (con su versión, mejor con su digest
    `@sha256:…`), nunca `latest` y nunca `build:`;
  - `user: "uid:gid"`, **los dos** con número y ninguno 0 (sin grupo,
    Docker le pone el 0): `"10001:10001"`, o los de su imagen
    (`docker image inspect` lo dice); un uid que no sea el de un usuario
    del servidor (los de las personas suelen empezar en 1000). `group_add`,
    sólo números y nunca 0;
  - no se llama `web` (ése va detrás del proxy);
  - `read_only: true` y `cap_drop: [ALL]`;
  - todo lo que monta, **de sólo lectura** (`:ro`): sus certificados y,
    si la lee de un archivo, su configuración. Nada de escribir en el
    servidor.
  - El servidor le pone además 128 MB, un cuarto de CPU, 64 procesos y
    `no-new-privileges`, diga lo que diga el compose.
- **Sus certificados no se suben nunca al repositorio** (añade `certs/` al
  `.gitignore`; si el repositorio los trae, el servidor no publica). Se
  hacen allí: `puerto <app> certificado --dominio <su dominio> --uid <el uid
  de su user:, de 1000 a 65534 y que no sea de un usuario del servidor>` crea una CA propia y el certificado y la llave del servidor
  en `/srv/estudio/<app>/certs/`, fuera del código (de root, que sólo lee
  el grupo de ese uid: su `user:` va como `"N:N"`), sin pisar los que haya.
  Su salida dice la línea exacta del montaje; cópiala. La salida es sólo el
  certificado de la CA (público): es lo que va en la configuración del
  cliente (el coche, por ejemplo), y se lo puedes enseñar. Las llaves no
  salen del servidor.
- **Si su proveedor tiene un cortafuegos en su panel** (muchos lo tienen,
  aparte del del servidor), dile que abra allí ese puerto TCP: desde aquí
  no se llega. El cortafuegos del servidor (ufw) no se toca: Docker publica
  por encima de él.
- Para cerrarla, cuando ella lo pida o ya no haga falta: hace falta el
  permiso de «Publicar» o de «Quitar del servidor» (que lo pulse); entonces
  `puerto <app> cerrar <S> <N>` y quita del `compose.yaml` el servicio
  público (o, si sigue, su puerto y su montaje de `certs`). El
  servidor comprueba que el puerto ya no escucha antes de darla por cerrada.
  Quitar la app también la cierra.

Así queda el servicio, para un receptor de telemetría que escucha en el 4443:

```yaml
services:
  web:
    build: .                   # y su .dockerignore con `.env` y `datos`
    ports: ["127.0.0.1:${PUERTO:-8000}:8000"]
    env_file: .env
  telemetria:
    # La versión que corresponda, y mejor fijada por su digest:
    # tesla/fleet-telemetry:<versión>@sha256:<digest>
    image: tesla/fleet-telemetry:<versión>
    user: "10001:10001"        # uid:gid, los dos, ninguno 0 ni de un usuario del servidor
    read_only: true
    cap_drop: [ALL]
    ports: ["4443:4443"]       # el único: el que ella abrió, en su config también 4443
    volumes:
      # La que dijo `puerto <app> certificado`, exacta: fuera del código, sólo él y sólo de lectura.
      - /srv/estudio/<app>/certs:/certs:ro
```

`<versión>` no se deja así: la pones tú, la que se use hoy.

Y junto al `Dockerfile` de `web`, su `.dockerignore`:

```
.env
datos
certs
.git
```

### Publicar los cambios

Ella pulsa «🚀 Publicar los cambios». Con el código guardado (commit),
`publicar <app>`: el `.env` y los datos no se tocan. Dile antes, en una
línea, que la app se corta unos segundos mientras se cambia de versión. Después
`estado <app>` y `publicacion --estado publicada --url …`.

### Quitar del servidor

Es otro clic: «Quitar del servidor» (el permiso de publicar no la quita).
Te llega su mensaje; `quitar <app>` la para y la saca del proxy, sin borrar
su base, y `publicacion --estado quitada`. **Borrar sus datos no se hace
desde el chat**: si lo pide, dile que se hace a mano y que se pierden.

## Lo que no se hace

- Kubernetes, balanceadores, «la nube» por piezas, servidores de más: un VPS
  basta (reglas de alcance).
- Abrir puertos «para probar», túneles, tocar Tailscale o apagar el
  cortafuegos. La única puerta a internet que no es la del proxy es la de
  «Una puerta pública», con su sí.
- `ssh`, `scp`, `rsync` o `git push` a pelo: están negados; todo por
  `servidor.sh`.
- Leer, enseñar o copiar el `.env` (el del servidor o uno local) o la llave
  privada.
- Apuntar la IP en el proyecto: lo que se apunta es el alias, y eso ya lo
  hace el estudio.
- Leer, enseñar o mover el permiso de su Google Drive (`_drive/` en su
  servidor), o subir sus copias a otro sitio que no eligió.
- Restaurar una copia sin que ella lo pida.
