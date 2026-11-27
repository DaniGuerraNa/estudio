# Cambios del kit estudio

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
  cuántas cosas esperan, sin rutas ni conversación.

### Qué cambia en lo que ya usabas

Nada: es la primera versión.
