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

fallo() { mal "$*"; apuntar_estado "$d" "fallo $*"; exit 1; }

[[ -d "$a" ]] || fallo "la app aún no tiene código: publica primero"
f=$(compose_de "$a") || fallo "no hay compose.yaml en el código: sin él no se sabe cómo levantarla"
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

# 🔴 El compose resuelto lleva los valores del .env dentro: va por la tubería
# al revisor y no se escribe en ningún archivo ni se enseña.
if ! limites=$(docker compose -p "estudio-$app" -f "$f" config --format json 2>>"$registro" \
     | python3 "$KIT_SERVIDOR/revisar_compose.py" --carpeta "$d" --puerto "$PUERTO" --app "$app" \
         --memoria "$MEMORIA" --cpus "$CPUS" ${red:+--red "$red"}); then
  fallo "el compose no se puede levantar así (lo de arriba dice por qué)"
fi
printf '%s\n' "$limites" > "$d/limites.json"
bien "compose revisado: memoria $MEMORIA y CPU $CPUS por servicio, puerto $PUERTO sólo en 127.0.0.1"

nota "construyendo y levantando (puede tardar unos minutos la primera vez)…"
if ! docker compose -p "estudio-$app" -f "$f" -f "$d/limites.json" up -d --build --remove-orphans \
     >>"$registro" 2>&1; then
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
