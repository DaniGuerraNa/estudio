#!/usr/bin/env bash
# Lo que le falta a un VPS vacío, de una pieza en una pieza y sólo si falta.
#
#   bash instalar.sh docker        Docker, su compose y buildx
#   bash instalar.sh caddy         el proxy con HTTPS, si el 80 y el 443 están libres
#   bash instalar.sh cortafuegos   ufw con SSH, 80 y 443 abiertos [--abrir 8080,9000 | --cerrar-los-demas]
#   bash instalar.sh swap          1 o 2 GB de swap, sólo si el servidor tiene 2 GB o menos y ninguna
#   bash instalar.sh rclone        para subir las copias a su Google Drive (respaldo.py)
#
# 🔴 Cortarlo en cualquier punto (se cae la conexión, se cierra el portátil,
# se reinicia el VPS) y volver a lanzarlo lo termina: antes de cada apt se
# recupera un dpkg interrumpido y se espera al lock, y lo que empezó a
# instalar el kit lo apunta antes en <raíz>/.del-kit/, para completarlo
# después sin confundirlo con lo que ya tenía la persona (medido el 28-nov en
# un Debian 12 de 1 GB que se congeló a mitad de apt).
#
# Sirve en Ubuntu (22.04 o más nuevo) y en Debian 12. No usa cloud-init: todo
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

DPKG=${ESTUDIO_DPKG_DIR:-/var/lib/dpkg}
CADDY_ETC=${ESTUDIO_CADDY_ETC:-/etc/caddy}
LLAVES_APT=${ESTUDIO_LLAVES_APT:-/usr/share/keyrings}
LISTAS_APT=${ESTUDIO_LISTAS_APT:-/etc/apt/sources.list.d}
DEL_KIT="$RAIZ/.del-kit"
APT=(apt-get -q -o DPkg::Lock::Timeout="${ESTUDIO_ESPERA_APT:-600}"
     -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold)

# Lo que el kit empezó a instalar: se apunta ANTES de tocar apt, así un corte
# a mitad deja dicho que es suyo.
apuntar_del_kit() { mkdir -p "$DEL_KIT"; chmod 700 "$RAIZ" "$DEL_KIT"; : > "$DEL_KIT/$1"; }
es_del_kit() { [[ -f "$DEL_KIT/$1" ]]; }

# apt o dpkg trabajando: lo más normal en un VPS recién creado es
# unattended-upgrades instalando lo de seguridad del primer arranque.
# 🔴 No `pgrep -x unattended-upgr`: Linux corta el nombre a 15 letras y
# `unattended-upgrade-shutdown --wait-for-signal`, que en Debian corre SIEMPRE
# esperando al apagado, también se llama así. Con eso el kit esperaba en vano
# y se rendía (VPS real de Debian 12 sin `fuser`, 28-nov). Se mira el cerrojo
# de verdad (dpkg usa fcntl), y el actualizador por su orden completa.
lock_tomado() {
  command -v python3 >/dev/null || return 1
  python3 - "$@" <<'PY'
import fcntl, os, sys
for ruta in sys.argv[1:]:
    try:
        fd = os.open(ruta, os.O_RDWR)
    except OSError:
        continue
    try:
        fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit(0)
    finally:
        os.close(fd)
sys.exit(1)
PY
}
apt_ocupado() {
  if command -v fuser >/dev/null; then
    fuser "$DPKG/lock-frontend" "$DPKG/lock" /var/lib/apt/lists/lock >/dev/null 2>&1 && return 0
  else
    lock_tomado "$DPKG/lock-frontend" "$DPKG/lock" /var/lib/apt/lists/lock && return 0
  fi
  pgrep -x 'apt|apt-get|dpkg' >/dev/null 2>&1 && return 0
  pgrep -f '^/usr/bin/python3 /usr/bin/unattended-upgrade( |$)' >/dev/null 2>&1
}
esperar_apt() {
  local tope=${ESTUDIO_ESPERA_APT:-600} pausa=${ESTUDIO_PAUSA_APT:-5} t=0
  while apt_ocupado; do
    if (( t == 0 )); then nota "el servidor está instalando sus propias actualizaciones; espero a que termine (hasta $(( (tope + 59) / 60 )) min)…"; fi
    if (( t >= tope )); then
      mal "el servidor lleva más de $(( (tope + 59) / 60 )) min instalando sus actualizaciones: vuelve a intentarlo en un rato"; exit 1
    fi
    sleep "$pausa"; t=$((t + pausa))
  done
}

dpkg_a_medias() {
  [[ -n "$(dpkg --audit 2>/dev/null || true)" ]] || [[ -n "$(ls -A "$DPKG/updates" 2>/dev/null || true)" ]]
}
# Antes de cualquier apt: si una instalación anterior se cortó, terminarla.
# Sin esto apt sale con «dpkg was interrupted» y el kit no sale de ahí.
preparar_apt() {
  esperar_apt
  if dpkg_a_medias; then
    nota "una instalación anterior quedó a medias; la termino"
    dpkg --configure -a --force-confdef --force-confold || true
    # --no-remove: para arreglar dependencias, apt podría quitar algo suyo.
    "${APT[@]}" -f install -y --no-remove || true
    if dpkg_a_medias; then
      mal "una instalación anterior quedó a medias y no se pudo terminar sola: hay que mirarlo a mano (dpkg --configure -a)"; exit 1
    fi
    bien "terminada la instalación que había quedado a medias"
  fi
}

ocupado() {  # quién escucha en un puerto, o nada
  ss -ltnpH "sport = :$1" 2>/dev/null | sed -n 's/.*users:(("\([^"]*\)".*/\1/p' | head -1
}

case "$pieza" in
  docker)
    # El revisor del compose lee el original con yaml (python3-yaml): Ubuntu
    # y Debian lo traen con cloud-init; si falta, va con Docker.
    poner_yaml() {
      python3 -c 'import yaml' 2>/dev/null && return 0
      preparar_apt
      "${APT[@]}" install -y python3-yaml
      python3 -c 'import yaml' 2>/dev/null || { mal "no se pudo instalar python3-yaml: sin él no se revisa ningún compose"; exit 1; }
      bien "python3-yaml instalado (para revisar los compose)"
    }
    # Cada app se construye con su propio constructor de buildx. El Docker de
    # Ubuntu (docker.io) trae compose pero no buildx, que va aparte: medido en
    # un Ubuntu 24.04 con docker.io 29.1.3 (10-dic), el build fallaba con
    # «unknown flag: --name». Se pone el paquete de buildx del mismo origen que
    # su Docker —añadir un complemento, no cambiar su Docker—; de un origen que
    # no se conoce, no se toca y se dice.
    poner_buildx() {
      if ! docker buildx version >/dev/null 2>&1; then
        local paquete
        if dpkg -s docker-ce >/dev/null 2>&1 || dpkg -s docker-ce-cli >/dev/null 2>&1; then
          paquete=docker-buildx-plugin
        elif dpkg -s docker.io >/dev/null 2>&1; then
          paquete=docker-buildx
        else
          mal "a este Docker le falta buildx y no sé de dónde viene: instálalo a mano hasta que «docker buildx version» responda"
          exit 1
        fi
        preparar_apt
        "${APT[@]}" install -y "$paquete" || { "${APT[@]}" update && "${APT[@]}" install -y "$paquete"; } \
          || { mal "no se pudo instalar $paquete: sin buildx no se construye ninguna app"; exit 1; }
        docker buildx version >/dev/null 2>&1 \
          || { mal "instalé $paquete pero «docker buildx version» no responde"; exit 1; }
        bien "buildx instalado ($paquete), para construir cada app con su constructor"
      fi
      # compose construye a través de buildx y pide la 0.17 o una más nueva.
      local v
      v=$(docker buildx version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+' | head -1 || true)
      if [[ -n "$v" ]] && (( ${v%%.*} == 0 && ${v#*.} < 17 )); then
        mal "buildx $v es demasiado viejo: compose necesita la 0.17 o una más nueva"
        exit 1
      fi
    }
    if docker compose version >/dev/null 2>&1; then
      poner_yaml
      poner_buildx
      bien "Docker, compose y buildx ya están: $(docker --version)"; exit 0
    fi
    if command -v docker >/dev/null && ! es_del_kit docker; then
      mal "hay Docker pero sin compose: no se toca un Docker que ya estaba; instala su compose a mano"
      exit 1
    fi
    preparar_apt
    if command -v docker >/dev/null; then nota "el Docker que empecé a instalar quedó a medias: lo completo"; fi
    apuntar_del_kit docker
    "${APT[@]}" update
    if [[ "$ID" == ubuntu ]]; then
      # Los paquetes de Ubuntu: sin repositorios de fuera que añadir.
      "${APT[@]}" install -y docker.io docker-compose-v2 docker-buildx
    else
      # Debian 12 no trae compose v2: el repositorio oficial de Docker.
      "${APT[@]}" install -y ca-certificates curl
      install -m 0755 -d /etc/apt/keyrings
      curl -fsSL "https://download.docker.com/linux/debian/gpg" -o /etc/apt/keyrings/docker.asc
      chmod a+r /etc/apt/keyrings/docker.asc
      echo "deb [signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian $VERSION_CODENAME stable" \
        > /etc/apt/sources.list.d/docker.list
      "${APT[@]}" update
      "${APT[@]}" install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
    fi
    systemctl enable --now docker >/dev/null 2>&1 || true
    poner_yaml
    poner_buildx
    docker compose version >/dev/null && bien "Docker instalado: $(docker --version)" ;;

  caddy)
    if command -v caddy >/dev/null && systemctl is-enabled caddy >/dev/null 2>&1; then
      nota "Caddy del sistema ya está"
    else
      preparar_apt
      for p in 80 443; do
        quien=$(ocupado "$p")
        # Un Caddy que el kit dejó a medias ya escucha: es el nuestro, se completa.
        if [[ -n "$quien" ]] && ! { [[ "$quien" == caddy ]] && es_del_kit caddy; }; then
          mal "el puerto $p ya lo usa «$quien»: no se instala otro proxy. La app se enchufa al que hay (sitio.sh --contenedor)"
          exit 3
        fi
      done
      apuntar_del_kit caddy
      "${APT[@]}" update
      # Ubuntu 22.04 y Debian 12 no lo traen (llegó a Ubuntu en la 24.04;
      # medido en un VPS real de 22.04 el 28-nov: «Unable to locate package
      # caddy»). Entonces, el repositorio oficial de Caddy, con su llave y
      # `signed-by`: nada de `curl | sh`. La llave antes que la lista y las
      # dos por un archivo al lado y renombrado: un corte a mitad no deja una
      # lista sin llave, que haría fallar todo `apt-get update` después.
      if [[ -z "$(apt-cache policy caddy 2>/dev/null | awk '$1 == "Candidate:" && $2 != "(none)" {print $2}')" ]]; then
        nota "este sistema no trae Caddy en sus repositorios: añado el oficial de Caddy"
        "${APT[@]}" install -y ca-certificates curl gnupg
        llave="$LLAVES_APT/caddy-stable-archive-keyring.gpg"
        curl -fsSL "https://dl.cloudsmith.io/public/caddy/stable/gpg.key" | gpg --dearmor --yes -o "$llave.estudio"
        chmod 644 "$llave.estudio"
        mv "$llave.estudio" "$llave"
        echo "deb [signed-by=$llave] https://dl.cloudsmith.io/public/caddy/stable/deb/debian any-version main" \
          > "$LISTAS_APT/caddy-stable.list.estudio"
        mv "$LISTAS_APT/caddy-stable.list.estudio" "$LISTAS_APT/caddy-stable.list"
        "${APT[@]}" update
      fi
      "${APT[@]}" install -y caddy
    fi
    mkdir -p "$CADDY_ETC/estudio"
    if ! grep -qs "import /etc/caddy/estudio/\*.caddy" "$CADDY_ETC/Caddyfile"; then
      cp -p "$CADDY_ETC/Caddyfile" "$CADDY_ETC/Caddyfile.antes-del-estudio" 2>/dev/null || true
      printf '\n# Las apps del estudio, una por archivo (sitio.sh).\nimport /etc/caddy/estudio/*.caddy\n' >> "$CADDY_ETC/Caddyfile"
      nota "el Caddyfile lee ahora /etc/caddy/estudio (copia del de antes al lado)"
    fi
    caddy validate --config "$CADDY_ETC/Caddyfile" >/dev/null 2>&1 || { mal "el Caddyfile no valida"; exit 1; }
    systemctl enable caddy >/dev/null 2>&1 || true
    systemctl reload-or-restart caddy
    bien "Caddy listo: cada app tendrá su dominio con HTTPS" ;;

  cortafuegos)
    command -v ufw >/dev/null || { preparar_apt; "${APT[@]}" update; "${APT[@]}" install -y ufw; }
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

  swap)
    # Construir una imagen en 1 GB sin swap acaba en el OOM killer. Sólo un
    # archivo nuevo, y sólo si no hay ninguna: la que ya tenga no se toca.
    mem_mb=$(( $(awk '/^MemTotal:/ {print $2}' "${ESTUDIO_MEMINFO:-/proc/meminfo}") / 1024 ))
    swap_kb=$(awk '/^SwapTotal:/ {print $2}' "${ESTUDIO_MEMINFO:-/proc/meminfo}")
    archivo=${ESTUDIO_SWAPFILE:-/swapfile}
    fstab=${ESTUDIO_FSTAB:-/etc/fstab}
    if (( swap_kb > 0 )); then
      # La del kit, encendida pero cortada antes de apuntarla: sin su línea
      # se perdería al reiniciar.
      if es_del_kit swap && [[ -e "$archivo" ]] && ! grep -qs "^$archivo " "$fstab"; then
        printf '%s none swap sw 0 0\n' "$archivo" >> "$fstab"
        bien "swap en $archivo, ahora también tras reiniciar (había quedado a medias)"; exit 0
      fi
      bien "ya tiene swap ($(( swap_kb / 1024 )) MB): no se toca"; exit 0
    fi
    # «2 GB o menos»: un VPS de 2 GB dice unos 1950 MB.
    if (( mem_mb > 2100 )); then bien "con $mem_mb MB de memoria no hace falta swap"; exit 0; fi
    tam_mb=$(( mem_mb < 1500 ? 2048 : 1024 ))
    libre_mb=$(df -Pm "$(dirname "$archivo")" | awk 'NR == 2 {print $4}')
    if (( libre_mb < tam_mb + 2048 )); then
      nota "sólo hay $libre_mb MB libres en disco: no se crea swap (construir puede quedarse sin memoria)"; exit 0
    fi
    if [[ -e "$archivo" ]] && es_del_kit swap; then
      # Lo dejó el kit y el corte llegó antes de encenderlo.
      swapon "$archivo"
      grep -qs "^$archivo " "$fstab" || printf '%s none swap sw 0 0\n' "$archivo" >> "$fstab"
      bien "swap en $archivo encendida (había quedado a medias)"; exit 0
    fi
    [[ -e "$archivo" ]] && { mal "ya hay un $archivo que no está en uso: no se toca"; exit 1; }
    apuntar_del_kit swap
    # Al lado y renombrado: un corte a mitad no deja un /swapfile a medias.
    fallocate -l "${tam_mb}M" "$archivo.estudio" 2>/dev/null || dd if=/dev/zero of="$archivo.estudio" bs=1M count="$tam_mb" status=none
    chmod 600 "$archivo.estudio"
    mkswap "$archivo.estudio" >/dev/null
    mv "$archivo.estudio" "$archivo"
    swapon "$archivo"
    grep -qs "^$archivo " "$fstab" || printf '%s none swap sw 0 0\n' "$archivo" >> "$fstab"
    bien "swap de $tam_mb MB en $archivo: tiene $mem_mb MB de memoria, y construir la app puede pedir más" ;;

  rclone)
    # Lo que sube cada copia de la noche a su Google Drive. `authorize` con el
    # alcance en base64 llegó en la 1.56: Ubuntu 24.04 y Debian 12 traen la
    # 1.60 en apt, pero Ubuntu 22.04 trae la 1.53 (lo vio el revisor). Si la
    # de apt no llega, el .deb oficial de rclone.org, comprobado contra su
    # SHA256SUMS. Sin `curl | sh`.
    version_rclone() { rclone version 2>/dev/null | sed -nE '1s/^rclone v?([0-9]+)\.([0-9]+).*/\1 \2/p'; }
    nueva_bastante() { local v; v=$(version_rclone); read -r mayor menor <<<"${v:-0 0}"; (( mayor > 1 || (mayor == 1 && menor >= 56) )); }
    if ! nueva_bastante; then
      preparar_apt
      apuntar_del_kit rclone
      "${APT[@]}" update
      command -v rclone >/dev/null || "${APT[@]}" install -y rclone || true
    fi
    if ! nueva_bastante; then
      nota "el rclone de este sistema es viejo ($(version_rclone | tr ' ' .)): pongo el oficial de rclone.org"
      "${APT[@]}" install -y ca-certificates curl
      arq=$(dpkg --print-architecture)
      [[ "$arq" =~ ^(amd64|arm64|armhf|386)$ ]] || { mal "no sé qué rclone poner en $arq"; exit 1; }
      [[ "$arq" == armhf ]] && arq=arm-v7
      base_rclone=${ESTUDIO_RCLONE_URL:-https://downloads.rclone.org}
      ver=$(curl -fsSL "$base_rclone/version.txt" | awk '{print $2}')
      [[ "$ver" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || { mal "rclone.org no dijo su versión"; exit 1; }
      tmp_rclone=$(mktemp -d)
      deb="rclone-$ver-linux-$arq.deb"
      curl -fsSL "$base_rclone/$ver/$deb" -o "$tmp_rclone/$deb"
      curl -fsSL "$base_rclone/$ver/SHA256SUMS" -o "$tmp_rclone/SHA256SUMS"
      if ! (cd "$tmp_rclone" && grep -E "  $deb\$" SHA256SUMS | sha256sum -c --status); then
        rm -rf "$tmp_rclone"; mal "el rclone descargado no coincide con su SHA256SUMS: no lo instalo"; exit 1
      fi
      "${APT[@]}" install -y "$tmp_rclone/$deb"
      rm -rf "$tmp_rclone"
    fi
    nueva_bastante || { mal "no hay un rclone de 1.56 o más nuevo: sin él no se conecta Google Drive"; exit 1; }
    bien "rclone listo ($(rclone version 2>/dev/null | head -1))" ;;

  *) mal "pieza desconocida: docker, caddy, cortafuegos, swap o rclone"; exit 2 ;;
esac
