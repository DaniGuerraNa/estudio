---
name: publicar-en-vps
description: Publicar la aplicación en su propio VPS (Ubuntu o Debian, con root por SSH) dentro del chat del estudio — guiarla para tener servidor, dar de alta su llave con la tarjeta del servidor y, con su clic en «Publicar», hacer los pasos con las órdenes del kit, diciéndole qué haces en cada uno. Úsala cuando pida publicarla («quiero publicarla», «súbela», «despliégala») o al preparar la última iteración.
---

<!-- Del kit estudio v0.10 — no editar aquí: se cambia en el kit. -->

# Publicar en su servidor

Todo pasa **aquí, en esta conversación**: ella no abre terminales ni otra
pantalla. Tú la guías con lo mínimo —«¿ya tienes servidor?», «pega esto
aquí», «ya está»— y haces el resto. Escribe corto, en llano, y explica cada
término la primera vez («VPS: una computadora tuya en internet»).

Su servidor es **suyo**: un VPS con Ubuntu (24.04 o más nuevo) o Debian 12 y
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
     - los datos en un volumen con nombre o en `./datos`;
     - el `.env` con `env_file: .env`;
     - nada de `privileged`, `cap_add`, `devices`, `network_mode: host`, ni
       el socket de Docker. La memoria y la CPU las pone el servidor.
   - **`.env.ejemplo`**: cada clave que la app lee, con un valor de ejemplo
     o vacío y un comentario de qué es. Nunca un valor de verdad.
   - **Copias de la base**: un servicio `copias` en el mismo `compose.yaml`
     que la vuelca una vez al día a `./datos/copias` y guarda las 14 últimas.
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
     proveedores: un VPS con **Ubuntu 24.04 o más nuevo** (o Debian 12),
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
| `mirar` | Qué hay: sistema, si se entra como root, Docker, quién ocupa el 80 y el 443, Caddy, ufw, Tailscale, memoria, otras apps. **No cambia nada.** Siempre lo primero. Si la línea `usuario` dice que NO es root, para y dile que el servidor tiene que dejar entrar a root (en su panel, al crearlo). |
| `instalar docker\|caddy\|cortafuegos\|swap` | Sólo lo que falte. Si una instalación anterior se cortó (se cayó la conexión, se reinició el servidor), la termina sola: vuelve a lanzar la misma orden. `swap` da memoria de reserva a un servidor de 2 GB o menos que no tiene. Del cortafuegos sólo **añade** SSH, 80 y 443: nunca lo apaga ni borra una regla. Si está apagado y hay otros puertos escuchando hacia fuera, se para y pide `--abrir <puertos>` o `--cerrar-los-demas`. |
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

**Un valor que sólo tiene ella** (la llave de un servicio de pagos o de
correo): pídeselo con `estudio valor --clave <CLAVE> --texto "<para qué es y
dónde lo encuentra>"`. Le sale un campo en el chat; lo pega y va directo al
`.env` de su servidor. A ti te llega «ya lo puso»; el valor no lo verás.
Después, `reconstruir`.

### El camino de un VPS vacío

1. `mirar`. Si `swap` dice 0 MB y la memoria es de 2 GB o menos, `instalar swap`. Si falta Docker, `instalar docker`. Si el 80 y el 443 están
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
3. El dominio, si quiere: dile exactamente qué registro `A` poner en el
   panel de su dominio (el nombre, y que el valor es la IP de su servidor,
   la que ve en su proveedor) y espera a que diga que ya. Después
   `sitio <app> <dominio>`. Sin dominio, `sitio <app> --prueba`; podrá
   cambiarla por su dominio cuando lo tenga.
4. Compruébalo (`estado`, y la web por HTTPS si hay dominio) y termina con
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
  su Caddyfile. Si no, dile en llano qué hay y lo único que habría que
  añadir, y espera.

### Publicar los cambios

Ella pulsa «🚀 Publicar los cambios». Con el código guardado (commit),
`publicar <app>`: el `.env` y los datos no se tocan. Después `estado <app>`
y `publicacion --estado publicada --url …`.

### Quitar del servidor

Es otro clic: «Quitar del servidor» (el permiso de publicar no la quita).
Te llega su mensaje; `quitar <app>` la para y la saca del proxy, sin borrar
su base, y `publicacion --estado quitada`. **Borrar sus datos no se hace
desde el chat**: si lo pide, dile que se hace a mano y que se pierden.

## Lo que no se hace

- Kubernetes, balanceadores, «la nube» por piezas, servidores de más: un VPS
  basta (reglas de alcance).
- Abrir puertos «para probar», túneles, tocar Tailscale o apagar el
  cortafuegos.
- `ssh`, `scp`, `rsync` o `git push` a pelo: están negados; todo por
  `servidor.sh`.
- Leer, enseñar o copiar el `.env` (el del servidor o uno local) o la llave
  privada.
- Apuntar la IP en el proyecto: lo que se apunta es el alias, y eso ya lo
  hace el estudio.
