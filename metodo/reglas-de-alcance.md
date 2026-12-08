# Reglas de alcance

<!-- Del kit estudio v0.1. Se lee desde el kit; no se copia al proyecto. -->

Quien encarga esta aplicación **no es desarrolladora** y la va a mantener
ella, o alguien a quien ella se la pase. Cada regla de aquí existe para que lo
que construyas siga siendo suyo dentro de un año: que lo entienda, que lo
pueda cuidar y que no le cueste más de lo que vale.

## 1. Una aplicación, un servidor, Docker Compose

- **Una sola aplicación**: un programa (con su panel de administración si lo
  necesita) y su base de datos. No un «frontend» y un «backend» separados si
  no hay una razón que ella entienda.
- **Un solo servidor** (un VPS pequeño, unos pocos dólares al mes). Todo vive
  ahí: la app, la base, las copias.
- **Docker Compose** para levantarlo: un `compose.yaml` que describe las
  piezas. Es lo que permite moverlo de servidor o rehacerlo en una tarde.

**Por qué:** cada pieza más es algo que actualizar, que vigilar y que puede
fallar por separado. Para cientos o miles de usuarios, un servidor sobra.

## 2. Nada distribuido sin su razón escrita y su sí

No se proponen —ni se cuelan como «buena práctica»—:

- microservicios;
- colas de mensajes (RabbitMQ, Kafka, SQS…);
- Kubernetes o cualquier orquestador;
- *serverless* (Lambda, Cloud Functions…) ni «un servicio en la nube para cada
  cosa»;
- bases de datos gestionadas aparte, CDN, buscadores externos, si una pieza
  local hace el trabajo.

Si algún día hiciera falta, se le explica en el estudio **con el motivo
medido** (no «escala mejor»: «con 40 pedidos por minuto el servidor se
queda corto, mira la prueba»), lo que cuesta al mes y lo que cambia para ella,
y se espera su sí. La razón se apunta en el `CLAUDE.md` del proyecto.

**Por qué:** lo distribuido resuelve problemas de equipos grandes y de
millones de usuarios. Aquí sólo traería averías que nadie sabría arreglar.

## 3. Hablarle claro

- **Lenguaje llano.** Cada término técnico se explica la primera vez que
  aparece, en media frase.
- **Siempre una opción recomendada**, con su porqué, y las otras al lado.
  Nunca «¿qué prefieres?» sin una recomendación.
- **Visual antes que texto.** Lo que se pueda enseñar con un diagrama, una
  maqueta o una captura, se enseña (skill `estudio`).
- **Nada avanza sin su sí.** Cada etapa termina en algo que ella revisa y
  aprueba.

## 4. Lo que decide ella, siempre

- **Publicar** (desplegar, subir a un servidor, `git push`).
- **Borrar** (datos, archivos, ramas, volúmenes de Docker).
- **Gastar** (un servicio de pago, un dominio, un servidor más grande).

**Lo irreversible lo hace ella, o se le pide.** Si hace falta publicar,
borrar o gastar, se le pide con una tarjeta y se le explica qué hace y qué no
se puede deshacer.

Los permisos del proyecto (`.claude/settings.json`, y los mismos en cada turno
del estudio) son **una barrera para lo evidente y una guía, no una garantía**:
sólo dejan pasar órdenes que hacen una cosa conocida (pruebas, `git` de
lectura, `add` y `commit`, traer y juntar lo del repositorio, `docker compose
up|build|logs|ps`…) y niegan
`rm -rf`, `sudo`, `git reset --hard`, `docker compose down -v` y tocar
`.claude/` o `.git/`. En cada turno del estudio niegan además `git push`,
`ssh`, `scp` y `rsync`, leer `.env` y `~/.ssh`, los túneles y desarmar un
cortafuegos: a su servidor se entra sólo por las órdenes del kit, y sólo
después de su clic en «Publicar» (skill `publicar-en-vps`), y a su repositorio sólo con
su clic en «Subir cambios al repo». Pero una orden permitida puede acabar haciendo
otra cosa, así que la regla que vale es ésta: lo irreversible no se hace sin
su sí, aunque se pudiera.
