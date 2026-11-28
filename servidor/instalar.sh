#!/usr/bin/env bash
# Lo que le falta a un VPS vacío, de una pieza en una pieza y sólo si falta.
#
#   bash instalar.sh docker        Docker y su compose
#   bash instalar.sh caddy         el proxy con HTTPS, si el 80 y el 443 están libres
#   bash instalar.sh cortafuegos   ufw con SSH, 80 y 443 abiertos [--abrir 8080,9000 | --cerrar-los-demas]
#
# Sirve en Ubuntu (24.04 o más nuevo) y en Debian 12. No usa cloud-init: todo
# va por SSH, con permiso orden por orden.
#
# 🔴 Convivir con lo que ya haya: lo que está no se reinstala ni se toca.
# Del cortafuegos sólo se AÑADEN reglas: nunca se desactiva, nunca se borra
# una regla y nunca se cierra el puerto por el que se está entrando. Tailscale
# no se toca.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/comun.sh"

pieza="${1:-}"; shift || true
[[ "$(id -u)" == 0 ]] || { mal "esto se corre como root"; exit 1; }
. /etc/os-release
case "${ID:-}" in
  ubuntu|debian) ;;
  *) mal "sólo sé preparar Ubuntu y Debian; este es ${PRETTY_NAME:-desconocido}"; exit 1 ;;
esac
export DEBIAN_FRONTEND=noninteractive

ocupado() {  # quién escucha en un puerto, o nada
  ss -ltnpH "sport = :$1" 2>/dev/null | sed -n 's/.*users:(("\([^"]*\)".*/\1/p' | head -1
}

case "$pieza" in
  docker)
    if docker compose version >/dev/null 2>&1; then
      bien "Docker y compose ya están: $(docker --version)"; exit 0
    fi
    if command -v docker >/dev/null; then
      mal "hay Docker pero sin compose: no se toca un Docker que ya estaba; instala su compose a mano"
      exit 1
    fi
    apt-get update -q
    if [[ "$ID" == ubuntu ]]; then
      # Los paquetes de Ubuntu: sin repositorios de fuera que añadir.
      apt-get install -y -q docker.io docker-compose-v2
    else
      # Debian 12 no trae compose v2: el repositorio oficial de Docker.
      apt-get install -y -q ca-certificates curl
      install -m 0755 -d /etc/apt/keyrings
      curl -fsSL "https://download.docker.com/linux/debian/gpg" -o /etc/apt/keyrings/docker.asc
      chmod a+r /etc/apt/keyrings/docker.asc
      echo "deb [signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian $VERSION_CODENAME stable" \
        > /etc/apt/sources.list.d/docker.list
      apt-get update -q
      apt-get install -y -q docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
    fi
    systemctl enable --now docker >/dev/null 2>&1 || true
    docker compose version >/dev/null && bien "Docker instalado: $(docker --version)" ;;

  caddy)
    if command -v caddy >/dev/null && systemctl is-enabled caddy >/dev/null 2>&1; then
      nota "Caddy del sistema ya está"
    else
      for p in 80 443; do
        quien=$(ocupado "$p")
        if [[ -n "$quien" ]]; then
          mal "el puerto $p ya lo usa «$quien»: no se instala otro proxy. La app se enchufa al que hay (sitio.sh --contenedor)"
          exit 3
        fi
      done
      apt-get update -q
      apt-get install -y -q caddy
    fi
    mkdir -p /etc/caddy/estudio
    if ! grep -qs "import /etc/caddy/estudio/\*.caddy" /etc/caddy/Caddyfile; then
      cp -p /etc/caddy/Caddyfile "/etc/caddy/Caddyfile.antes-del-estudio" 2>/dev/null || true
      printf '\n# Las apps del estudio, una por archivo (sitio.sh).\nimport /etc/caddy/estudio/*.caddy\n' >> /etc/caddy/Caddyfile
      nota "el Caddyfile lee ahora /etc/caddy/estudio (copia del de antes al lado)"
    fi
    caddy validate --config /etc/caddy/Caddyfile >/dev/null 2>&1 || { mal "el Caddyfile no valida"; exit 1; }
    systemctl enable caddy >/dev/null 2>&1 || true
    systemctl reload-or-restart caddy
    bien "Caddy listo: cada app tendrá su dominio con HTTPS" ;;

  cortafuegos)
    command -v ufw >/dev/null || { apt-get update -q; apt-get install -y -q ufw; }
    # El puerto por el que se está entrando AHORA, y el de sshd: los dos abiertos.
    entrada=$(awk '{print $4}' <<<"${SSH_CONNECTION:-}")
    # Sin `|| true`, un `sshd -T` que falla (otra ruta, o un sshd en un
    # contenedor) cortaba aquí sin decir nada, con `set -e` y `pipefail`
    # (medido con el claude real el 28-nov: «falló sin dar motivo»).
    sshd_p=$(sshd -T 2>/dev/null | awk '$1 == "port" {print $2; exit}' || true)
    for p in $(printf '%s\n' "$entrada" "$sshd_p" 22 | grep -E '^[0-9]+$' | sort -u); do
      ufw allow "$p/tcp" >/dev/null
    done
    if ufw status | grep -q "Status: active"; then
      ufw allow 80/tcp >/dev/null
      ufw allow 443/tcp >/dev/null
      bien "ufw ya estaba activo: añadidos SSH, 80 y 443 si faltaban; nada más cambia"
    else
      # 🔴 Encenderlo cierra todo lo demás. En un servidor que ya tiene cosas,
      # lo que escucha hacia fuera en otro puerto se cortaría: se dice antes y
      # se elige (decisión 470 del hub, convivir con lo que hay).
      abrir="" ; cerrar=no
      while [[ $# -gt 0 ]]; do
        case "$1" in
          --abrir) [[ "${2:-}" =~ ^[0-9]+(,[0-9]+)*$ ]] || { mal "--abrir lleva puertos separados por comas"; exit 2; }
                   abrir="${2//,/ }"; shift 2 ;;
          --cerrar-los-demas) cerrar=si; shift ;;
          *) mal "opción desconocida: $1"; exit 2 ;;
        esac
      done
      conocidos=" $(printf '%s ' "$entrada" "$sshd_p" 22 80 443 $abrir) "
      # `|| true`: sin nada escuchando hacia fuera, `grep -v` no saca nada,
      # sale 1 y con `pipefail` cortaba aquí sin decir nada (28-nov).
      otros=$(ss -ltnH 2>/dev/null | awk '{print $4}' | grep -vE '^(127\.|\[::1\]|::1:)' \
              | sed -nE 's/.*:([0-9]+)$/\1/p' | sort -un | while read -r p; do
                [[ "$conocidos" == *" $p "* ]] || printf '%s ' "$p"; done || true)
      if [[ -n "$otros" && "$cerrar" != si ]]; then
        mal "hay servicios escuchando hacia fuera en: ${otros% }. Encender el cortafuegos los cortaría."
        nota "si tienen que seguir abiertos: instalar cortafuegos --abrir $(tr ' ' ',' <<<"${otros% }")"
        nota "si nadie de fuera los usa: instalar cortafuegos --cerrar-los-demas"
        exit 3
      fi
      ufw allow 80/tcp >/dev/null
      ufw allow 443/tcp >/dev/null
      for p in $abrir; do ufw allow "$p/tcp" >/dev/null; done
      ufw --force enable >/dev/null
      bien "ufw activo con SSH, 80 y 443 abiertos${abrir:+, y también $abrir}"
    fi
    ufw status | sed 's/^/  /' ;;

  *) mal "pieza desconocida: docker, caddy o cortafuegos"; exit 2 ;;
esac
