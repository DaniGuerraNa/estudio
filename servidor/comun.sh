# Lo común de las órdenes del servidor. Se carga con `.`, no se ejecuta.
#
# 🔴 Todo esto corre EN EL SERVIDOR de quien publica, como root, porque es
# suyo y vacío (decisión 469 del hub). Por eso cada orden toca sólo lo de su
# app —su carpeta `/srv/estudio/<app>/`, su proyecto de compose
# `estudio-<app>` y, si se le pide, su sitio en el proxy— y nada más: ni
# reglas de cortafuegos que ya existan, ni otros contenedores, ni Tailscale.

RAIZ=${ESTUDIO_RAIZ:-/srv/estudio}
KIT_SERVIDOR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
APP_VALIDA='^[a-z0-9][a-z0-9-]{0,39}$'

bien() { printf '✓ %s\n' "$*"; }
nota() { printf '· %s\n' "$*"; }
mal()  { printf '✗ %s\n' "$*" >&2; }

validar_app() {
  if [[ ! "${1:-}" =~ $APP_VALIDA ]]; then
    mal "«${1:-}» no sirve como nombre de app: minúsculas, números y guiones"
    exit 2
  fi
}

carpeta_app() { printf '%s/%s' "$RAIZ" "$1"; }

# El archivo de compose de la app, el primero que haya, o nada.
compose_de() {
  local a="$1" f
  for f in compose.yaml compose.yml docker-compose.yml docker-compose.yaml; do
    if [[ -f "$a/$f" ]]; then printf '%s' "$a/$f"; return 0; fi
  done
  return 1
}

# Lo que se ve desde el hub con `estado`: una línea, sin secretos.
apuntar_estado() {
  local d="$1"; shift
  printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" > "$d/estado"
}
