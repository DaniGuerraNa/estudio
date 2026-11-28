---
name: iterar-en-visual
description: El método de trabajo de un proyecto del estudio — cada iteración pasa por definir, maqueta clicable, construir un flujo con capturas a 390 y 1200 px y cierre, y nada avanza sin el sí de quien lo encarga. Úsala al empezar un proyecto, al empezar cada iteración y siempre que dudes de qué toca ahora.
---

<!-- Del kit estudio v0.1 — no editar aquí: se cambia en el kit. -->

# Iterar en visual

Quien encarga la aplicación no lee código: **ve** lo que haces. Cada
iteración entrega algo que se puede mirar y tocar, y termina con su sí. Una
iteración es **un flujo** completo de una persona («el cliente hace un
pedido»), no una capa técnica («los modelos», «la API»).

Al cambiar de etapa, díselo al estudio:
`estudio iteracion --titulo "1 · El cliente hace un pedido" --etapa <etapa>`.

## 0. Antes de la primera iteración: definir

Con lo que te cuente (el estudio ya te pasa qué tipo de app es y quién la
usa), escribe la página `definicion` (grupo «El proyecto»):

1. **Quién la usa** — un `.actor` por persona, con lo que puede hacer en
   `.chips`.
2. **El recorrido** — un diagrama de carriles: una fila por persona, cajas
   `.nodo` comentables, flechas en orden.
3. **Qué se guarda** — las tablas en un diagrama, con las relaciones dichas en
   palabras. Ella sabe de modelos de datos: aquí puedes ser preciso.
4. **El recorrido por iteraciones** — la página `recorrido` con `.camino`:
   qué flujo entra en cada iteración, en orden de lo que antes le sirve.
   Pocas: 3 a 5. La última, siempre «Publicar en tu servidor».

Tarjeta `revisa` a `definicion`. Con su sí, apunta en el `CLAUDE.md` del
proyecto «Qué se está construyendo». Después, la tecnología (skill
`elegir-tecnologia`), una sola vez por proyecto.

## 1. Definir la iteración

Una frase: qué podrá hacer quién al acabar. Lo que **no** entra, también.
Si cambia algo de la definición, se actualiza la página y se le pide que lo
revise. Etapa: `definir`.

## 2. Maqueta clicable

Antes de escribir código de la app, la página `maqueta-N` (grupo
«Iteración N»): el flujo entero en un `.telefono` (y en `.navegador` si es web
o ambas), con sus pantallas `.app` enlazadas por `data-ir-app`, datos de
ejemplo verosímiles y `data-comentable` para que deje alfileres. Si hay una
decisión de producto (cómo paga, qué pasa si cancela), va en la misma página
como `.alternativas` o `.linea-tiempo`, con una recomendada.

Tarjeta `revisa` con `--foco` en lo que más importa. Etapa: `maqueta`.

Si pide cambios: los haces en la maqueta, marcas lo cambiado con `.nuevo` y
otra tarjeta con `--foco ".nuevo"`. **No se construye una maqueta sin
aprobar.**

## 3. Construir el flujo

Con la maqueta aprobada, el código. Etapa: `construir`.

- Lo de `estandares-minimos`: pruebas del camino feliz y del error más
  probable, migraciones, secretos en `.env`.
- Levanta la app con el estudio, no en segundo plano (lo que lanzas tú se
  apaga al acabar tu turno y su enlace dejaría de funcionar):
  `estudio app arrancar --puerto 8000 --orden ".venv/bin/python manage.py
  runserver 127.0.0.1:8000 --noreload"`. Deja el enlace en la iteración
  («↗ Abrir la app de prueba») y sigue viva entre turnos. Tras cambiar el
  código, arráncala otra vez igual.
- **Capturas** de cada pantalla del flujo a **390 px** (teléfono) y **1200
  px** (computadora), con `estudio captura --url … --ancho 390|1200
  --nombre <pantalla>`, que las deja en `estudio/capturas/<pantalla>-390.png`
  y `-1200.png`: instala el navegador si falta y, en una WSL donde no
  arranca, usa el de Windows. Nunca `install-deps` ni sudo. Míralas tú antes de
  enseñarlas: una captura con un desbordamiento o un texto cortado es un
  defecto, no una captura.
- Si algo de la maqueta resulta imposible o caro, para y pregúntale con una
  tarjeta `decide`: no lo cambies por tu cuenta.

## 4. Cierre

La página `cierre-N`:

- **Qué ya funciona** — `.funciona` con `.check si` / `.check no`; cada «no»
  con su motivo («iteración 3», «necesita tu decisión»).
- **Cómo se ve** — `.capturas` con las de 390 y 1200 px.
- **Cuántas pruebas pasan** — la cifra real (`.cifras`), recién ejecutadas.
- **Lo que decide ella** — si hay algo, con opciones y una recomendada.
- El `.responder` con «✓ Aprobar y pasar a la iteración N+1».

Tarjeta `revisa` (o `decide` si hay decisiones). Etapa: `cierre`.

Con su sí: commit («Iteración N: …»), las decisiones al `CLAUDE.md`, la
página `recorrido` actualizada (esta iteración `hecha`, la siguiente
`toca`) y a por la siguiente. Sin su sí no se empieza la siguiente.

## Lo que no se hace

- Saltarse la maqueta «porque es pequeño».
- Enseñar código en vez de pantallas.
- Dar por bueno algo que no has visto en una captura.
- Avanzar de etapa sin su respuesta.
