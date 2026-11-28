#!/usr/bin/env bash
# Instala el estudio como servicio de usuario, sin necesitar el hub.
#
#   bash install.sh [--puerto 8795] [--sin-servicio] [--hub http://127.0.0.1:8787]
#
# Qué hace:
#   - comprueba python3 (3.10+), git y claude, y dice qué falta;
#   - elige el `claude` más reciente que encuentre (puede haber varios: uno de
#     npm global y otro del sistema, y el viejo resuelve `opus` a una versión
#     anterior);
#   - escribe ~/.config/systemd/user/estudio.service y lo arranca;
#   - con --hub, dónde está el hub de esta máquina: la tarjeta «Publicar»
#     enlaza a su pantalla Estudio (sin él, el estudio funciona igual).
#
# No toca ningún proyecto. Los proyectos se crean o se añaden desde la web
# del estudio, o con `python3 herramientas/estudio.py nuevo|registrar`.
set -euo pipefail

KIT=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
PUERTO=8795
SERVICIO=1
HUB=""
while [ $# -gt 0 ]; do
  case "$1" in
    --puerto) PUERTO="$2"; shift 2 ;;
    --hub) HUB="${2:-}"; shift 2 ;;
    --sin-servicio) SERVICIO=0; shift ;;
    -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
    *) echo "Opción desconocida: $1" >&2; exit 2 ;;
  esac
done
# Sólo un hub de esta máquina: el enlace se pinta en el estudio y ella lo pulsa.
if [ -n "$HUB" ] && ! printf '%s' "$HUB" | grep -Eq '^http://(127\.0\.0\.1|localhost):[0-9]{1,5}$'; then
  echo "--hub: la dirección del hub en esta máquina, p. ej. http://127.0.0.1:8787" >&2; exit 2
fi

falta=0
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
  echo "✗ Hace falta python3 3.10 o más."; falta=1
else
  echo "✓ $(python3 --version)"
fi
command -v git >/dev/null && echo "✓ git" || { echo "✗ Falta git."; falta=1; }

# El claude más reciente de los que haya. `type -ap` y no `command -v -a`, que
# sólo existe en zsh: en bash fallaba en silencio y no se miraba el PATH.
mejor=""; mejor_v=""
for c in "$HOME/.npm-global/bin/claude" "$HOME/.local/bin/claude" "$HOME/.claude/local/claude" $(type -ap claude 2>/dev/null || true); do
  [ -x "$c" ] || continue
  v=$("$c" --version 2>/dev/null | awk '{print $1}') || continue
  [ -n "$v" ] || continue
  if [ -z "$mejor_v" ] || [ "$(printf '%s\n%s\n' "$mejor_v" "$v" | sort -V | tail -1)" = "$v" ] && [ "$v" != "$mejor_v" ]; then
    mejor="$c"; mejor_v="$v"
  fi
done
if [ -z "$mejor" ]; then
  echo "✗ No encuentro Claude Code (claude). Instálalo y vuelve a correr esto."; falta=1
else
  echo "✓ Claude Code $mejor_v en $mejor"
fi
[ "$falta" = 0 ] || exit 1

# Lo que usan los turnos (el entorno, las capturas). No es obligatorio, pero si
# vive en una carpeta propia (nvm, fnm, cargo…) el servicio no la vería: systemd
# no trae el PATH de la terminal (27-nov). Su carpeta va delante en la unidad.
extra=""
for h in node npx uv; do
  ruta_h=$(type -P "$h" 2>/dev/null || true)
  if [ -n "$ruta_h" ]; then
    echo "✓ $h en $ruta_h"
    d=$(dirname "$ruta_h")
    case ":$extra" in *":$d:"*) ;; *) extra="$extra$d:" ;; esac
  else
    echo "· No encuentro $h: Claude seguirá sin él donde pueda."
  fi
done

if [ "$SERVICIO" = 0 ]; then
  echo
  echo "Sin servicio. Para arrancarlo a mano:"
  echo "  ESTUDIO_CLAUDE=$mejor${HUB:+ ESTUDIO_HUB=$HUB} python3 $KIT/herramientas/estudio.py servir --puerto $PUERTO"
  exit 0
fi

DESTINO="$HOME/.config/systemd/user/estudio.service"
mkdir -p "$(dirname "$DESTINO")"
sed -e "s|@KIT@|$KIT|g" -e "s|@PUERTO@|$PUERTO|g" -e "s|@CLAUDE@|$mejor|g" -e "s|@HUB@|$HUB|g" \
  "$KIT/herramientas/estudio.service.plantilla" > "$DESTINO"
[ -z "$extra" ] || sed -i "s|^Environment=PATH=|Environment=PATH=$extra|" "$DESTINO"
systemctl --user daemon-reload
systemctl --user enable estudio.service
# `restart` y no `enable --now`: al actualizar, el estudio ya corre con la
# versión vieja, y `--now` no lo toca. Sin esto la versión nueva quedaba
# instalada pero sin usarse (27-nov).
systemctl --user restart estudio.service
echo
echo "✓ Estudio en http://127.0.0.1:$PUERTO/  (servicio: systemctl --user status estudio)"
if [ "$PUERTO" != 8795 ]; then
  echo "  Puerto distinto del de siempre: si usas el hub, ponle ESTUDIO_PUERTO=$PUERTO en su entorno"
  echo "  (en su servicio), o no encontrará el estudio."
fi
echo "  Sólo escucha en esta máquina. Para verlo desde otra, no abras el puerto:"
echo "  usa una red privada (por ejemplo, Tailscale) o un túnel SSH."
