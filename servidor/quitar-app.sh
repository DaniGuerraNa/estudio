#!/usr/bin/env bash
# «Quitar del servidor»: para la app y la saca del proxy.
#
#   bash quitar-app.sh <app>                 para sus contenedores; código, .env y datos se quedan
#   bash quitar-app.sh <app> --borrar-datos  además, copia y borra su carpeta y sus volúmenes
#
# 🔴 Sin `--borrar-datos` se puede volver a publicar tal cual. Con él no hay
# vuelta atrás salvo la copia que deja en /srv/estudio/_respaldos/ (los
# volúmenes de Docker no entran en esa copia: se dice).
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/comun.sh"

app="${1:-}"; borrar="${2:-}"
validar_app "$app"
[[ -z "$borrar" || "$borrar" == --borrar-datos ]] || { mal "opción desconocida: $borrar"; exit 2; }
d=$(carpeta_app "$app")
[[ -d "$d" ]] || { mal "no hay ninguna app «$app» en este servidor"; exit 1; }
tomar_cerrojo "$d" "$app"

if command -v docker >/dev/null; then
  if [[ -n "$borrar" ]]; then
    docker compose -p "estudio-$app" down --remove-orphans --volumes
  else
    docker compose -p "estudio-$app" down --remove-orphans
  fi
  bien "contenedores de estudio-$app parados"
  # Su constructor (construir.sh), con su caché: es sólo suyo.
  docker buildx rm "estudio-$app" >/dev/null 2>&1 || true
  docker network rm "estudio-$app-constructor" >/dev/null 2>&1 || true
fi
# Su puerta pública, si la tenía (puertos.sh): parada la app, no queda nada
# escuchando, y al volver a publicarla hace falta otra vez su sí.
if [[ -e "$d/puertos-publicos" || -L "$d/puertos-publicos" ]]; then
  rm -f -- "$d/puertos-publicos"
  bien "su puerta pública queda cerrada"
fi

if [[ -f "$d/sitio" ]]; then
  archivo=$(sed -n 's/^archivo=//p' "$d/sitio")
  recargar=$(sed -n 's/^recargar=//p' "$d/sitio")
  if [[ -n "$archivo" && -f "$archivo" ]]; then
    rm -f -- "$archivo"
    case "$recargar" in
      systemd) systemctl reload caddy ;;
      contenedor:*) docker exec "${recargar#contenedor:}" caddy reload --config /etc/caddy/Caddyfile ;;
    esac
    bien "su sitio ya no está en el proxy"
  fi
  rm -f "$d/sitio"
fi

if [[ -n "$borrar" ]]; then
  mkdir -p "$RAIZ/_respaldos"; chmod 700 "$RAIZ/_respaldos"
  copia="$RAIZ/_respaldos/$app-$(date -u +%Y%m%d-%H%M%S).tar.gz"
  tar -C "$RAIZ" -czf "$copia" "$app"
  chmod 600 "$copia"
  rm -rf -- "$d"
  bien "carpeta de «$app» borrada; copia en $copia (sin los volúmenes de Docker)"
else
  apuntar_estado "$d" "quitada"
  bien "«$app» quitada; su código, su .env y sus datos siguen en $d para volver a publicarla"
fi
