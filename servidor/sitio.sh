#!/usr/bin/env bash
# Pone la app detrás del proxy con su dominio, sin pelear por el 80 y el 443.
#
#   bash sitio.sh <app> <dominio>
#       con el Caddy que instaló `instalar.sh caddy` (paquete del sistema):
#       /etc/caddy/estudio/<app>.caddy → 127.0.0.1:<puerto de la app>
#
#   bash sitio.sh <app> <dominio> --contenedor <caddy> --dir <carpeta> --red <red>
#       con un Caddy que YA había, en un contenedor que lee <carpeta> (un
#       `import <carpeta>/*.caddy` en su Caddyfile): la app entra en su red y
#       el sitio apunta a estudio-<app>:8000. No se toca su Caddyfile.
#
# 🔴 Antes de recargar se valida; si no valida, se quita el archivo nuevo y
# el proxy sigue como estaba. Recargar, nunca reiniciar: reiniciar cortaría
# todo lo demás que sirve ese proxy.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/comun.sh"

app="${1:-}"; dominio="${2:-}"; shift 2 || true
validar_app "$app"
if [[ ! "$dominio" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$ ]]; then
  mal "«$dominio» no sirve como dominio: p. ej. pedidos.tudominio.com"; exit 2
fi
contenedor=""; carpeta=""; red=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --contenedor) contenedor="${2:-}"; shift 2 ;;
    --dir) carpeta="${2:-}"; shift 2 ;;
    --red) red="${2:-}"; shift 2 ;;
    *) mal "opción desconocida: $1"; exit 2 ;;
  esac
done
d=$(carpeta_app "$app")
[[ -s "$d/puerto" ]] || { mal "la app «$app» no está preparada"; exit 1; }
# Bajo el cerrojo de la app: construir lee la red del proxy que se escribe aquí.
tomar_cerrojo "$d" "$app"
puerto=$(cat "$d/puerto")

if [[ -z "$contenedor" ]]; then
  caddyfile=/etc/caddy/Caddyfile
  carpeta=/etc/caddy/estudio
  command -v caddy >/dev/null || { mal "no hay Caddy del sistema: instalar.sh caddy, o --contenedor si ya hay otro proxy"; exit 1; }
  grep -qs "import $carpeta/\*.caddy" "$caddyfile" || { mal "el Caddyfile no lee $carpeta: instalar.sh caddy lo deja así"; exit 1; }
  mkdir -p "$carpeta"
  archivo="$carpeta/$app.caddy"
  destino="127.0.0.1:$puerto"
  validar() { caddy validate --config "$caddyfile" >/dev/null 2>&1; }
  recargar() { systemctl reload caddy; }
  como=systemd
else
  [[ "$contenedor" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$ ]] || { mal "--contenedor: su nombre exacto"; exit 2; }
  [[ "$red" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$ ]] || { mal "--red: el nombre exacto de la red del proxy"; exit 2; }
  [[ "$carpeta" == /* && -d "$carpeta" ]] || { mal "--dir: la carpeta de sitios que ya lee ese Caddy"; exit 2; }
  archivo="$carpeta/estudio-$app.caddy"
  destino="estudio-$app:8000"
  # El proxy alcanza la app por su red: se apunta y se reconstruye con ella.
  echo "$red" > "$d/red-proxy"
  bash "$KIT_SERVIDOR/construir.sh" "$app"
  validar() { docker exec "$contenedor" caddy validate --config /etc/caddy/Caddyfile >/dev/null 2>&1; }
  recargar() { docker exec "$contenedor" caddy reload --config /etc/caddy/Caddyfile; }
  como="contenedor:$contenedor"
fi

previo=""
[[ -f "$archivo" ]] && previo=$(cat "$archivo")
printf '# Lo escribe sitio.sh del kit estudio para la app «%s». No editar a mano.\n%s {\n\treverse_proxy %s\n\tencode gzip\n}\n' \
  "$app" "$dominio" "$destino" > "$archivo"
if ! validar; then
  if [[ -n "$previo" ]]; then printf '%s\n' "$previo" > "$archivo"; else rm -f -- "$archivo"; fi
  mal "el proxy no acepta el sitio nuevo: se deja como estaba"
  exit 1
fi
recargar
printf 'archivo=%s\nrecargar=%s\ndominio=%s\n' "$archivo" "$como" "$dominio" > "$d/sitio"
bien "https://$dominio lleva a la app (el certificado puede tardar un minuto la primera vez)"
