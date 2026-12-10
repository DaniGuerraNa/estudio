#!/usr/bin/env bash
# Qué hay en el servidor, sin cambiar nada. Va por la entrada de `bash -s`,
# así que no carga nada de al lado: se basta solo.
#
# Lo lee Claude para decidir qué falta (VPS vacío) o con qué convivir (uno
# que ya tiene cosas). Ninguna línea lleva un secreto.
set -u
RAIZ=${ESTUDIO_RAIZ:-/srv/estudio}
linea() { printf '%-14s %s\n' "$1:" "$2"; }
hay() { command -v "$1" >/dev/null 2>&1; }

if [[ -r /etc/os-release ]]; then . /etc/os-release; linea sistema "${PRETTY_NAME:-?}"; else linea sistema "?"; fi
# Sin root, `instalar` y `sitio` no pueden: dicho aquí, y no al fallar la
# primera orden (lo que pasó en la prueba con el claude real, 28-nov).
if [[ "$(id -u)" == 0 ]]; then linea usuario "$(id -un) (root)"
else linea usuario "$(id -un) — NO es root: instalar y sitio no podrán; el alias tiene que entrar como root"; fi
if hay docker; then
  linea docker "$(docker --version 2>/dev/null | head -1)"
  if docker compose version >/dev/null 2>&1; then linea compose "$(docker compose version --short 2>/dev/null)"; else linea compose "no"; fi
  if docker buildx version >/dev/null 2>&1; then linea buildx "$(docker buildx version 2>/dev/null | awk '{print $2}')"; else linea buildx "no (instalar docker lo pone)"; fi
  contenedores=$(docker ps --format '{{.Names}} ({{.Image}})' 2>/dev/null | tr '\n' ';' | sed 's/;$//; s/;/; /g')
  linea contenedores "${contenedores:-ninguno}"
  proxys=$(docker ps --format '{{.Names}} {{.Image}} {{.Ports}}' 2>/dev/null | grep -Ei 'caddy|nginx|traefik|haproxy' | tr '\n' ';' | sed 's/;$//')
  [[ -n "$proxys" ]] && linea proxy-docker "$proxys"
else
  linea docker "no"
fi
for p in 80 443; do
  quien="libre"
  if hay ss; then
    q=$(ss -ltnpH "sport = :$p" 2>/dev/null | sed -n 's/.*users:(("\([^"]*\)".*/\1/p' | head -1)
    [[ -n "$q" ]] && quien="ocupado por $q"
    [[ -z "$q" && -n "$(ss -ltnH "sport = :$p" 2>/dev/null)" ]] && quien="ocupado"
  else
    quien="? (sin ss)"
  fi
  linea "puerto-$p" "$quien"
done
if hay caddy; then
  linea caddy "$(caddy version 2>/dev/null | awk '{print $1}') $(systemctl is-active caddy 2>/dev/null)"
  grep -qs 'import /etc/caddy/estudio/\*.caddy' /etc/caddy/Caddyfile && linea caddy-estudio "lee /etc/caddy/estudio"
else
  linea caddy "no"
fi
if hay ufw; then
  estado=$(ufw status 2>/dev/null | head -1 | sed 's/Status: //')
  linea ufw "${estado:-? (hace falta root para verlo)}"
  [[ "$estado" == active ]] && linea ufw-abiertos "$(ufw status 2>/dev/null | awk 'NR>4 && $2 ~ /ALLOW/ {print $1}' | sort -u | tr '\n' ' ')"
else
  linea ufw "no"
fi
# Lo que escucha hacia fuera: con el cortafuegos apagado, encenderlo lo
# cortaría (instalar.sh lo frena y pide elegir).
if hay ss; then
  fuera=$(ss -ltnH 2>/dev/null | awk '{print $4}' | grep -vE '^(127\.|\[::1\]|::1:)' \
          | sed -nE 's/.*:([0-9]+)$/\1/p' | sort -un | tr '\n' ' ')
  linea escuchando "${fuera:-nada} (puertos abiertos hacia fuera)"
fi
hay tailscale && linea tailscale "sí (no se toca)"
hay git && linea git "$(git --version | awk '{print $3}')" || linea git "no"
hay python3 && linea python3 "$(python3 -c 'import sys; print(sys.version.split()[0])')" || linea python3 "no"
# Sin él no se revisa ningún compose: `instalar docker` lo pone.
hay python3 && { python3 -c 'import yaml' 2>/dev/null && linea python3-yaml "sí" || linea python3-yaml "no (instalar docker lo pone)"; }
linea memoria "$(awk '/MemTotal/ {t=$2} /MemAvailable/ {a=$2} END {printf "%d MB libres de %d MB", a/1024, t/1024}' /proc/meminfo 2>/dev/null)"
linea swap "$(awk '/SwapTotal/ {printf "%d MB", $2/1024}' /proc/meminfo 2>/dev/null)"
# Una instalación cortada a medias: `instalar` la termina sola antes de seguir.
if [[ -n "$(dpkg --audit 2>/dev/null)" || -n "$(ls -A /var/lib/dpkg/updates 2>/dev/null)" ]]; then
  linea apt "una instalación anterior quedó a medias (instalar la termina)"
fi
linea disco "$(df -h / 2>/dev/null | awk 'NR==2 {print $4 " libres en /"}')"
if [[ -d "$RAIZ" ]]; then
  for d in "$RAIZ"/*/; do
    [[ -f "$d/puerto" ]] || continue
    a=$(basename "$d")
    linea "app" "$a puerto $(cat "$d/puerto") · $(cut -d' ' -f2- "$d/estado" 2>/dev/null || echo '?')"
    # La puerta pública que ella abrió (puertos.sh): lo único del estudio
    # que escucha fuera de 127.0.0.1 sin pasar por el proxy.
    [[ -f "$d/puertos-publicos" && ! -L "$d/puertos-publicos" ]] && linea "puerta-publica" "$a: $(head -1 "$d/puertos-publicos") (abierta a internet)"
    if [[ -f "$d/respaldos/ultimo.json" ]]; then
      linea "copias" "$a: la última $(sed -nE 's/.*"fecha": "([^"]+)".*/\1/p' "$d/respaldos/ultimo.json" | head -1)$(
        [[ -f /etc/systemd/system/estudio-respaldo-$a.timer ]] && echo ', cada noche' || echo ', sin programar')"
    else
      linea "copias" "$a: ninguna todavía"
    fi
  done
fi
[[ -s "$RAIZ/_drive/rclone.conf" ]] && linea google-drive "conectado (las copias suben allí)"
# Lo que montó otro (a mano o un Claude de antes): se dice, y no se pisa.
# Sólo nombres y carpetas: nada de un .env, ni la URL de un remoto con su
# usuario o token dentro.
if hay docker && docker compose version >/dev/null 2>&1; then
  otros=$(docker compose ls -a --format json 2>/dev/null | python3 -c '
import json, sys
try:
    for p in json.load(sys.stdin):
        n = p.get("Name", "")
        if not n.startswith("estudio-"):
            d = p.get("ConfigFiles", "?").split(",")[0].rsplit("/", 1)[0]
            print("{} ({}) en {}".format(n, p.get("Status", "?"), d))
except Exception:
    pass' 2>/dev/null)
  while IFS= read -r o; do [[ -n "$o" ]] && linea otro-compose "$o"; done <<<"$otros"
fi
if hay nginx; then
  linea nginx "$(systemctl is-active nginx 2>/dev/null) · sitios: $(ls /etc/nginx/sites-enabled 2>/dev/null | tr '\n' ' ')"
fi
for base in ${ESTUDIO_BUSCAR_GIT:-/root /opt /srv /var/www /home/*}; do
  for g in "$base"/*/.git "$base"/*/*/.git; do
    [[ -d "$g" ]] || continue
    case "$g" in "$RAIZ"/*) continue ;; esac
    url=$(git --git-dir="$g" config --get remote.origin.url 2>/dev/null | sed -E 's#^[a-z+]+://([^@/]*@)?##; s#^[^@]*@##; s#\.git$##')
    linea otro-git "$(dirname "$g")${url:+ ← $url}"
  done
done
if hay crontab; then
  n=$(crontab -l 2>/dev/null | grep -cvE '^\s*(#|$)' || true)
  if [[ "${n:-0}" -gt 0 ]]; then
    que=$(crontab -l 2>/dev/null | grep -vE '^\s*(#|$)' | grep -oE 'git pull|docker compose|docker-compose|pg_dump|sqlite3|rclone|backup|respaldo' | sort -u | tr '\n' ' ')
    linea cron-root "$n línea(s)${que:+: ${que% }}"
  fi
fi
exit 0
