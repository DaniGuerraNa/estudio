#!/usr/bin/env bash
# Los ganchos del repositorio de una app, escritos otra vez con esta versión.
#
#   bash ganchos.sh <app>
#
# Lo llaman preparar-app.sh y, antes de cada push, `servidor.sh publicar`:
# así una app preparada con una versión anterior recibe los de ahora (el
# pre-receive llegó en la 0.19) sin que nadie se lo pida.
#
#   pre-receive    rechaza EN GIT un main con enlaces o con certs/datos en la
#                  raíz: el push no entra y main ni se mueve.
#   post-receive   deja el código en app/ y la levanta (y vuelve a mirar lo
#                  mismo, por si el pre-receive faltara).
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/comun.sh"

app="${1:-}"
validar_app "$app"
d=$(carpeta_app "$app")
[[ -d "$d/repo.git/hooks" && ! -L "$d/repo.git" && ! -L "$d/repo.git/hooks" ]] || {
  mal "la app «$app» no está preparada en este servidor (preparar $app)"; exit 1; }
for gancho in pre-receive post-receive; do
  tmp=$(mktemp "$d/repo.git/hooks/.$gancho.XXXXXX")
  cat > "$tmp" <<GANCHO
#!/bin/sh
# Lo escribe ganchos.sh del kit estudio; se reescribe en cada publicación.
exec env ESTUDIO_RAIZ='$RAIZ' bash '$KIT_SERVIDOR/$gancho' '$app'
GANCHO
  chmod 755 "$tmp"
  mv -f "$tmp" "$d/repo.git/hooks/$gancho"
done
