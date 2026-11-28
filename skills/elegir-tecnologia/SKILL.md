---
name: elegir-tecnologia
description: Elegir con qué se construye la aplicación — dos o tres opciones a la vista con diagramas de piezas, medidores y precio, una recomendada pensada para que la mantenga quien no es desarrolladora, y la elegida apuntada con su porqué en el CLAUDE.md del proyecto. Úsala una vez por proyecto, tras aprobar la definición, o si alguien propone cambiar de tecnología.
---

<!-- Del kit estudio v0.10 — no editar aquí: se cambia en el kit. -->

# Elegir la tecnología

La tecnología **no viene fijada**: se elige por proyecto. Lo que está fijado
son las reglas (`reglas-de-alcance`): una aplicación, un servidor, Docker
Compose, nada distribuido. Dentro de eso, se elige lo que ella pueda
**entender y mantener**.

## 1. Criterios, en este orden

1. **Fácil de cuidar** — pocas piezas, una sola forma de arrancarlo,
   actualizaciones sencillas, panel de administración hecho si la app lo
   necesita (ver y corregir datos sin tocar la base).
2. **Se parece a lo suyo** — si trabaja con Python y SQL, eso pesa mucho:
   podrá leer el código y las consultas. Pregúntale qué usa si no lo sabes.
3. **Primera versión pronto** — cuánto tarda en haber algo que probar.
4. **Precio** — lo que cuesta al mes en un VPS pequeño. Casi siempre igual
   entre opciones: dilo, que no parezca que decide por dinero.
5. Que encaje con lo que se pidió: una app que se instala en el teléfono
   (PWA) es web; una tienda de apps nativa es otro mundo y se le explica
   aparte.

Nada de elegir por moda o por lo que más sale en tutoriales.

## 2. La página `tecnologia` (grupo «Decisiones»)

- Pregunta grande y una línea: «Las tres caben en un solo servidor. Cambia
  cuántas piezas hay que cuidar y cuánto se parece a lo que ya conoces.»
- `.opciones data-elige="Tecnología"` con **dos o tres** `.opcion` (una
  `recomendada`), cada una con:
  - nombre y «lenguaje · N piezas»;
  - **diagrama de piezas** en SVG: un rectángulo «TU SERVIDOR» y dentro HTTPS,
    la app y la base, unidas; si hay que compilar, una pieza más;
  - **medidores** `.barra` (`bien`/`medio`/`mal`) de «Fácil de cuidar», «Se
    parece a lo tuyo» y «Primera versión»;
  - `.precio` al mes;
  - una frase de lo que significa para ella día a día;
  - botón «Elegir X».
- Una `.tarjeta` «Lo que no te propongo, y por qué»: lo distribuido tachado,
  con su motivo en una frase («sirve con millones de usuarios y un equipo
  para cuidarlo»), y que si algún día hiciera falta se le dirá con el motivo.
- El `.responder` con «💬 Tengo una duda» (`data-falta`).

### Dónde va a vivir

En la misma página, debajo, un segundo `.opciones data-elige="Dónde vive"`
con dos `.opcion`:

- **Directo en tu VPS** (`recomendada` cuando la va a usar gente de fuera):
  un servidor pequeño suyo, con Ubuntu o Debian, donde la app corre con
  Docker Compose detrás de Caddy (HTTPS solo). Lo prepara y la publica la
  sesión de publicar del hub, con su permiso orden por orden (skill
  `publicar-en-vps`). Su precio al mes, el del VPS. En el diagrama, el mismo
  recuadro «TU SERVIDOR» con el proxy, la app y la base. Si ya tiene uno, o
  tiene varios, se elige cuál al publicar.
- **Sólo en tu computadora, por ahora**: la app de prueba del estudio; se
  publica cuando lo pida. Sin coste, y nadie de fuera la ve.

No propongas plataformas que la alojan por piezas («serverless», bases
gestionadas aparte): lo dicen las reglas de alcance. Sí puedes decir en una
línea que existen y por qué no se proponen.

Tarjeta `decide` con `--pagina tecnologia`.

Los medidores son tu juicio, no una medición: no les pongas números que
parezcan medidos («8,7/10»). Cinco barras y ya.

## 3. Cuando elige

Apunta en el `CLAUDE.md` del proyecto, sección «Tecnología elegida y por
qué»:

```
**<la elegida>** (elegida el <fecha> en el estudio).
- Por qué: <dos o tres razones, las de los medidores, dichas en llano>.
- Se miraron: <las otras>, y no, porque <una razón cada una>.
- Piezas: <app, base, proxy HTTPS>, todo en un servidor con Docker Compose.
- Dónde vive: <directo en su VPS | sólo en su computadora por ahora>.
```

Después, la base del proyecto (estructura, `compose.yaml`, primera prueba
que pasa) y vuelta a `iterar-en-visual`.

## Cambiar de tecnología después

Sólo con una razón concreta y medida, con la página otra vez (lo que cuesta
cambiar, en iteraciones) y su sí. Nunca a mitad de una iteración.
