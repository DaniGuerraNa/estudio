#!/usr/bin/env bash
# Construye y levanta una app con su código ya en app/.
#
#   bash construir.sh <app>
#
# Lo llama el gancho al publicar, y la orden `reconstruir` tras escribir su .env.
# 🔴 Sólo toca el proyecto de compose `estudio-<app>`: ni otros contenedores
# (regla dura 12 del hub), ni `down -v`, que borraría su base.
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/comun.sh"

app="${1:-}"
validar_app "$app"
d=$(carpeta_app "$app")
a="$d/app"
registro="$d/ultimo.log"
tomar_cerrojo "$d" "$app"

fallo() { mal "$*"; apuntar_estado "$d" "fallo $*"; exit 1; }

[[ -d "$a" ]] || fallo "la app aún no tiene código: publica primero"
f=$(compose_de "$a") || fallo "no hay compose.yaml en el código: sin él no se sabe cómo levantarla"
# 🔴 Un .env (o .env.ejemplo) que llega como enlace desviaría lo que root
# hace con él —el chmod de abajo, lo que escribe env.sh— a otro archivo del
# servidor (C-0549 del hub).
for e in .env .env.ejemplo; do
  [[ -L "$a/$e" ]] && fallo "$e es un enlace a otro archivo: tiene que ser un archivo de verdad (quítalo del repositorio)"
done
if [[ -f "$a/.env.ejemplo" && ! -f "$a/.env" ]]; then
  apuntar_estado "$d" "falta-env"
  mal "falta su .env: se escribe con la orden env (desde-ejemplo y generar) y después reconstruir"
  exit 2
fi
[[ -f "$a/.env" ]] && chmod 600 "$a/.env"
command -v docker >/dev/null || fallo "no hay Docker en el servidor"

# 🔴 Nada de <raíz>/<app> se ejecuta (cuarta revisión de la 0.19): limites
# se hacía con `.` como root, y un contenedor que llegara a escribirlo
# ejecutaba lo que quisiera. Se lee con su forma exacta, y lo que no la tenga
# para la construcción.
PUERTO=$(cat "$d/puerto" 2>/dev/null) || fallo "no tiene puerto: falta preparar la app"
[[ "$PUERTO" =~ ^[0-9]{4,5}$ ]] || fallo "el archivo puerto no es un número de puerto: vuelve a preparar la app"
export PUERTO
MEMORIA=256m; CPUS=0.5
if [[ -e "$d/limites" || -L "$d/limites" ]]; then
  [[ -f "$d/limites" && ! -L "$d/limites" ]] || fallo "limites no es un archivo normal: vuelve a preparar la app"
  while IFS= read -r linea || [[ -n "$linea" ]]; do
    if [[ "$linea" =~ ^MEMORIA=([0-9]{2,5}m)$ ]]; then MEMORIA=${BASH_REMATCH[1]}
    elif [[ "$linea" =~ ^CPUS=([0-9](\.[0-9]{1,2})?)$ ]]; then CPUS=${BASH_REMATCH[1]}
    elif [[ -n "$linea" ]]; then
      fallo "limites trae algo que no es MEMORIA=…m ni CPUS=…: no se usa; vuelve a preparar la app"
    fi
  done < "$d/limites"
fi
red=$(cat "$d/red-proxy" 2>/dev/null || true)
[[ -z "$red" || "$red" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$ ]] || fallo "red-proxy no es un nombre de red: vuelve a poner el sitio"
# La puerta pública que ella decidió, si la hay (puertos.sh). Si hay algo con
# ese nombre, aunque sea un enlace, se le pasa al revisor: él falla cerrado.
publicos=""
[[ -e "$d/puertos-publicos" || -L "$d/puertos-publicos" ]] && publicos="$d/puertos-publicos"

# COMPOSE_* y DOCKER_* en el .env los lee compose al revisar (COMPOSE_PROFILES
# le escondía servicios): sólo se dicen los nombres, nunca un valor.
if [[ -f "$a/.env" ]]; then
  suyas=$(grep -oE '^[[:space:]]*(export[[:space:]]+)?(COMPOSE_|DOCKER_)[A-Za-z0-9_]*' "$a/.env" | awk '{print $NF}' | tr '\n' ' ' || true)
  [[ -z "$suyas" ]] || fallo "el .env trae ${suyas% }: cambiarían cómo el servidor lee el compose; quítalas del .env y del .env.ejemplo"
fi

# 🔴 El compose resuelto lleva los valores del .env dentro: va por la tubería
# al revisor y a compose, y no se escribe en ningún archivo ni se enseña.
# Los montajes, sólo dentro de app/ (C-0549 del hub): su carpeta de arriba
# guarda el repositorio, el puerto y la puerta pública, y un contenedor que
# la montara podría cambiarlos.
# 🔴 `up` levanta EXACTAMENTE lo revisado (C-0553 del hub): el compose
# resuelto se queda en una variable y va por stdin a `up -f -`.
revisar_lo_de_ahora() {
  local existentes="" nombres=() n
  f=$(compose_de "$a") || fallo "no hay compose.yaml en el código: sin él no se sabe cómo levantarla"
  # Los volúmenes de la app que YA existen: compose usa el que hay aunque
  # el compose diga otra cosa, así que también se revisan.
  while IFS= read -r n; do
    [[ "$n" == "estudio-${app}_"* ]] && nombres+=("$n")
  done < <(docker volume ls --format '{{.Name}}' 2>>"$registro" || true)
  if (( ${#nombres[@]} )); then
    existentes=$(docker volume inspect "${nombres[@]}" 2>>"$registro") || fallo "no pude mirar sus volúmenes (docker volume inspect)"
  fi
  if ! revisado=$(docker compose -p "estudio-$app" -f "$f" config --format json 2>>"$registro"); then
    tail -n 5 "$registro" >&2
    fallo "docker compose no entiende el compose.yaml (lo de arriba dice por qué)"
  fi
  if ! limites=$(printf '%s' "$revisado" \
       | python3 "$KIT_SERVIDOR/revisar_compose.py" --carpeta "$a" --puerto "$PUERTO" --app "$app" \
           --memoria "$MEMORIA" --cpus "$CPUS" --original "$f" --certs "$d/certs" \
           ${existentes:+--volumenes <(printf '%s' "$existentes")} ${red:+--red "$red"} ${publicos:+--publicos "$publicos"}); then
    fallo "el compose no se puede levantar así (lo de arriba dice por qué)"
  fi
  printf '%s\n' "$limites" > "$d/limites.json"
}

# 🔴 Cuarta revisión de la 0.19: un contenedor del despliegue anterior
# seguía vivo mientras se construía y cambió por un enlace lo que ya estaba
# revisado. Así que: revisar → construir (sin montajes) → parar y quitar
# TODOS los contenedores de la app → revisar otra vez lo que hay ahora →
# levantar exactamente eso, sin construir. Entre la segunda revisión y `up`
# no queda nada de la app que pueda escribir.
compose_app() {
  printf '%s' "$revisado" | docker compose -p "estudio-$app" --project-directory "$a" --env-file /dev/null \
    -f - -f "$d/limites.json" "$@" >>"$registro" 2>&1
}
revisar_lo_de_ahora
# --project-directory: las rutas relativas que queden se leen desde app/.
# --env-file /dev/null: el revisado ya lleva sus valores, y el .env de app/
# no puede cambiar nada (ni las variables COMPOSE_* de compose).
#
# 🔴 Quinta revisión: un constructor PROPIO por app (BuildKit en su
# contenedor). El de siempre ve las imágenes locales del servidor (un
# `FROM estudio-otra_web` o `COPY --from=` leía la de otra app) y comparte su
# caché (`RUN --mount=type=cache` con el mismo id). Éste sólo ve los
# registros y su propia caché; al acabar se para (servidores de 1 GB).
constructor="estudio-$app"
construye=$(printf '%s' "$revisado" | python3 -c 'import json, sys
c = json.load(sys.stdin)
print("si" if any(isinstance(s, dict) and s.get("build") for s in (c.get("services") or {}).values()) else "")')
if [[ -n "$construye" ]]; then
  nota "construyendo con su constructor (puede tardar unos minutos la primera vez)…"
  if ! como=$(docker buildx inspect "$constructor" 2>/dev/null); then
    docker buildx create --name "$constructor" --driver docker-container >>"$registro" 2>&1 \
      || fallo "no pude crear su constructor (docker buildx create)"
  elif ! grep -qE '^Driver:[[:space:]]+docker-container$' <<<"$como"; then
    # Uno con ese nombre y otro driver (el `docker` de siempre) vería las
    # imágenes de las demás apps: no se usa.
    fallo "ya hay un constructor «$constructor» que no es sólo suyo: quítalo a mano (docker buildx rm $constructor)"
  fi
  compose_app build --builder "$constructor"; hecho=$?
  docker buildx stop "$constructor" >>"$registro" 2>&1 || nota "su constructor no se paró solo (docker buildx stop $constructor)"
  if (( hecho != 0 )); then
    tail -n 25 "$registro" >&2
    fallo "no se pudo construir: lo de arriba es lo último que dijo Docker"
  fi
fi
# 🔴 Lo que no se construye, del registro, ANTES de parar nada: una etiqueta
# local (`postgres:16`) pudo ponerla otra app antes de esta versión, y un
# registro caído no deja la app parada. Después, `up --pull never`.
if ! compose_app pull --ignore-buildable; then
  tail -n 10 "$registro" >&2
  fallo "no se pudo bajar del registro alguna imagen (sólo se usan las de un registro, o las que se construyen)"
fi
# De uno en uno y por id, sólo los de su proyecto (regla dura 12 del hub);
# parar (con su tiempo para cerrar bien) y quitar, nunca `down -v`.
de_la_app="label=com.docker.compose.project=estudio-$app"
ids=$(docker ps -aq --filter "$de_la_app" 2>>"$registro") || fallo "no pude ver sus contenedores"
for id in $ids; do
  [[ "$id" =~ ^[0-9a-f]{6,64}$ ]] || fallo "docker devolvió un id raro ($id)"
  { docker stop "$id" && docker rm "$id"; } >>"$registro" 2>&1 || fallo "no pude parar y quitar su contenedor $id"
done
[[ -z "$(docker ps -aq --filter "$de_la_app" 2>/dev/null)" ]] || fallo "le queda algún contenedor vivo: no se levanta"
revisar_lo_de_ahora
if [[ -n "$publicos" ]]; then
  # Ya revisada por revisar_compose.py: una línea «servicio N/tcp».
  read -r pub_servicio pub_puerto < "$publicos"
  bien "compose revisado: memoria $MEMORIA y CPU $CPUS por servicio, puerto $PUERTO sólo en 127.0.0.1; y «$pub_servicio» abierto a internet en $pub_puerto (128m, 0.25 CPU, sólo lectura y sin permisos)"
else
  bien "compose revisado: memoria $MEMORIA y CPU $CPUS por servicio, puerto $PUERTO sólo en 127.0.0.1"
fi
nota "levantando…"
if ! compose_app up -d --no-build --pull never --remove-orphans; then
  tail -n 25 "$registro" >&2
  fallo "no se pudo levantar: lo de arriba es lo último que dijo Docker"
fi
bien "contenedores de estudio-$app en marcha"

# 🔴 Levantar no es funcionar: se le pregunta a la app (regla dura 17 del hub).
espera=${ESTUDIO_ESPERA:-60}
if python3 - "$PUERTO" "$espera" <<'SONDA'
import sys, time, urllib.request, urllib.error
puerto, espera = sys.argv[1], float(sys.argv[2])
fin = time.time() + espera
while True:
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{puerto}/", timeout=3)
        sys.exit(0)
    except urllib.error.HTTPError:
        sys.exit(0)          # contesta, aunque sea con un error suyo
    except OSError:
        if time.time() >= fin:
            sys.exit(1)
        time.sleep(2)
SONDA
then
  bien "la app contesta en 127.0.0.1:$PUERTO"
  apuntar_estado "$d" "publicada"
else
  fallo "la app no contesta en 127.0.0.1:$PUERTO tras ${espera}s (mira: estado $app)"
fi
