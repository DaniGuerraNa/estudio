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
  # 🔴 Antes de escribir nada (sexta revisión): con `--red` sin mirar, web
  # entraba en la red de OTRA app, y un `--contenedor` de una app se volvía
  # «el proxy». La red existe, no es de una app; el contenedor existe, está
  # en marcha, está en esa red y no es de ninguna app del estudio.
  [[ "$red" != estudio-* ]] || { mal "«$red» es la red de una app del estudio, no la del proxy"; exit 2; }
  command -v docker >/dev/null || { mal "no hay Docker en el servidor"; exit 1; }
  red_json=$(docker network inspect "$red" 2>/dev/null) || { mal "no hay ninguna red «$red» en el servidor"; exit 1; }
  cont_json=$(docker inspect --type container "$contenedor" 2>/dev/null) || {
    mal "no hay ningún contenedor «$contenedor» en el servidor"; exit 1; }
  # Séptima revisión: además, que sea un Caddy; que en su red no haya más
  # que él y los `web` de las apps (una base de un compose a mano quedaría al
  # alcance de todas); y que --dir sea la carpeta que monta ESE Caddy, fuera
  # de <raíz> y sin enlaces en el camino (root escribe ahí).
  if ! motivo=$(python3 - "$red" "$contenedor" "$red_json" "$cont_json" "$carpeta" "$RAIZ" <<'MIRA'
import json, os, stat, subprocess, sys
red, nombre, red_json, cont_json, carpeta, raiz = sys.argv[1:7]
try:
    r, c = json.loads(red_json)[0], json.loads(cont_json)[0]
except (ValueError, IndexError, KeyError):
    print("docker no dijo lo que se esperaba"); sys.exit(1)
if r.get("Name") != red:
    print(f"«{red}» no es el nombre exacto de una red"); sys.exit(1)
if c.get("Name") != "/" + nombre:
    print(f"«{nombre}» no es el nombre exacto de un contenedor"); sys.exit(1)
if not (c.get("State") or {}).get("Running"):
    print(f"el contenedor «{nombre}» está parado"); sys.exit(1)
proyecto = ((c.get("Config") or {}).get("Labels") or {}).get("com.docker.compose.project") or ""
if proyecto.startswith("estudio-"):
    print(f"«{nombre}» es de una app del estudio ({proyecto}), no el proxy"); sys.exit(1)
if red not in ((c.get("NetworkSettings") or {}).get("Networks") or {}):
    print(f"el contenedor «{nombre}» no está en la red «{red}»"); sys.exit(1)
imagen = str((c.get("Config") or {}).get("Image") or "").split("@", 1)[0].rsplit("/", 1)[-1].split(":", 1)[0]
if not (imagen.startswith("caddy") or os.path.basename(str(c.get("Path") or "")) == "caddy"):
    print(f"«{nombre}» no es un Caddy (su imagen es «{(c.get('Config') or {}).get('Image')}»)"); sys.exit(1)
otros = []
for cid, datos in (r.get("Containers") or {}).items():
    if cid == c.get("Id"):
        continue
    x = subprocess.run(["docker", "inspect", "--type", "container", cid], capture_output=True, text=True)
    try:
        etiquetas = (json.loads(x.stdout)[0].get("Config") or {}).get("Labels") or {}
    except (ValueError, IndexError):
        etiquetas = {}
    if not (str(etiquetas.get("com.docker.compose.project", "")).startswith("estudio-")
            and etiquetas.get("com.docker.compose.service") == "web"):
        otros.append(str((datos or {}).get("Name") or cid[:12]))
if otros:
    print(f"en la red «{red}» hay más que el proxy y las apps ({', '.join(otros)}): las apps quedarían a su alcance; "
          "el proxy necesita una red sólo suya"); sys.exit(1)
if os.path.normpath(carpeta) != carpeta:
    print(f"--dir «{carpeta}»: la ruta, limpia (sin .. ni / al final)"); sys.exit(1)
r_raiz = os.path.normpath(raiz)
if carpeta == r_raiz or carpeta.startswith(r_raiz.rstrip("/") + "/"):
    print(f"--dir «{carpeta}» está dentro de {raiz}, donde viven las apps"); sys.exit(1)
camino = "/"
for trozo in carpeta.strip("/").split("/"):
    camino = os.path.join(camino, trozo)
    if stat.S_ISLNK(os.lstat(camino).st_mode):
        print(f"--dir: {camino} es un enlace; la carpeta de sitios, de verdad"); sys.exit(1)
if not any(os.path.normpath(str(m.get("Source") or "")) == carpeta for m in (c.get("Mounts") or [])):
    print(f"«{nombre}» no monta {carpeta}: --dir es la carpeta de sitios que él importa"); sys.exit(1)
MIRA
  ); then
    mal "${motivo:-no se pudo comprobar el proxy}: no se toca nada"; exit 1
  fi
  archivo="$carpeta/estudio-$app.caddy"
  # Su alias en la red del proxy, que pone construir.sh: nadie más lo tiene.
  destino="app.$app.estudio:8000"
  validar() { docker exec "$contenedor" caddy validate --config /etc/caddy/Caddyfile >/dev/null 2>&1; }
  recargar() { docker exec "$contenedor" caddy reload --config /etc/caddy/Caddyfile; }
  como="contenedor:$contenedor"
fi

# 🔴 El archivo del sitio, sin seguir enlaces (séptima revisión): root
# escribe en una carpeta que también ve el proxy, y un enlace ahí desviaba la
# escritura (o la «restauración») a cualquier archivo del servidor.
# (Con -c: la entrada estándar es lo que se escribe, no el programa.)
ARCHIVO_PY=$(cat <<'ARCHIVO'
import os, stat, sys
orden, ruta = sys.argv[1], sys.argv[2]
carpeta, nombre = os.path.split(ruta)
dfd = os.open(carpeta, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
try:
    try:
        st = os.stat(nombre, dir_fd=dfd, follow_symlinks=False)
    except FileNotFoundError:
        st = None
    if st is not None and not stat.S_ISREG(st.st_mode):
        print(f"✗ {ruta} es un enlace o no es un archivo normal: no se toca", file=sys.stderr)
        sys.exit(3)
    if orden == "leer":
        if st is None:
            sys.exit(4)
        with os.fdopen(os.open(nombre, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dfd), "rb") as f:
            sys.stdout.buffer.write(f.read())
    elif orden == "escribir":
        datos = sys.stdin.buffer.read()
        tmp = f".{nombre}.{os.getpid()}"
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=dfd), "wb") as f:
            f.write(datos)
        os.rename(tmp, nombre, src_dir_fd=dfd, dst_dir_fd=dfd)
    elif orden == "quitar" and st is not None:
        os.unlink(nombre, dir_fd=dfd)
finally:
    os.close(dfd)
ARCHIVO
)
archivo_seguro() { python3 -c "$ARCHIVO_PY" "$@"; }   # leer|escribir|quitar <ruta>; escribir lo lee de la entrada
previo_f=$(mktemp); trap 'rm -f -- "$previo_f"' EXIT
hay_previo=si; leido=0
archivo_seguro leer "$archivo" > "$previo_f" || leido=$?
case "$leido" in
  0) ;;
  4) hay_previo="" ;;
  *) mal "el sitio de antes ($archivo) no es un archivo normal: no se toca nada"; exit 1 ;;
esac
printf '# Lo escribe sitio.sh del kit estudio para la app «%s». No editar a mano.\n%s {\n\treverse_proxy %s\n\tencode gzip\n}\n' \
  "$app" "$dominio" "$destino" | archivo_seguro escribir "$archivo" || { mal "no pude escribir $archivo"; exit 1; }
deshacer_sitio() {
  if [[ -n "$hay_previo" ]]; then archivo_seguro escribir "$archivo" < "$previo_f"; else archivo_seguro quitar "$archivo"; fi
}
if ! validar; then
  deshacer_sitio
  mal "el proxy no acepta el sitio nuevo: se deja como estaba"
  exit 1
fi
if [[ -n "$contenedor" ]]; then
  # La red del proxy, sólo con el sitio ya validado; y si la app no se
  # levanta con ella, todo vuelve a como estaba de verdad.
  red_antes=""; [[ -f "$d/red-proxy" ]] && red_antes=$(cat "$d/red-proxy")
  volver_a_la_red_de_antes() {
    if [[ -n "$red_antes" ]]; then printf '%s\n' "$red_antes" > "$d/red-proxy"; else rm -f -- "$d/red-proxy"; fi
  }
  echo "$red" > "$d/red-proxy"
  if ! bash "$KIT_SERVIDOR/construir.sh" "$app"; then
    volver_a_la_red_de_antes
    deshacer_sitio
    mal "la app no se levantó en la red del proxy: el sitio y la red quedan como estaban"
    exit 1
  fi
  # red-proxy y la conexión, juntas: si el proxy no recarga, web sale de su
  # red, y con la de antes (si la había) se vuelve a levantar.
  if ! recargar; then
    web=$(docker ps -q --filter "label=com.docker.compose.project=estudio-$app" \
            --filter "label=com.docker.compose.service=web" 2>/dev/null || true)
    [[ -z "$web" ]] || docker network disconnect "$red" "$web" >/dev/null 2>&1 || true
    volver_a_la_red_de_antes
    deshacer_sitio
    [[ -z "$red_antes" ]] || bash "$KIT_SERVIDOR/construir.sh" "$app" >/dev/null 2>&1 \
      || nota "con la red de antes ($red_antes) no volvió a levantarse: reconstruir $app"
    mal "el proxy no recargó el sitio nuevo: la red y el sitio quedan como estaban"
    exit 1
  fi
else
  recargar
fi
printf 'archivo=%s\nrecargar=%s\ndominio=%s\n' "$archivo" "$como" "$dominio" > "$d/sitio"
bien "https://$dominio lleva a la app (el certificado puede tardar un minuto la primera vez)"
