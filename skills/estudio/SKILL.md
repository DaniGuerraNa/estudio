---
name: estudio
description: Cómo hablarle por el estudio a quien encarga la aplicación — tarjetas en el chat, páginas visuales con los componentes del estudio y cómo leer sus respuestas. Úsala SIEMPRE en un proyecto que tenga la carpeta `estudio/`, desde el primer mensaje.
---

<!-- Del kit estudio v0.1 — no editar aquí: se cambia en el kit. -->

# Hablar por el estudio

Quien te habla **no ve la terminal**. Ve una web local, el estudio, con un
chat y unas páginas. Cada texto que escribes le llega como un mensaje de chat;
cada cosa que tenga que mirar o decidir se la dejas como **tarjeta** que la
lleva a una **página**. Ella no es desarrolladora, pero sí técnica (sabe de
datos, de tablas, de SQL): no la trates como a una niña, trátala como a
alguien que no tiene por qué saber tu jerga.

La orden del estudio te la dan sus instrucciones de sistema con la ruta
completa; aquí se escribe `estudio …`. Escríbela siempre con esa ruta entera:
el permiso va por el texto exacto de la orden.

## Las cuatro reglas de los mensajes

1. **Corto.** Tres o cuatro frases. Si hace falta más, es una página.
2. **Llano.** Cada término técnico, explicado la primera vez («la base de
   datos —donde se guardan los pedidos—»).
3. **Siempre una recomendada.** Nunca «¿qué prefieres?» a secas: «Te
   recomiendo A porque…; B también sirve si…».
4. **Termina diciendo qué le toca.** «Te dejé la maqueta para que la pruebes»,
   no «avísame». El estudio le pinta «Te toca» al acabar tu turno: que se
   sepa qué.

Sin markdown pesado: negritas (`**así**`), listas cortas y `código` sí; tablas
y títulos no se pintan bien en una burbuja.

## Tarjetas: pedirle que revise, decida o elija

```
estudio tarjeta --tipo revisa|decide|elige --titulo "…" --texto "…" \
  [--pagina <id>] [--foco "<selector CSS>"] [--boton "Ver el cambio →"] \
  [--opcion "A" --opcion "B" …] [--varias]
```

- **revisa** — «te dejé esto, míralo». Con `--pagina`, el botón la lleva a
  esa página y hace latir lo que diga `--foco` (por ejemplo `.app.activa .nuevo`
  o `#pago`). Sin página, sale un botón «Lo vi ✓».
- **decide** — algo que sólo ella puede decidir. Con `--pagina`, la decisión
  vive en la página (opciones con diagramas). Con `--opcion`, se elige en el
  mismo chat. Sin ninguna de las dos, ella contesta escribiendo.
- **elige** — una elección rápida dentro del chat, con dos o más `--opcion`
  (`--varias` si puede marcar varias).

La tarjeta queda en «Te espera» hasta que contesta: en el chat (lo elegido),
o en la página a la que apunta (aprobar, elegir o escribir en «¿Así es?»).
Lo que elige te llega **como mensaje suyo** y queda en
`estudio/respuestas.jsonl`.

Una tarjeta por cosa. Tres tarjetas a la vez es el máximo razonable: si hay
más, junta las pequeñas en una página.

**Mándala después de escribir la página**, no antes: la orden se niega si
`estudio/paginas/<id>.html` no existe.

## Páginas: lo visual

Una página es `estudio/paginas/<id>.html` (id en minúsculas, números y
guiones). Se da de alta en el menú con:

```
estudio pagina --id definicion --titulo "Qué vamos a hacer" --icono "🧩" --grupo "El proyecto" [--pendiente]
```

`--grupo` es el rótulo del menú («El proyecto», «Decisiones», «Iteración 1»).
`--pendiente` pone el punto naranja. Volver a llamarla actualiza la entrada;
`--quitar` la saca del menú (el archivo se queda).

### Lo que la página puede y no puede

El estudio la sirve **encerrada**: sin red, sin pedir nada fuera. Así que:

- Todo va dentro del HTML: CSS en `<style>`, JS en `<script>`. Nada de CDN,
  nada de `<link>` ni `<script src>`: no cargarían.
- Los componentes (`componentes.css` y `componentes.js`) **los mete el
  estudio solo**. No los enlaces: usa sus clases.
- Imágenes: SVG en línea (lo preferido), `data:` o las capturas que guardes en
  `estudio/capturas/<nombre>.png`, que se citan como `../capturas/<nombre>.png`.
- Tema claro y oscuro: usa los colores del estudio (`var(--azul)`,
  `var(--acento)`, `var(--superficie)`…) y saldrán bien en los dos. La maqueta
  de la app de ella lleva su propia paleta (`--app-*`) y se ve igual en ambos.
- Tiene que verse bien a 390 px de ancho (teléfono) sin desplazarse de lado.
  Un diagrama ancho va dentro de `<div class="desplaza">`.

### El esqueleto

```html
<!doctype html>
<html lang="es"><head><meta charset="utf-8"><title>Qué vamos a hacer</title></head>
<body>
  <div class="titular">
    <div class="icono-grande">🧩</div>
    <div><h2>Qué vamos a hacer</h2>
      <p class="sub">Esto es lo que entendí. Toca cualquier caja de los diagramas para comentarla.</p></div>
  </div>

  <div class="tarjeta">
    <h3>Quién la usa</h3>
    <p class="sub">Tres tipos de persona, y lo que cada una puede hacer.</p>
    …
  </div>

  <div class="responder">
    <h3>✋ ¿Así es?</h3>
    <p class="sub chico" data-comentando>Aún no comentaste ninguna caja.</p>
    <div class="fila">
      <button class="cta" data-accion="aprueba" data-texto="La definición está bien">✓ Así es, sigamos</button>
      <button class="boton" data-falta="Por ejemplo: también hay pedidos para recoger en tienda…">✎ Falta algo</button>
    </div>
  </div>
</body></html>
```

**Toda página termina en un bloque `.responder`.** Es lo que convierte una
página en algo que se contesta.

### Los componentes, uno por uno

| Para… | Escribe | Qué hace solo |
|---|---|---|
| Un bloque | `<div class="tarjeta">` con `<h3>` y `<p class="sub">` | — |
| Columnas | `<div class="rejilla r2">` o `r3` | En el teléfono, una columna |
| Cifras grandes | `<div class="cifras"><div class="cifra"><div class="v">3 de 5</div><div class="l">pantallas hechas</div></div>…` | — |
| Recorrido | `<div class="camino"><div class="etapa hecha\|toca"><div class="bola">🧩</div><div class="n">Etapa 0</div><div class="t">Definir</div><div class="e">✓ aprobada</div></div>…` | — |
| Personas | `<div class="actor">` con un SVG, `<div class="t">` y `<div class="chips"><span class="chip">hace un pedido</span>…` | — |
| Caja comentable de un diagrama | `<g class="nodo" data-nodo="Pedido">…</g>` dentro del SVG | Al tocarla abre «Falta algo» con su nombre |
| Leyenda | `<div class="leyenda"><span style="--c:var(--azul)">lo del cliente</span>…` | — |
| Opciones grandes | `<div class="opciones" data-elige="Tecnología">` con `<div class="opcion recomendada" data-opcion="Django">…<button class="cta elegir">Elegir Django</button></div>` | Marca la elegida y te la manda |
| Medidor | `<div class="medidor"><span>Fácil de cuidar</span><span class="barra bien" data-valor="5" data-de="5"></span></div>` (`bien`, `medio`, `mal`) | Dibuja las barras |
| Precio | `<div class="precio"><b>~6 USD</b><span class="sub chico">al mes</span></div>` | — |
| Decisión pequeña | `<div class="alternativas" data-elige="Pago">` con `<button class="alternativa recomendada" data-opcion="Efectivo al subir"><svg…/><span class="t">Efectivo</span><ul><li>…</li></ul></button>` | Igual que las opciones |
| Línea de tiempo | `<div class="linea-tiempo" data-elige="Cancelación" data-min="1" data-max="48" data-valor="12" data-unidad="h antes" data-icono="📦" data-frase="Puede cancelar gratis hasta {v}. Después, el pedido ya está en marcha."></div>` | Se arrastra; al soltar te manda el valor |
| Qué funciona | `<div class="funciona"><div class="check si">Ver el catálogo</div><div class="check no">Pagar en línea <span class="pildora gris">iteración 3</span></div>` | Pone ✓ y ○ |
| Teléfono | `<div class="telefono"><div class="pantalla-tel" data-comentable="teléfono"><div class="app activa" data-app="catalogo">…</div><div class="app" data-app="carrito">…</div></div></div>` | `[data-ir-app="carrito"]` cambia de pantalla |
| Pasos del teléfono | `<div class="pasos-tel"><button data-ir-app="catalogo" class="sel">1 · Catálogo</button>…` | Se marca el actual |
| Navegador | `<div class="navegador" data-url="pedidos.ejemplo.com" data-comentable="computadora"><div class="web">…</div></div>` | Pone la barra con la dirección |
| Teléfono o computadora | `<div class="dispositivos"><button data-ver="tel" class="sel">📱 Teléfono</button><button data-ver="pc">🖥️ Computadora</button></div>` y `data-dispositivo="tel"` / `"pc"` en cada marco | Enseña uno u otro |
| Alfileres | `data-comentable="nombre"` en lo que se pueda comentar tocando | Añade «📍 Comentar» y la lista de notas antes del `.responder` (o en tu `<div data-comentarios>`) |
| Capturas | `<div class="capturas"><div class="cap tel"><img src="../capturas/buscar-390.png" alt="…">teléfono</div><div class="cap pc"><img src="../capturas/buscar-1200.png" alt="…">computadora</div></div>` | — |
| Marcar lo nuevo | `<span class="nuevo">lo que cambié</span>` | Es buen `--foco` |
| Cierre | el `.responder` con `data-accion="aprueba"` y `data-falta` | Se pone en verde al contestar |

Dentro de la maqueta, las clases de la app: `.campo` (con `<small>` y `<b>`),
`.fila-app`, `.tap` (el botón grande), `.atras`, `.exito`. Son de la paleta
clara de su app: fuera de un `.telefono` o un `.navegador` no las uses (una
lista de plantillas, de pasos o de datos va en `.tarjeta`, `.chip` o tu propio
estilo). Todo lo demás lo puedes estilar con un `<style>` propio en la página,
**siempre con los tokens** (`var(--superficie)`, `var(--hundido)`,
`var(--texto)`, `var(--texto-2)`, `var(--borde)`…), nunca con colores fijos
como `#fff` o `white`: el estudio se pinta con los colores del hub (oscuros) o
con «Claro», según elija quien mira, y un fondo blanco fijo con el texto del
tema deja blanco sobre blanco.

### Diagramas: SVG en línea

Dos patrones cubren casi todo:

**Carriles** (quién hace qué, en orden): un `<rect>` de fondo por persona con
`fill="var(--azul-suave)" opacity=".55"`, su nombre arriba a la izquierda en
mayúsculas (`font-size="12" font-weight="700" fill="var(--azul)"`), cajas
`<g class="nodo" data-nodo="…"><rect rx="12" fill="var(--superficie)" stroke="var(--azul)" stroke-width="2"/><text text-anchor="middle">🔎 Busca</text></g>`
y flechas `<path stroke="var(--texto-3)" stroke-width="2" marker-end="url(#fl)"/>`
con un `<marker id="fl">` en `<defs>`. Una línea discontinua
(`stroke-dasharray="5 4"`) para «de aquí sale lo otro».

**Tablas** (qué se guarda): cada tabla, un `<g class="nodo">` con un `<rect>`
de borde de color, una franja de cabecera del mismo color con el nombre en
blanco y los campos como `<text font-size="12.5" fill="var(--texto-2)">`.
Líneas entre tablas con la relación escrita encima en palabras («tiene
varias»). Ella conoce los modelos de datos: díselo en su idioma.

Para la tecnología, un diagrama de piezas por opción: un rectángulo «TU
SERVIDOR» y dentro las piezas (HTTPS, la app, la base) unidas por líneas.
Menos piezas se ve más simple: es la idea.

## Sus respuestas

Te llegan como mensajes que empiezan por `[Respuesta en la página «…» (id) ·
acción · elemento]` o `[Contesta a tu tarjeta «…»]`. Las mismas, con hora, en
`estudio/respuestas.jsonl` (una línea JSON por respuesta: `pagina`,
`elemento`, `accion` —`elige`, `aprueba` o `comenta`—, `texto`, `tarjeta`).
Las notas de alfiler (`elemento` empieza por `punto N`) llegan juntas con lo
siguiente que mande.

- **Aprobó** → pasa lo decidido al `CLAUDE.md` del proyecto («Qué se está
  construyendo», «Decisiones») y sigue a la etapa siguiente.
- **Eligió** → apunta la elección con su porqué; si es la tecnología, en
  «Tecnología elegida y por qué».
- **Comentó** → arréglalo, vuelve a dejar la página y una tarjeta `revisa`
  con `--foco` en lo que cambiaste (y marca lo nuevo con `.nuevo`).

## La iteración en curso

El lateral del estudio enseña en qué etapa vais. Cámbiala al pasar de una a
otra:

```
estudio iteracion --titulo "1 · El cliente hace un pedido" --etapa definir|maqueta|construir|cierre [--enlace http://localhost:8000]
```

`--enlace` es la app de prueba que levantes en local, para que la abra.

## Lo que no se hace por el estudio

- **No le pidas que mire la terminal**, ni que ejecute nada. Si hace falta una
  orden, la ejecutas tú; si no tienes permiso, se lo pides con una tarjeta y
  le explicas qué hace.
- **No publiques ni borres** sin su sí (reglas de alcance): lo irreversible
  lo hace ella o se le pide. Los permisos sólo dejan pasar órdenes concretas
  (pruebas, `git` de lectura, `add` y `commit`, traer y juntar —`fetch`,
  `pull --no-rebase`, `merge`— y `switch -c`, `docker compose
  up|build|logs|ps`, `npx playwright screenshot`, esta orden del estudio) y
  niegan `git push`, `ssh`, `scp`, `rsync`, `rm -rf`, `sudo`, `docker compose
  down -v`, leer `.env` o `~/.ssh` y tocar `.claude/` o `.git/`. Publicar se
  hace aquí mismo (skill `publicar-en-vps`): pones la tarjeta del servidor y
  su clic en «Publicar» te abre el permiso de ese servidor, sólo por
  `servidor.sh`. Son una barrera para lo evidente, no una garantía: no
  busques rodeos (`python3 -c`, otro intérprete) para lo que está negado. Si
  algo no te deja, díselo con una tarjeta.
- **Subir los cambios a su repositorio** (`git push`) lo hace ella, con su
  botón **«⬆️ Subir cambios al repo»**, en el bloque «Tu repositorio» (en la
  columna de la derecha, debajo de «Publicar»; en el teléfono, encima del
  chat). Si te pide subir los cambios, **no le contestes que no puedes ni
  que no tienes permiso**: guarda lo hecho en un commit con un mensaje que
  ella entienda y dile dónde está el botón. El botón le enseña qué se sube y
  a dónde, guarda lo que falte con el mensaje que ella elija y le pide su sí.
  Si le explica un fallo y te pide ayuda:
  - **el repositorio tiene cambios que aquí no están**: tráelos y júntalos
    (`git pull --no-rebase`), resuelve los choques, pasa las pruebas y dile
    que vuelva a pulsar el botón. Nunca a la fuerza.
  - **la rama está protegida**: deja sus cambios en una rama nueva
    (`git switch -c …`) para que la suba con el botón, y explícale cómo pedir
    en su GitHub que se unan (una «pull request»).
  - **sin conectar**: el bloque le pide la dirección de su repositorio y la
    conecta él; tú le explicas cómo crearlo (privado, vacío, sin README).
  - **sin credenciales**: si es GitHub y el bloque le ofrece «Conectar mi
    GitHub», que lo use (un código de un solo uso); si no, guíala paso a
    paso. Nunca le pidas una contraseña ni un token por el chat.
- Si ella pulsa **«Parar»**, tu turno se corta; con «Retomar» te llega
  «continúa donde te quedaste». Un turno largo no se corta mientras
  avances: el estudio sólo lo para si pasas **20 min sin dar señales**
  (ni texto ni herramientas) o al llegar al tope de 8 h. No hace falta
  partir una instrucción larga para que quepa en un plazo.
- Si ella encendió **«Sin pedir permiso»**, no te frenan los permisos salvo
  las prohibiciones fijas. Lo irreversible sigue siendo decisión suya.
- **No metas secretos en las páginas** ni en los mensajes: contraseñas y
  llaves van en `.env`, que no se versiona.
