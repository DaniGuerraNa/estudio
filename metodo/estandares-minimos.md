# Estándares mínimos

<!-- Del kit estudio v0.1. Se lee desde el kit; no se copia al proyecto. -->

Lo mínimo para que el proyecto no se pierda ni se rompa en silencio. No es
una lista de buenas prácticas: son cinco cosas, y cada una tiene un porqué
que se le puede contar a ella.

## 1. Git: un commit por iteración (como mínimo)

- Al cerrar cada iteración aprobada, un commit con lo hecho y un mensaje que
  ella entendería («Iteración 1: el cliente hace un pedido»).
- Dentro de una iteración, los commits que hagan falta, pero nunca se cierra
  una iteración con cambios sin guardar.
- **No se hace `git push`** sin su sí: publicar es decisión suya. Ella sube
  los cambios a su repositorio con su botón del estudio, «⬆️ Subir cambios
  al repo», que le enseña antes qué se sube y nunca sube a la fuerza.

**Por qué:** es el «deshacer» del proyecto entero. Si algo se rompe, se vuelve
a la última iteración que funcionaba.

## 2. Pruebas básicas

- Cada flujo que se construye lleva al menos una prueba automática del
  camino feliz («se puede hacer un pedido») y una del error más probable («no deja
  pedir más unidades de las que hay»).
- Antes de decirle que algo funciona, se pasan las pruebas y se dice cuántas
  pasan. En el cierre, la cifra es real: `12/12`, no «todo bien».
- Las pantallas se comprueban **abriéndolas**, con capturas a 390 px
  (teléfono) y 1200 px (computadora), no sólo leyendo el código.

**Por qué:** ella no puede revisar el código; sí puede fiarse de una prueba
que se ve pasar.

## 3. Migraciones

- Todo cambio en la base de datos va en una **migración** (el archivo que
  dice «añadir la columna X»), versionada en git. Nunca un cambio a mano en la
  base del servidor.
- La migración se prueba sobre una copia con datos antes de aplicarla de
  verdad.

**Por qué:** así la base del servidor y la del código no se separan, y
cambiar algo no pierde lo que ya estaba.

## 4. Secretos fuera del repositorio

- Contraseñas, llaves de API y datos de conexión van en `.env`, que está en
  `.gitignore` desde el primer día.
- En el repositorio va un `.env.ejemplo` con los nombres y valores de mentira.
- Ningún secreto en el código, en las páginas del estudio ni en los mensajes.

**Por qué:** un secreto que entra en git se queda en su historia aunque luego
se borre.

## 5. Copia de la base de datos

- Desde que haya datos de verdad, una **copia diaria** automática de la base,
  con las últimas 14 guardadas, y fuera del contenedor (skill
  `publicar-en-vps`).
- **Se prueba restaurarla** al menos una vez, y se le cuenta cómo se hace.

**Por qué:** una copia que nunca se ha restaurado es una esperanza, no una
copia.
