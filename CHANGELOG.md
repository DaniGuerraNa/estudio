# Cambios del kit estudio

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
