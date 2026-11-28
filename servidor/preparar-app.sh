#!/usr/bin/env bash
# Deja la carpeta de una app lista para recibir su código por `git push`.
#
#   bash preparar-app.sh <app> [--memoria 256m] [--cpus 0.5]
#
# Crea /srv/estudio/<app>/ con:
#   repo.git/   el repositorio vacío al que se hace push (con su gancho)
#   app/        donde queda el código de la rama main, con su .env (600)
#   puerto      el puerto propio de la app, sólo en 127.0.0.1
#   limites     memoria y CPU por servicio
#
# Repetirlo no cambia nada de lo que ya hay: ni el puerto ni el .env.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/comun.sh"

app="${1:-}"; shift || true
validar_app "$app"
memoria=256m; cpus=0.5
while [[ $# -gt 0 ]]; do
  case "$1" in
    --memoria) memoria="${2:-}"; shift 2 ;;
    --cpus) cpus="${2:-}"; shift 2 ;;
    *) mal "opción desconocida: $1"; exit 2 ;;
  esac
done
[[ "$memoria" =~ ^[0-9]{2,5}m$ ]] || { mal "--memoria: p. ej. 256m"; exit 2; }
[[ "$cpus" =~ ^[0-9](\.[0-9]{1,2})?$ ]] || { mal "--cpus: p. ej. 0.5"; exit 2; }
command -v git >/dev/null || { mal "falta git en el servidor"; exit 1; }

d=$(carpeta_app "$app")
mkdir -p "$d/app"
chmod 700 "$d"

if [[ ! -d "$d/repo.git" ]]; then
  git init -q --bare "$d/repo.git"
  git --git-dir="$d/repo.git" symbolic-ref HEAD refs/heads/main
  bien "repositorio vacío en $d/repo.git"
else
  nota "el repositorio ya estaba"
fi
# El gancho se reescribe siempre: así apunta a las órdenes de esta versión.
cat > "$d/repo.git/hooks/post-receive" <<GANCHO
#!/bin/sh
# Lo escribe preparar-app.sh del kit estudio. Construye y levanta la app.
exec env ESTUDIO_RAIZ='$RAIZ' bash '$KIT_SERVIDOR/post-receive' '$app'
GANCHO
chmod 755 "$d/repo.git/hooks/post-receive"

# El puerto: uno propio, que no use otra app ni otro programa. Se elige una vez.
if [[ ! -s "$d/puerto" ]]; then
  usados=" $(cat "$RAIZ"/*/puerto 2>/dev/null | tr "\n" " " || true) "
  escuchando=""
  if command -v ss >/dev/null; then
    escuchando=" $(ss -ltnH 2>/dev/null | awk '{n=split($4,a,":"); print a[n]}' | tr '\n' ' ' || true) "
  fi
  for p in $(seq 8100 8999); do
    if [[ "$usados" != *" $p "* && "$escuchando" != *" $p "* ]]; then
      echo "$p" > "$d/puerto"; break
    fi
  done
  [[ -s "$d/puerto" ]] || { mal "no queda ningún puerto libre entre 8100 y 8999"; exit 1; }
fi
printf 'MEMORIA=%s\nCPUS=%s\n' "$memoria" "$cpus" > "$d/limites"
[[ -f "$d/estado" ]] || apuntar_estado "$d" "preparada"

bien "app «$app» lista en $d"
echo "puerto=$(cat "$d/puerto")"
echo "push=$d/repo.git"
