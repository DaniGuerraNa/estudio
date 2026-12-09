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

PUERTO=$(cat "$d/puerto" 2>/dev/null) || fallo "no tiene puerto: falta preparar la app"
export PUERTO
MEMORIA=256m; CPUS=0.5
# shellcheck disable=SC1091
[[ -f "$d/limites" ]] && . "$d/limites"
red=$(cat "$d/red-proxy" 2>/dev/null || true)
# La puerta pública que ella decidió, si la hay (puertos.sh). Si hay algo con
# ese nombre, aunque sea un enlace, se le pasa al revisor: él falla cerrado.
publicos=""
[[ -e "$d/puertos-publicos" || -L "$d/puertos-publicos" ]] && publicos="$d/puertos-publicos"

# 🔴 El compose resuelto lleva los valores del .env dentro: va por la tubería
# al revisor y no se escribe en ningún archivo ni se enseña.
# Los montajes, sólo dentro de app/ (C-0549 del hub): su carpeta de arriba
# guarda el repositorio, el puerto y la puerta pública, y un contenedor que
# la montara podría cambiarlos.
# 🔴 `up` levanta EXACTAMENTE lo revisado (C-0553 del hub): el compose
# resuelto se queda en una variable y va por stdin al revisor y después a
# `up -f -`. Si no, `up` volvía a leer compose.yaml y .env, y lo que
# cambiara entre medias se levantaba sin revisar. Nunca en un archivo: lleva
# los valores del .env dentro.
if ! revisado=$(docker compose -p "estudio-$app" -f "$f" config --format json 2>>"$registro"); then
  tail -n 5 "$registro" >&2
  fallo "docker compose no entiende el compose.yaml (lo de arriba dice por qué)"
fi
if ! limites=$(printf '%s' "$revisado" \
     | python3 "$KIT_SERVIDOR/revisar_compose.py" --carpeta "$a" --puerto "$PUERTO" --app "$app" \
         --memoria "$MEMORIA" --cpus "$CPUS" --original "$f" --certs "$d/certs" ${red:+--red "$red"} ${publicos:+--publicos "$publicos"}); then
  fallo "el compose no se puede levantar así (lo de arriba dice por qué)"
fi
printf '%s\n' "$limites" > "$d/limites.json"
if [[ -n "$publicos" ]]; then
  # Ya revisada por revisar_compose.py: una línea «servicio N/tcp».
  read -r pub_servicio pub_puerto < "$publicos"
  bien "compose revisado: memoria $MEMORIA y CPU $CPUS por servicio, puerto $PUERTO sólo en 127.0.0.1; y «$pub_servicio» abierto a internet en $pub_puerto (128m, 0.25 CPU, sólo lectura y sin permisos)"
else
  bien "compose revisado: memoria $MEMORIA y CPU $CPUS por servicio, puerto $PUERTO sólo en 127.0.0.1"
fi

nota "construyendo y levantando (puede tardar unos minutos la primera vez)…"
# --project-directory: las rutas relativas que queden se leen desde app/.
# --env-file /dev/null: el revisado ya lleva sus valores, y el .env de app/
# no puede cambiar nada (ni las variables COMPOSE_* de compose).
if ! printf '%s' "$revisado" | docker compose -p "estudio-$app" --project-directory "$a" --env-file /dev/null \
     -f - -f "$d/limites.json" up -d --build --remove-orphans >>"$registro" 2>&1; then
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
