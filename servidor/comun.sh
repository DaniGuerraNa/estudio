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

# 🔴 El cerrojo de una app (tercera revisión de la 0.19): el gancho (checkout
# y construir), construir.sh, puertos.sh (abrir, cerrar, certificado) y
# quitar-app.sh no corren a la vez para la misma app. Sin él, un push podía
# cambiar app/ entre lo que se comprueba y lo que se escribe. Lo hereda quien
# lo llama (ESTUDIO_CERROJO_DE): construir.sh dentro del gancho no lo vuelve
# a pedir, que se esperaría a sí mismo.
tomar_cerrojo() {
  local d="$1" app="$2"
  [[ "${ESTUDIO_CERROJO_DE:-}" == "$app" ]] && return 0
  [[ -d "$d" && ! -L "$d" ]] || { mal "la app «$app» no está preparada en este servidor"; exit 1; }
  [[ ! -L "$d/.cerrojo" ]] || { mal "$d/.cerrojo es un enlace: no se toca"; exit 1; }
  command -v flock >/dev/null || { mal "falta flock en el servidor (util-linux)"; exit 1; }
  exec 9>>"$d/.cerrojo"
  flock 9
  export ESTUDIO_CERROJO_DE="$app"
}

# COMPOSE_* y DOCKER_* en el .env de la app los lee compose al revisar (y
# COMPOSE_PROFILES escondía servicios a la revisión): el .env es sólo de la app.
es_de_compose() { [[ "$1" =~ ^(COMPOSE_|DOCKER_) ]]; }

# Por qué un commit no se publica, o nada. Lo miran el pre-receive (que lo
# rechaza en git) y el post-receive (segunda red): un enlace versionado lo
# crea git en app/ y Docker lo seguiría al montar, y `certs` y `datos` son del
# servidor, no del repositorio (git borraría la carpeta no seguida).
arbol_que_no_se_publica() {
  local repo="$1" sha="$2" enlaces suyos
  enlaces=$(git --git-dir="$repo" ls-tree -r "$sha" 2>/dev/null | awk '$1 == "120000" {sub(/^[^\t]*\t/, ""); print}' | head -5 || true)
  if [[ -n "$enlaces" ]]; then
    printf 'el repositorio trae enlaces (%s), y el servidor no los sigue' "$(tr '\n' ' ' <<<"$enlaces" | sed 's/ $//')"; return
  fi
  # El .env también: lo escribe el servidor (env.sh), y uno versionado lo
  # pisaría en el checkout con lo que trajera (COMPOSE_* incluidas).
  suyos=$(git --git-dir="$repo" ls-tree --name-only "$sha" -- certs datos .env 2>/dev/null || true)
  if [[ -n "$suyos" ]]; then
    printf 'el repositorio trae %s (sus certificados, sus datos y su .env viven en el servidor; añade certs/, datos/ y .env al .gitignore)' \
      "$(tr '\n' ' ' <<<"$suyos" | sed 's/ $//')"
  fi
}

# Lo que se ve desde el hub con `estado`: una línea, sin secretos.
apuntar_estado() {
  local d="$1"; shift
  printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" > "$d/estado"
}
