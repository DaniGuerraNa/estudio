# Cambios del kit estudio

## 0.21 — 2026-12-10

### Qué tienes que hacer

- Actualizar el estudio desde el hub (pantalla Estudio, «Preparar con
  Claude»).

### Qué cambia en lo que ya usabas

- **El estudio se pinta con los colores del hub** (los que eliges en su
  Guía, «Usar para todo»), y pasa a oscuro como él. En la cabecera,
  «Colores» deja elegir otros sólo para el estudio y sólo en ese aparato,
  o «Claro», el de antes. Las maquetas de tu app conservan sus colores.

## 0.20 — 2026-12-10

### Qué tienes que hacer

- Actualizar el estudio desde el hub (pantalla Estudio, «Preparar con
  Claude»).
- Si tu servidor tiene el Docker de Ubuntu y al publicar sale «falta docker
  buildx en el servidor», Claude corre `instalar docker`, que ahora lo pone,
  y vuelve a publicar. Tu app sigue funcionando con la versión que ya tenía.

### Qué cambia en lo que ya usabas

- **`instalar docker` pone también `buildx`.** Desde la 0.19 cada app se
  construye con su propio constructor de buildx, y el Docker de Ubuntu
  (`docker.io`) no lo trae: decía «Docker y compose ya están» y la
  publicación fallaba con «no pude crear su constructor». Ahora instala el
  paquete de buildx del mismo origen que tu Docker (`docker-buildx` en
  Ubuntu, `docker-buildx-plugin` con el de docker.com), comprueba que es la
  0.17 o más nueva, y no toca un Docker de origen desconocido: lo dice.
- `mirar` enseña una línea `buildx`, y al publicar, si falta, el servidor lo
  dice con esas palabras en vez de un error de Docker.

## 0.19 — 2026-12-09

### Qué tienes que hacer

- Actualizar el estudio desde el hub (pantalla Estudio, «Preparar con
  Claude»), o reiniciarlo si ya tienes la versión nueva
  (`systemctl --user restart estudio`).
- Si tu app ya está publicada: la próxima vez que Claude la publique, el
  servidor revisa su `compose.yaml` con las reglas nuevas (abajo). Lo más
  habitual que pedirá: un `.dockerignore` que deje fuera `.env` y `datos`
  si la app se construye en el servidor, y quitar el `image:` o el
  `container_name` de lo que se construye. Si algo no cumple, tu app sigue
  funcionando con la versión que ya tenía, el servidor dice qué falta y
  Claude lo arregla en el mismo chat antes de volver a publicar.

### Nuevo

- **Una puerta pública para un servicio, decidida por ti.** Algunos
  servicios tienen que recibir conexiones de internet directamente, con su
  propio certificado (por ejemplo, el que recibe la telemetría de un coche),
  y no pueden ir detrás de Caddy. Ahora Claude te lo puede proponer con una
  tarjeta: «¿Abro el puerto N/tcp a internet para «servicio»?», con un aviso
  del estudio que dice qué queda abierto y cómo se cierra. Sólo con tu «Sí,
  ábrela» se abre, y sólo ese servicio en ese puerto.
- **Ese servicio va con condiciones duras**, o no se levanta: una imagen
  fijada (nunca `latest`), sin root, sin poder cambiar sus archivos, sin
  permisos de sistema y con sus certificados en sólo lectura. El servidor le
  pone además poca memoria (128 MB) y un cuarto de CPU.
- **Sus certificados se hacen en tu servidor**, nunca en el repositorio:
  Claude los crea allí con una orden, y lo único que sale es el de su
  autoridad (público), el que va en la configuración del cliente. Las llaves
  no salen del servidor, y si el repositorio trae certificados no se publica.
- **Se cierra cuando quieras**: pulsa «Publicar» o «Quitar del servidor» y
  pídele a Claude que la cierre (quitar la app también la cierra). Antes de
  decir que está cerrada, el servidor comprueba que ese puerto ya no
  escucha. «Mirar» tu servidor enseña las puertas abiertas.
- Si tu proveedor tiene un cortafuegos en su panel, Claude te dirá que abras
  allí ese puerto: desde el servidor no se llega.

### Qué cambia en lo que ya usabas

- 🔴 **Un `compose.yaml` que monte algo de fuera de la carpeta del proyecto
  ya no se levanta.** Antes se aceptaba lo que estuviera en la carpeta de la
  app en el servidor, que también guarda su repositorio, su puerto y su
  puerta pública; un contenedor que la montara podía cambiarlos. Ahora sólo
  vale lo que está dentro del proyecto (`./datos`, por ejemplo) o un volumen
  con nombre. Si te pasa, el servidor dice qué montaje es; Claude lo arregla.
- **Un `.env` o un `.env.ejemplo` que sea un enlace a otro archivo se
  rechaza**: el servidor escribía a través de él. Tienen que ser archivos de
  verdad (el `.env` ni siquiera va en el repositorio).
- **Tampoco se levanta un compose que use los datos de otra app** (un volumen
  `external` que no es de esta app) **ni uno cuyo build lea carpetas de fuera
  del proyecto** (`build.additional_contexts`). Los datos de tu app van en
  sus volúmenes o en `./datos`, como hasta ahora.
- **Ni uno que lea del servidor por otras puertas**: un volumen con el nombre
  de otro (`name:`), un `env_file` o un `label_file` de fuera del proyecto,
  `build.ssh` (las llaves del servidor en la construcción) o un Dockerfile
  de fuera. Y una tarjeta «Te pido un sí» sólo vale si la puso el estudio:
  si tenías una sin contestar de antes de actualizar, Claude te la vuelve a
  poner.
- **Ni uno que se dé el servidor por otras claves**: el socket de Docker
  (`use_api_socket`), un programa del servidor (`provider`), la red del
  servidor o privilegios en la construcción (`build.network`,
  `build.privileged`, `build.entitlements`), aparatos (`device_cgroup_rules`,
  `gpus`), un cgroup o un runtime propios, quitarse el límite de memoria
  (`oom_kill_disable`, `oom_score_adj` negativo), ganchos privilegiados o un
  `include`.
- **Se levanta exactamente lo que se revisó**: si el `compose.yaml` o el
  `.env` cambian mientras se publica, no cuenta. Y ningún servicio puede
  montar para escribir la carpeta entera del proyecto (`./`) ni una que
  contenga lo que monta otro, ni montar algo que sea un enlace: los datos,
  en `./datos`.
- **Más reglas para que lo revisado sea lo que se monta**: ninguna ruta con
  `$` en el nombre; nada de escritura sobre una carpeta que sea o contenga
  algo que Docker lee al levantar (otro montaje, un secreto, el build); los
  volúmenes con nombre, sólo los de siempre (sin otros drivers ni opciones);
  los certificados viven fuera del código (`/srv/estudio/<app>/certs`, de
  root y del grupo del servicio público) y sólo ese servicio los monta, de
  sólo lectura, con la ruta exacta que dice la orden; y el servicio con puerta pública no
  puede ser `web`, va con `user: "uid:gid"` (los dos, ninguno 0) y sus
  certificados no se le dan a un usuario de verdad del servidor.
- **No se publica un repositorio con enlaces (symlinks) ni con `certs/` o
  `datos/`** (van en el `.gitignore`: son del servidor): el push lo rechaza
  git, y publicar le pone ese gancho a las apps preparadas antes. Tampoco
  un `.env` versionado (lo escribe el servidor), ni `profiles`, etiquetas de
  yaml o claves que no sean texto en el compose, ni `COMPOSE_*`/`DOCKER_*`
  en el `.env`. Al publicar, el servidor construye, para y quita los
  contenedores de antes, vuelve a revisar y levanta: la app se corta unos
  segundos en cada publicación. Un volumen suyo que ya existía con otra
  carpeta no se monta (dice cómo quitarlo a mano). Lo que se construye,
  con un constructor sólo de la app (no ve las imágenes ni la caché de las
  demás) y con un nombre que pone el servidor: sin `image:` ni
  `build.tags`, y su `.dockerignore` con `.env` y `datos`. Las imágenes que
  no se construyen se bajan del registro en cada publicación (antes de
  parar nada). Ni `container_name`, `hostname`, `links` y parecidos, ni
  montajes de imagen; ningún contenedor tiene `NET_RAW`, y en la red del
  proxy sólo entra `web`, conectado por el servidor con su propio nombre
  (`app.<app>.estudio`; el sitio apunta ahí, sin el alias `web` que
  compartían todas). `sitio --contenedor` comprueba que el proxy y su red
  existen y no son de ninguna app. Una imagen va siempre por su nombre de
  registro (nunca un id) y sin `pull_policy`. Las imágenes de antes
  (`estudio-<app>-<servicio>`, que podían llevar el `.env` dentro) se borran
  solas al publicar, sólo las que compose hizo para esa app. Desde un proyecto sólo se toca SU app del servidor, y
  pasar al estudio una app vieja va atado al proyecto de compose de su sí,
  y el nombre de la app en el servidor es siempre el id del proyecto en el
  estudio (si dos proyectos largos darían el mismo, el segundo no publica y
  lo dice). Con un proxy en contenedor, el servidor comprueba que es un Caddy,
  que su red no tiene nada más que él y las apps, y que la carpeta de sitios
  es la que él monta; la app entra en esa red sólo cuando ya contesta. El
  constructor de cada app va en su propia red.
  Las copias esperan al mismo cerrojo y no crean la carpeta de una app que no
  está preparada. Publicar,
  reconstruir, la puerta y quitar ya no corren a la vez para la misma app.
  Del compose, sólo `.env` como `env_file`, sin `include`, `extends` ni
  `label_file` (donde compose los lee; un `environment` con ese nombre
  pasa), sólo su red (y la del proxy), y del `build` sólo sus claves
  de siempre, sin caché en una carpeta. El servidor necesita python3-yaml
  para revisarlo: Ubuntu y Debian lo traen, y si no, `instalar docker` lo pone.
- **Si tienes el hub y activaste los informes de fallos, el estudio también
  manda los suyos**: Claude que no arranca, un fallo en un turno y un corte
  por silencio. Nunca lo que escribes ni lo que contesta Claude.

## 0.18 — 2026-12-09

### Qué tienes que hacer

- Actualizar el estudio desde el hub (pantalla Estudio, «Preparar con
  Claude»), o reiniciarlo si ya tienes la versión nueva
  (`systemctl --user restart estudio`).

### Qué cambia en lo que ya usabas

- **Se acabó el «No se pudo arrancar Claude (No such file or directory)»
  cada pocos mensajes.** Pasaba cuando Claude Code se estaba actualizando
  justo al empezar un turno: mientras se actualiza, su archivo no está. Ahora:
  - los turnos del estudio ya no actualizan Claude por su cuenta (se sigue
    actualizando cuando lo abres en la terminal);
  - si al empezar un turno no está, el chat dice «Esperando a Claude, que se
    está actualizando» y lo espera hasta 2 minutos en vez de cortar;
  - si se instaló en otro sitio (por ejemplo, pasó de npm al instalador
    propio), usa el que encuentre.
- Si aun así no arranca, el aviso dice qué ruta buscó y cuánto esperó.
  Tu mensaje sigue sin perderse: «Retomar» lo vuelve a mandar.

## 0.17 — 2026-12-08

### Qué tienes que hacer

- Reiniciar el estudio para que cargue la versión nueva (en el hub, pantalla
  Estudio, «Preparar con Claude», o `systemctl --user restart estudio`).
- Para entrar en GitHub con un código desde el estudio hace falta `gh` (la
  herramienta de GitHub) en la computadora. Sin ella, el botón funciona igual
  si tu computadora ya sabe entrar en tu repositorio, y si no, te lo explica.

### Nuevo

- **«⬆️ Subir cambios al repo»**, tu botón para subir los cambios a tu
  repositorio (GitHub u otro), en el bloque «Tu repositorio» de la columna
  derecha (en el teléfono, encima del chat). Antes de subir te enseña a qué
  repositorio y rama, cuántos cambios y cuáles, y espera tu «Sí, subir».
- **Si hay cambios sin guardar**, te los enseña y los guarda con un mensaje
  que te propone (lo puedes cambiar), o se lo pides a Claude con «Que Claude
  lo guarde».
- **La primera vez** te guía para crear tu repositorio en GitHub y te pide su
  dirección; con eso queda conectado. Una dirección con una contraseña o un
  token dentro no se acepta.
- **Conectar tu GitHub con un código**: si tu computadora no puede entrar y
  tiene `gh`, te da un código de un solo uso para pegarlo en GitHub. La
  sesión la guarda `gh`; el estudio no guarda ninguna contraseña.
- **Los fallos, en llano y con qué hacer**: el repositorio tiene cambios que
  aquí no están (no se sube a la fuerza nunca), la rama está protegida, la
  computadora no puede entrar en tu cuenta, tu cuenta no puede escribir ahí,
  no encuentra el repositorio, no hay internet, un archivo demasiado grande.
  Cada uno con «Que Claude me guíe», que se lo pide en el chat.
- **No sube lo que parece una contraseña** (`.env`, llaves): en el
  repositorio quedaría para siempre.

### Qué cambia en lo que ya usabas

- **Claude ya no te dice que no puede subir tus cambios.** Sigue sin poder
  hacerlo él (es decisión tuya), pero ahora te dice dónde está tu botón. Si
  lo intenta, el aviso del chat también te lo señala.
- Para ayudarte cuando el botón no puede, Claude puede ahora traer y juntar
  los cambios del repositorio (`git fetch`, `git pull --no-rebase`, `git
  merge`) y crear una rama nueva (`git switch -c`). Todo en tu computadora:
  subir sigue siendo tu clic.

## 0.16 — 2026-12-04

### Qué tienes que hacer

- Reiniciar el estudio para que cargue la versión nueva (en el hub, pantalla
  Estudio, «Preparar con Claude», o `systemctl --user restart estudio`).

### Qué cambia en lo que ya usabas

- **Una instrucción larga ya no se corta a los 30 minutos.** Antes, cada
  turno de Claude se paraba a la media hora aunque estuviera avanzando, y lo
  que quedaba en la cola esperaba. Ahora puedes darle algo largo y dejarlo
  trabajando: mientras Claude siga haciendo cosas (escribir, ejecutar
  órdenes, consultar), no se corta.
- **Sólo se corta si parece atascado**: cuando lleva 20 minutos sin dar
  ninguna señal, o si un turno pasa de 8 horas seguidas, como seguro. El
  aviso dice cuál de las dos cosas pasó («Claude llevaba 20 min sin dar
  señales…» o «El turno pasó del máximo de 8 h…»), y «Retomar» lo continúa
  como siempre.
- Quien quiera otros valores: `ESTUDIO_SILENCIO_MIN` (minutos sin señales,
  20) y `ESTUDIO_PLAZO_MIN` (tope del turno en minutos, ahora 480).

## 0.15 — 2026-12-01

- **Arreglo: el estudio dice la versión que corre.** La 0.14 se instalaba
  bien pero seguía presentándose como 0.13, y el hub volvía a ofrecer la
  actualización a quien ya la tenía. Trae lo mismo que la 0.14.

## 0.14 — 2026-12-01

- **El chat acepta cualquier archivo.** Además de imágenes y audios: un .md,
  un .json, un .zip, un PDF, una hoja de cálculo, un vídeo… Claude los abre
  (un .zip lo descomprime aparte, fuera de tu app) y sabe cómo se llamaban.
  En el chat salen con su nombre y se pueden volver a bajar; nunca se abren
  dentro del estudio.
- **Vídeos.** Claude no los ve, pero lo que se oye se pasa a texto como un
  audio (en vídeos de hasta 25 MB) y puedes leerlo en «Lo que se oye».
- **Archivos grandes.** Desde 100 MB te pregunta antes de adjuntarlo, porque
  subirlo tarda y ocupa disco; el máximo es 2 GB por archivo, y si el disco se
  quedaría casi lleno te lo dice sin guardar nada.

## 0.13 — 2026-11-29

- **Hablarle con la voz.** Junto a la caja del chat, un micrófono para
  dictar (lo dicho aparece en la caja para que lo revises) y el **modo voz**:
  hablas sin tocar nada, cuando te callas se lo manda a Claude, te lee su
  respuesta con la voz de tu computadora y vuelve a escucharte. Las tarjetas
  no las lee: te avisa de que hay algo para revisar.
- **Audios en el chat.** Con 📎, pegándolos o soltándolos: notas de voz,
  mp3, m4a, ogg o wav, de hasta 25 MB. Claude no oye: le llega lo que dicen,
  pasado a texto en tu máquina; tú puedes volver a oírlo y ver «Lo que
  entendí».
- Las dos cosas usan el dictado del hub (necesitas el hub con su modelo del
  dictado descargado). Sin el hub, el estudio funciona igual, sin micrófono.

## 0.12 — 2026-11-29

- **En tema oscuro ya se lee todo.** Algunas cajas de las páginas (las de
  datos y plantillas, por ejemplo) salían blancas con el texto casi blanco.
  Ahora llevan su propio color de texto, y Claude escribe sus estilos con los
  colores del estudio, que cambian con el tema.

## 0.11 — 2026-11-29

- **Consultar internet, con un botón.** Cuando Claude quiere leer una página
  o una API pública (un mapa, una tarifa), el estudio te lo pide con
  «Permitir», y vale para todo el proyecto. Antes no salía ningún botón y
  Claude se quedaba pidiéndolo.
- **Los avisos dicen la verdad.** Lo que no se permite desde aquí por
  seguridad (curl, wget, borrar…) lo dice en llano y no promete ningún
  botón: Claude busca otra forma. El mismo aviso repetido sale una sola vez,
  con «×3».
- Una dirección larga en un aviso ya no se sale del recuadro.

## 0.10 — 2026-11-28

### Qué tienes que hacer

- Reiniciar el estudio para que cargue la versión nueva (en el hub,
  pantalla Estudio, «Preparar con Claude»). Nada más: publicar ya no
  necesita el hub.

### Nuevo

- **Publicar en tu servidor, en el mismo chat.** Dile a Claude «quiero
  publicarla» o pulsa «🚀 Publicar» en el bloque de la derecha. En la
  conversación te sale la tarjeta de tu servidor:
  - ¿Ya tienes uno? Si no, Claude te explica qué contratar: un VPS con
    Ubuntu 24.04 (también sirven 22.04 y Debian 12), de 1 a 2 GB, cerca de
    quien la va a usar.
  - «Agregar mi servidor»: un nombre y su dirección. El estudio le hace una
    llave, y tú eliges cómo dársela:
    - **«Lo hago yo»**: te la enseña con un botón «Copiar», para pegarla en
      «SSH keys» del panel de tu proveedor (o una línea para su consola), y
      «Ya la pegué» comprueba que entra.
    - **«Hazlo tú»**: pegas la contraseña de root que te dio el proveedor en
      un campo del chat. El estudio la usa una sola vez para dejar la llave,
      no la guarda en ningún sitio y Claude no la ve. Después te ofrece
      cerrar la entrada con contraseña (recomendado), sin hacerlo si no
      quieres. Si tu proveedor pide cambiarla la primera vez, te lo dice.
  - «🚀 Publicar en …»: ése es tu sí. Claude hace los pasos y tú ves cada
    uno: «Conectándome a tu servidor», «Instalando Docker», «Levantando tu
    app»… hasta «✓ Lista en https://…».
- **Sin dominio, igual se publica**: con una dirección de prueba que lleva a
  tu servidor (`tu-app.<su-ip>.sslip.io`, con HTTPS). No tienes que darle la
  IP a Claude; cuando tengas tu dominio, se cambia.
- **Varios servidores**: cada proyecto elige el suyo, y si recreas uno se
  le cambia la dirección sin rehacer la llave.
- **Un VPS vacío se prepara entero** (Docker, Caddy con HTTPS y el
  cortafuegos, sólo lo que falte). Si ya tiene cosas, no se reinstala ni se
  toca nada de lo suyo, y el cortafuegos no se enciende sin preguntarte por
  lo que ya escucha hacia fuera.
- **Si la instalación se corta** (se cae la conexión, se cierra el portátil,
  se reinicia el servidor), volver a pulsar «Publicar» la termina: el kit
  acaba lo que quedó a medias y espera si el servidor está instalando sus
  propias actualizaciones. Un Docker que ya tenías sigue sin tocarse.
- **Ubuntu 22.04 y Debian 12 también tienen HTTPS**: no traen Caddy en sus
  repositorios, y el kit añade el oficial de Caddy, firmado, para instalarlo.
- **Memoria de reserva (swap)** en un servidor de 2 GB o menos que no tiene,
  para que construir la app no se quede sin memoria.
- **Si quitas la app y rehaces el proyecto**, publicar con el mismo nombre ya
  no se atasca: si es la misma app, Claude la reemplaza, conservando su
  `.env` y sus datos.
- **Cada app con su carpeta, su puerto y sus límites** en el servidor
  (`/srv/estudio/<app>/`, sólo en 127.0.0.1, 256 MB y media CPU por
  servicio), y su compose se revisa antes de levantarla.
- **El `.env` se escribe en el servidor sin que nadie lo lea.** Los secretos
  que la app se inventa se generan allí. Los tuyos (la llave de un servicio
  de pagos, por ejemplo) los pegas en un campo del chat y van directo a tu
  servidor: Claude no los ve.
- **«Quitar del servidor»**: para la app y la saca del proxy, sin borrar sus
  datos. Es un clic aparte.
- **«Sin pedir permiso»**, en «Sesión de Claude»: si lo enciendes, Claude
  deja de pedirte permiso para cada orden, en todos tus proyectos. Antes te
  avisa de lo que significa. Siguen prohibidos entrar en tu servidor sin tu
  clic, los túneles, leer tus llaves y tus `.env` y borrar los datos de una
  app publicada. Cada chat lo enseña con una placa.
- Al elegir la tecnología, Claude te propone también dónde vive: directo en
  tu VPS o sólo en tu computadora por ahora.
- **Copias de seguridad de tu app.** Cada noche tu servidor guarda una
  copia de su base: la SQLite, o el volcado de su Postgres o MySQL, y los
  demás archivos de sus datos. Se quedan las 14 últimas. Fuera del servidor,
  eliges tú en una tarjeta:
  - **en tu Google Drive** (la recomendada): pulsas «Conectar mi Google
    Drive» y das el permiso en tu navegador. Sólo ve la carpeta «Estudio»
    que crea, y el permiso se queda en tu servidor: ni en tu computadora ni
    en el chat.
  - **en tu computadora**: el estudio se trae la última cada día que está
    abierto, a su carpeta de copias, fuera del proyecto (ni Claude ni git
    las tocan).
  Si llevan días sin hacerse, el bloque «Publicar» y el chat te lo dicen.
  Para volver a una copia, pídeselo a Claude: te pide tu sí en una tarjeta y
  antes guarda lo que hay ahora.
- **Imágenes en el chat.** Pega una captura (Ctrl+V), suelta imágenes en
  la conversación o elígelas con 📎, y Claude las ve. Antes de mandarlas
  salen en miniatura con una ✕ para quitarlas. Sirven PNG, JPG, WebP y GIF,
  hasta 10 MB cada una y 6 por mensaje; si una no vale, te dice por qué (un
  SVG, por ejemplo, no se acepta porque puede llevar código dentro). Quedan
  en `estudio/adjuntos/` del proyecto, fuera de git: si alguna tiene que ir
  en la app, Claude la copia a su sitio.
- **Tu dominio, con lo exacto que hay que poner.** Claude te da el registro
  tal cual (tipo, nombre y la dirección de tu servidor) y te dice cuándo ya
  apunta.

### Qué cambia en lo que ya usabas

- **Lo que ya contestaste no se vuelve a preguntar.** Si en la 0.9 Claude te
  preguntó por el dominio, las copias o dónde vive el código, la 0.10 lo lee
  de tus respuestas. Claude sólo te pregunta, con una opción recomendada, lo
  que cuesta dinero o pide una cuenta tuya; lo demás lo decide él.
- **Si tu proyecto ya tiene GitHub**, publicar también guarda allí el
  código, como copia fuera de tu computadora. La app se sigue publicando
  directo a tu servidor.
- **Si tu servidor ya tenía tu app** (la montó un Claude de antes, quizá
  bajándola de GitHub), el estudio la ve y no la pisa. Con tu sí en una
  tarjeta, Claude la pasa al esquema del estudio: copia sus datos, para la
  vieja sin borrarla y los pone en la nueva.
- **Ubuntu 22.04 también puede guardar las copias en Google Drive**: su
  rclone es viejo, y el kit pone el oficial, comprobado.

- Mientras tu clic en «Publicar» tiene abierto el permiso de tu servidor
  (dos horas como mucho), el chat lo dice, con «Cerrar ahora». Claude entra
  en él por las órdenes del kit: `ssh`, `scp`, `rsync`, `git push` y
  `python -c` se le niegan siempre. Es una barrera para lo evidente, no una
  jaula: corre con tu usuario, y un programa escrito a propósito podría
  saltársela.
- En local, a Claude se le niega leer y escribir un `.env`. La app arranca con
  valores de desarrollo por omisión; lo de verdad vive sólo en tu servidor.
- `git push` ya no se niega en el `.claude/settings.json` del proyecto: se
  niega en cada turno, y lo hace `servidor.sh` al publicar. Los proyectos
  viejos lo pierden solos al arrancar el estudio, y nada más de ese archivo
  cambia.
- Un turno con el permiso de tu servidor abierto tiene una hora, no 30
  minutos: instalar Docker y construir en un servidor pequeño tarda.

## 0.9 — 2026-11-28

### Qué tienes que hacer

- Reiniciar el estudio para que cargue la versión nueva: en el hub,
  pantalla Estudio, «Preparar con Claude».

### Qué cambia

- **Se acabó el «ejecutando una orden» de 30 minutos.** Si Claude dejaba
  algo corriendo en segundo plano (la app de prueba), Claude Code, al morir
  eso, se abría otro turno él solo para volver a arrancarlo, una y otra vez,
  hasta el plazo. Medido con el `claude` real: ahora el turno acaba con su
  respuesta y lo que venga después no se pinta ni se espera.
- **Se ve en qué está trabajando.** En vez de «Ejecutando una orden» sale lo
  que hace, con las palabras de Claude («Levantar la app de prueba»),
  cuántos minutos lleva en ese paso y, debajo, los pasos que ya hizo. A
  partir de 5 minutos en el mismo paso dice que, si parece atorado, se
  puede «Parar».

## 0.8 — 2026-11-27

Probada con el `claude` real: una sesión perdida, la app de prueba entre
turnos y las capturas.

### Qué tienes que hacer

- Reiniciar el estudio para que cargue la versión nueva: en el hub,
  pantalla Estudio, «Preparar con Claude».

### Qué cambia

- **La app de prueba sigue abierta cuando Claude termina.** Antes la
  levantaba Claude dentro de su turno, y Claude Code la apagaba al
  acabarlo, así que «↗ Abrir la app de prueba» llevaba a nada. Ahora la
  arranca el estudio (`estudio app arrancar|parar|estado`), con su registro
  en `estudio/app.log`. Si el estudio se reinicia, la vuelve a levantar.
  Sólo arranca servidores de desarrollo conocidos y siempre en 127.0.0.1.
- **Si Claude perdió la conversación, el proyecto sigue.** Claude Code
  borra las conversaciones antiguas, y desde entonces cada mensaje fallaba.
  Ahora el estudio empieza una conversación nueva con el mismo mensaje, y
  Claude se pone al día con lo que hay en el proyecto.
- **Capturas también en una WSL sin las librerías del navegador.**
  `estudio captura` usa Playwright, instala su navegador si falta y, si no
  arranca, usa el Edge o el Chrome de Windows. Nunca pide `sudo`.
- Los proyectos viejos reciben `estudio/app.log` en su `.gitignore`.

## 0.7 — 2026-11-27

Medida con el `claude` real, no sólo con el falso: un proyecto nuevo, de
cero a la iteración 1, con la configuración de una máquina recién instalada.

### Qué tienes que hacer

- Reiniciar el estudio para que cargue la versión nueva: en el hub,
  pantalla Estudio, «Preparar con Claude».

### Qué cambia

- **Claude puede leer el método del estudio.** Las reglas de alcance y los
  estándares están en la carpeta del kit, fuera del proyecto, y Claude Code
  no le dejaba leerlos: trabajaba sin ellos. Ahora puede leer el kit, pero
  no escribir en él.
- **Menos frenazos al construir.** Se añaden `.venv/bin/python`,
  `.venv/bin/pip`, `.venv/bin/django-admin` y `.venv/bin/playwright`, también
  con la ruta entera del proyecto, además de `uv init` y de las variantes
  `npx -y` de las capturas. Claude recibe instrucciones de usar una orden
  por llamada, sin `cd … &&`, sin `source` y sin tuberías.
- **Sin Docker y sin librerías del navegador, sigue.** No pide instalarlos
  ni usar `sudo`.
- **Los commits funcionan aunque la máquina no tenga autor de git.** El
  autor va en el entorno del turno y no se escribe en la configuración de
  nadie.
- **Un proyecto viejo se pone al día al arrancar el estudio:** sus skills y
  la ruta del método en su `CLAUDE.md`.
- **Al actualizar, el instalador reinicia el estudio.** Antes, `enable
  --now` dejaba corriendo la versión vieja. Además, el servicio ve `node`,
  `npx` y `uv` aunque vivan en una carpeta propia (nvm, fnm, cargo).
- Las capturas admiten `_` en el nombre.
- El aviso de un permiso dice «leer» cuando Claude sólo quería leer.

## 0.6 — 2026-11-27

### Qué cambia

- **Las capturas ya no se frenan.** Claude puede instalar el navegador que
  las hace (`npx playwright install`) y comprobar su versión.

## 0.5 — 2026-11-27

### Qué tienes que hacer

- Reiniciar el estudio para que cargue la versión nueva: en el hub, pantalla
  Estudio, «Preparar con Claude».

### Qué cambia

- **Tras actualizar el kit, Claude sigue pudiendo dejarte tarjetas.** Al
  cambiar de versión cambiaba la ruta de la orden del estudio, y Claude
  usaba la vieja, que ya no estaba permitida. Ahora vale la de cualquier
  versión instalada.
- **Sin `python3-venv` no hace falta contraseña de administrador.** Claude
  puede crear el entorno con `uv venv` e instalar con `uv pip install`, y
  tiene la instrucción de hacerlo así en vez de pedir `sudo`.

## 0.4 — 2026-11-27

### Qué tienes que hacer

- Reiniciar el estudio para que cargue la versión nueva. Si lo instaló el
  hub, lo hace «Preparar con Claude» en su pantalla Estudio.

### Qué cambia

- **Claude ya no se frena al preparar un proyecto Python o Node.** Puede
  crear el entorno (`python3 -m venv`), instalar con `.venv/bin/pip
  install`, correr `.venv/bin/python manage.py` y sus pruebas, y `npm
  install`, `npm ci`, `npm run` y `npm test`.
- **«Permitir».** Si Claude pide una orden que no tiene permitida, el chat
  la enseña con un botón. Pulsarlo la concede, exacta y sólo en ese
  proyecto, y Claude lo intenta otra vez. Ya no pide editar
  `.claude/settings.json`. Lo peligroso no se ofrece nunca: borrar,
  `sudo`, `git`, descargar, ni órdenes encadenadas.

## 0.3 — 2026-11-27

### Qué tienes que hacer

- Reiniciar el estudio para que cargue la versión nueva. Si lo instaló el
  hub, lo hace «Preparar con Claude».

### Qué cambia

- **«Proyecto nuevo» ya funciona desde el navegador.** Daba «Origen no
  admitido»: el estudio mandaba `Referrer-Policy: no-referrer`, y con eso
  Chrome envía `Origin: null` en los formularios, también en los del propio
  estudio. Ahora es `same-origin`: dentro del estudio va el origen real, y
  fuera de él sigue sin salir nada.

## 0.2 — 2026-11-27

### Qué tienes que hacer

- Nada. Si ya lo tenías funcionando, sigue igual.

### Qué cambia

- `install.sh` encuentra Claude Code aunque sólo esté en el PATH. Antes
  buscaba con `command -v -a`, que no existe en bash: fallaba sin decir nada
  y sólo miraba tres carpetas fijas, así que en una máquina con Claude en
  otro sitio decía que no estaba.

## 0.1 — 2026-11-26

Primera versión.

### Qué tienes que hacer

- Instalar el servicio: `bash install.sh` (o arrancarlo a mano con
  `python3 herramientas/estudio.py servir`).
- Crear un proyecto desde la web del estudio («Proyecto nuevo») o añadir una
  carpeta que ya tengas («Añadir proyecto»).

### Nuevo

- **El estudio**: una web local (sólo `127.0.0.1`, puerto 8795) donde se habla
  con Claude Code, se revisan maquetas y diagramas, se elige y se aprueba. Un
  servicio para todos los proyectos; todo lo de cada uno vive en su carpeta
  `estudio/` y aguanta apagones.
- Reglas de alcance (una aplicación, un VPS, Docker Compose, nada
  distribuido sin su sí) y estándares mínimos.
- Skills: `estudio`, `iterar-en-visual`, `elegir-tecnologia` y
  `publicar-en-vps`.
- `GET /api/salud` y `GET /api/proyectos` para que el hub sepa si está vivo y
  cuántas cosas esperan, sin rutas ni conversación. Si el estudio va en otro
  puerto, el hub necesita `ESTUDIO_PUERTO` en su entorno.
- «Parar» corta el turno en marcha, y un plazo de 30 min (`ESTUDIO_PLAZO_MIN`)
  corta los que se alargan; los dos se pueden retomar.

### Qué cambia en lo que ya usabas

Nada: es la primera versión.
