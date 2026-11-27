---
name: publicar-en-vps
description: Publicar la aplicación en un VPS desde cero — usuario, firewall, Docker, dominio, HTTPS y copias de la base — paso a paso y con su sí en cada paso que cuesta dinero o no se puede deshacer. Úsala sólo cuando quien la encarga pida publicar (normalmente, la última iteración).
---

<!-- Del kit estudio v0.1 — no editar aquí: se cambia en el kit. -->

# Publicar en un VPS

Publicar es **decisión suya**, y aquí hay pasos que cuestan dinero (el
servidor, el dominio) o que se ven desde internet. Cada uno, con una tarjeta
y su sí. Y la página `publicar` (grupo «Publicar») con el diagrama de lo que
habrá: su dominio → HTTPS → la app → la base → las copias, todo en un
recuadro «TU SERVIDOR».

🔴 **El estudio no va al VPS.** Ni el estudio ni (si lo hay) el hub se
instalan en el servidor, y su puerto no se abre nunca: dan acceso a Claude
con permisos sobre el proyecto. Al servidor va **sólo la aplicación**.

🔴 **Las credenciales no pasan por ti ni por el estudio.** La contraseña del
proveedor, las llaves de API o del dominio: las pone ella donde toque (el
panel del proveedor, el `.env` del servidor). Tú le dices qué poner y dónde.

## 0. Lo que tiene que elegir ella

Con tarjetas `decide` y una recomendada:

- **Proveedor y tamaño** del VPS (uno pequeño: 1–2 vCPU, 2 GB de RAM suele
  sobrar al empezar), con su precio al mes.
- **Dominio**: si ya tiene uno o compra uno, y dónde.
- **Dónde se guardan las copias** fuera del servidor (otro proveedor, su
  computadora…).

## 1. El servidor, desde cero

Ella lo crea en el panel del proveedor (Ubuntu LTS) con **llave SSH**, no con
contraseña; si no tiene llave, le explicas cómo crearla en su computadora.

🔴 **Tú no tienes `ssh`** (no está permitido): las órdenes del servidor las
ejecuta ella en su terminal. Se las das **de una en una**, en un bloque para
copiar, con qué hace en una frase y **qué tiene que ver** si salió bien
(«debe decir `active (running)`»). Ella te pega lo que salió y sigues; si no
es lo esperado, paras y lo explicas antes del siguiente paso. Lo largo (el
`compose.yaml`, el `.env.ejemplo`, el `cron`) lo escribes tú en el
repositorio y llega al servidor por `git`.

Los pasos, por SSH desde su computadora:

1. **Actualizar**: `apt update && apt upgrade`.
2. **Un usuario suyo** con `sudo`, y entrar con él; luego, `root` sin acceso
   por SSH y sin contraseñas (`PermitRootLogin no`,
   `PasswordAuthentication no`). Se prueba entrar con el usuario nuevo
   **antes** de cerrar la sesión de root.
3. **Firewall** (`ufw`): sólo 22, 80 y 443. Nada más abierto.
4. **Actualizaciones de seguridad solas**: `unattended-upgrades`.
5. **Docker** desde el repositorio oficial, y su usuario en el grupo
   `docker`.

## 2. El dominio y HTTPS

- Un registro `A` del dominio (o subdominio) a la IP del servidor. Ella lo
  pone en el panel de su dominio; tú le dices exactamente qué.
- HTTPS con **Caddy** como proxy delante de la app, en el mismo
  `compose.yaml`: pide y renueva el certificado solo. Es una pieza, no una
  plataforma.

## 3. La aplicación

- El código llega por `git` (ella hace el `push` o te da su sí para que lo
  hagas tú) y se clona en el servidor.
- `.env` del servidor escrito **allí**, a mano, a partir de `.env.ejemplo`.
- `docker compose up -d --build` y las migraciones, que ejecuta ella; tú
  compruebas desde fuera la web por HTTPS, con capturas a 390 y 1200 px de la
  de verdad, al estudio.

## 4. Copias de la base

- Un `cron` diario que vuelca la base (`pg_dump`, `mysqldump` o copia del
  archivo SQLite con la app parada o con su orden de copia) a una carpeta
  fuera del contenedor, guarda las **14 últimas** y las sube al sitio que
  eligió.
- **Restaurar una vez de verdad**, en local, y contarle cómo se hace. Una
  copia que no se ha restaurado no se da por buena.

## 5. Cierre

Página `publicar` con `.funciona`: servidor actualizado, firewall, HTTPS,
app, copias, restauración probada. Lo que queda en sus manos (renovar el
dominio, pagar el servidor) dicho claro. Y en el `CLAUDE.md`, cómo se
actualiza la app (`git pull && docker compose up -d --build`) y cómo se
restaura una copia.

## Lo que no se hace

- Kubernetes, balanceadores, «la nube» por piezas, servidores de más: un VPS
  basta (reglas de alcance).
- Abrir puertos «para probar».
- `docker compose down -v` en el servidor: borra la base. Nunca sin copia
  reciente y su sí explícito.
