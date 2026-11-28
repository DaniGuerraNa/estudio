---
name: publicar-en-vps
description: Publicar la aplicación en su propio VPS (Ubuntu o Debian, con root por SSH) — en el chat del estudio, dejar el compose.yaml, el .env.ejemplo y el Caddyfile listos y explicárselo; en la sesión de publicar del hub, hacer los pasos por SSH con las órdenes del kit, una por permiso. Úsala cuando quien la encarga pida publicar, o al preparar la última iteración.
---

<!-- Del kit estudio v0.10 — no editar aquí: se cambia en el kit. -->

# Publicar en su servidor

Publicar es **decisión suya**, y hay pasos que cuestan dinero (el servidor,
el dominio) o que se ven desde internet. Cada uno con su sí. Su servidor es
**suyo**: un VPS con Ubuntu (24.04 o más nuevo) o Debian 12 y root por SSH,
muchas veces recién comprado y vacío, a veces con cosas ya dentro. Puede tener
varios, y cada proyecto elige a cuál va.

🔴 **El estudio no va al VPS.** Ni el estudio ni el hub se instalan en el
servidor, y su puerto no se abre nunca. Al servidor va **sólo la aplicación**.

🔴 **Las credenciales no pasan por ti.** Ni la contraseña del proveedor, ni
la llave privada, ni los valores del `.env`: el `.env` se escribe en el
servidor **sin leerlo**, con las órdenes del kit. Tú no lo abres, no lo
enseñas y no lo copias.

Hay **dos momentos**, y cada uno tiene sus permisos:

## A. En el chat del estudio: dejarlo listo (sin SSH)

Aquí no tienes `ssh`, ni `scp`, ni `git push`: están negados en cada turno.
Lo que haces es escribir en el repositorio lo que el servidor va a necesitar,
y enseñárselo:

1. **`compose.yaml`** con estas reglas, que el servidor comprueba antes de
   levantarla (si no las cumple, no se levanta y dice por qué):
   - el servicio que contesta se llama **`web`** y escucha en el **8000**
     dentro del contenedor;
   - su puerto se publica **sólo en 127.0.0.1** y con el de la app:
     `ports: ["127.0.0.1:${PUERTO:-8000}:8000"]` (Docker se salta el
     cortafuegos: un `8000:8000` la abriría a internet);
   - los datos en un volumen con nombre o en `./datos` (nada fuera de la
     carpeta de la app);
   - el `.env` con `env_file: .env`;
   - nada de `privileged`, `cap_add`, `devices`, `network_mode: host`, ni el
     socket de Docker. Una app no los necesita.
   - La memoria y la CPU las pone el servidor (256 MB y media CPU por
     servicio): no hace falta escribirlas.
2. **`.env.ejemplo`**: cada clave que la app lee, con un valor de ejemplo o
   vacío, y un comentario de qué es. Nunca un valor de verdad. `.env` va en
   `.gitignore`.
3. **Copias de la base**: un servicio `copias` en el mismo `compose.yaml`
   que la vuelca una vez al día a `./datos/copias` y guarda las 14 últimas
   (así no hace falta tocar el `cron` del servidor), y cómo se restaura.
   Una copia que no se ha restaurado una vez, en local, no se da por buena.
4. La página `publicar` (grupo «Publicar»): el diagrama de lo que habrá —su
   dominio → HTTPS → la app → la base → las copias, en un recuadro «TU
   SERVIDOR»—, lo que le va a costar al mes, y qué tiene que tener a mano:
   - **un VPS** (Ubuntu 24.04 o más nuevo, o Debian 12; uno pequeño, 1–2
     vCPU y 2 GB, suele sobrar) con **acceso root por SSH**;
   - **un dominio o subdominio**, si quiere uno; sin él se puede probar con
     la IP (`<app>.<ip-con-guiones>.sslip.io`).
5. Una tarjeta `decide` y, con su sí, dile cómo sigue: en la tarjeta
   **«Publicar»** de este estudio, «Agregar mi servidor» (si aún no lo tiene)
   y después «Publicar». Eso abre el hub, que prepara la llave y la sesión.

## B. En la sesión de publicar del hub: los pasos por SSH

Esa sesión la abre el hub en la carpeta del proyecto, con su encargo escrito:
el alias del servidor (el de `~/.ssh/config`, nunca la IP), el nombre de la
app y la ruta de `servidor.sh`. Cada orden te la aprueba ella en esa ventana:
**una orden hace una cosa**, y antes de cada una dile en una frase qué hace.

Todo va por `bash <kit>/herramientas/servidor.sh <alias> <orden>`:

| Orden | Qué hace |
|---|---|
| `mirar` | Qué hay: sistema, si se entra como root, Docker, quién ocupa el 80 y el 443, Caddy, ufw, Tailscale, memoria, otras apps. **No cambia nada.** Siempre lo primero. Si la línea `usuario` dice que NO es root, para ahí: dile que el servidor tiene que dejar entrar a root (en su panel, al crearlo) y no sigas. |
| `instalar docker\|caddy\|cortafuegos` | Sólo lo que falte. Del cortafuegos sólo **añade** SSH, 80 y 443: nunca lo apaga ni borra una regla. Si está apagado y hay otros puertos escuchando hacia fuera, se para y pide `--abrir <puertos>` o `--cerrar-los-demas`. |
| `preparar <app>` | Su carpeta `/srv/estudio/<app>/`, el repositorio al que se hace push y su puerto propio. |
| `publicar <app>` | `git push` de lo guardado a ese repositorio; el servidor lo construye y lo levanta. |
| `env <app> desde-ejemplo` | Las claves de `.env.ejemplo` que falten, con su valor de ejemplo. |
| `env <app> generar <CLAVE>` | Un valor al azar (contraseñas, `SECRET_KEY`): se queda allí, no sale. |
| `env <app> poner <CLAVE>` | Un valor que sólo tiene ella: se abre una ventana aparte y ella lo pega ahí. Tú no lo ves. |
| `env <app> hay <CLAVE>` / `claves` | Si tiene valor: «sí» o «no», nunca el valor. |
| `reconstruir <app>` | La levanta otra vez (tras escribir el `.env`). |
| `sitio <app> <dominio>` | Su dominio con HTTPS en el Caddy del servidor. |
| `estado <app>` | En qué quedó y lo último que dijo. |
| `quitar <app>` | «Quitar del servidor»: la para y la saca del proxy; código, `.env` y datos se quedan. |

Al empezar, y cada vez que cambie algo, dilo al estudio:
`estudio publicacion --servidor <alias> --estado preparando|publicada|fallo|quitada [--url https://…] [--nota "…"]`.

### El camino de un VPS vacío

1. `mirar`. Si falta Docker, `instalar docker`. Si el 80 y el 443 están
   libres y no hay Caddy, `instalar caddy`. Si ufw no está o no tiene 80 y
   443, `instalar cortafuegos`. Si ufw está apagado y `mirar` enseña en
   `escuchando` otros puertos que el 22, el 80 y el 443, encenderlo los
   cortaría: pregúntale cuáles usa alguien de fuera y pasa
   `--abrir 8080,9000` con ésos, o `--cerrar-los-demas` si te dice que
   ninguno. Sin eso, la orden se para y lo dice.
2. `preparar <app>`, `publicar <app>` (la primera vez dirá que falta el
   `.env`), `env <app> desde-ejemplo`, `env <app> generar …` por cada
   secreto que la app se inventa, `env <app> poner …` por cada uno que sólo
   tiene ella, y `reconstruir <app>`.
3. El dominio: dile exactamente qué registro `A` poner en el panel de su
   dominio (nombre y la IP de su servidor, que ve ella en su proveedor) y
   espera a que lo haga. Después `sitio <app> <dominio>`.
4. Compruébalo desde fuera (la web por HTTPS; capturas a 390 y 1200 px con
   `estudio captura`) y apunta `estudio publicacion … --estado publicada --url …`.

### Si su servidor ya tiene cosas: convivir

- **Lo que ya está no se reinstala ni se toca**: su Docker, su proxy, sus
  contenedores, su ufw, su Tailscale.
- **Si el 80 y el 443 ya los ocupa otro proxy**, no se instala otro ni se
  pelea por ellos. La app queda igual en su carpeta y en su puerto de
  127.0.0.1. Si ese proxy es un Caddy en un contenedor que importa una
  carpeta de sitios, `sitio <app> <dominio> --contenedor <nombre> --dir
  <carpeta> --red <su red>` lo enchufa sin tocar su Caddyfile. Si no, dile
  en llano qué es lo que hay y lo único que habría que añadir, y espera: no
  edites configuración de otro.
- Nunca `docker compose down` ni nada sobre contenedores que no sean de
  `estudio-<app>`.

### Publicar los cambios

Con el código guardado (commit), `publicar <app>`: el `.env` y los datos no
se tocan. Después `estado <app>` y la comprobación desde fuera.

### Quitar del servidor

`quitar <app>` para la app y la saca del proxy, sin borrar su base. Borrar
del todo (`quitar <app> --borrar-datos`) sólo si ella lo pide con esas
palabras en esta ventana, y después de decirle en llano que sus datos se
pierden: deja una copia de la carpeta, pero **no** de los volúmenes de
Docker. Sin esa petición, nunca.

## Lo que no se hace

- Kubernetes, balanceadores, «la nube» por piezas, servidores de más: un VPS
  basta (reglas de alcance).
- Abrir puertos «para probar», túneles (`ssh -R/-L/-D`, ngrok, cloudflared),
  tocar Tailscale o apagar el cortafuegos.
- `docker compose down -v` o borrar volúmenes sin copia y sin su sí.
- Leer, enseñar o copiar el `.env` del servidor, o la llave privada.
- Guardar la IP en el proyecto: lo que se apunta es el alias.
