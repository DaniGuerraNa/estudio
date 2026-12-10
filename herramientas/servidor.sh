#!/usr/bin/env bash
# Publicar una app del estudio en SU servidor, una orden cada vez.
#
#   bash servidor.sh <alias> mirar                    qué hay en el servidor (no cambia nada)
#   bash servidor.sh <alias> instalar docker|caddy|cortafuegos [--abrir 8080,9000 | --cerrar-los-demas]   sólo lo que falte
#   bash servidor.sh <alias> preparar <app> [--memoria 256m] [--cpus 0.5]
#   bash servidor.sh <alias> publicar <app> [--desde-cero]   git push de la rama actual a main; la levanta
#   bash servidor.sh <alias> env <app> desde-ejemplo|generar|poner|fijar|hay|claves [CLAVE] [n|valor]   (poner: --stdin si lo manda el estudio)
#   bash servidor.sh <alias> reconstruir <app>        la levanta otra vez (tras escribir su .env)
#   bash servidor.sh <alias> sitio <app> <dominio>|--prueba [--contenedor N --dir D --red R]
#   bash servidor.sh <alias> estado <app>             en qué quedó y lo último que dijo
#   bash servidor.sh <alias> respaldo <app> ahora|programar|estado|lista|restaurar <copia>|adoptar --proyecto <compose>
#   bash servidor.sh <alias> dns <dominio>            qué registro poner en el panel de su dominio, y si ya apunta
#   bash servidor.sh <alias> quitar <app> [--borrar-datos]
#   bash servidor.sh <alias> puerto <app> lista | abrir <servicio> <N> | cerrar <servicio> <N>
#                                                     la puerta pública de UN servicio (abrir: con su sí a esa puerta)
#   bash servidor.sh <alias> puerto <app> certificado --dominio <d> --uid <N>   sus certificados, hechos allí
#
# <alias> es el de ~/.ssh/config que dejó «Agregar mi servidor» en el chat
# del estudio: la dirección y la llave viven ahí, no aquí. Lo de cada orden en
# el servidor está en `servidor/` de este kit, que se sube antes de usarlo.
#
# 🔴 La lanza Claude en el chat del estudio (decisión 483 del hub), y sólo
# entra si ella abrió el permiso de ESE servidor con su clic: antes de cada
# orden se le pregunta al estudio (`estudio.py permiso-servidor`). A mano, en
# una terminal de verdad, no se pregunta: quien teclea ya decide. Nada de aquí
# lee ni enseña el .env: `env poner` lee el valor de stdin, sin eco.
set -euo pipefail

KIT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
RAIZ=${ESTUDIO_SERVIDOR_RAIZ:-/srv/estudio}
alias_="${1:-}"; orden="${2:-}"
shift 2 || { sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }

[[ "$alias_" =~ ^[a-z0-9][a-z0-9._-]{0,63}$ ]] || { echo "✗ «$alias_» no es un alias de ~/.ssh/config" >&2; exit 2; }
[[ "$RAIZ" =~ ^/[A-Za-z0-9/._-]+$ ]] || { echo "✗ ESTUDIO_SERVIDOR_RAIZ no es una ruta absoluta limpia" >&2; exit 2; }

# Sin túneles, sin orden local y sin proxy, diga lo que diga ~/.ssh/config:
# a su servidor se va derecho y a nada más.
SSH=(ssh -T -o BatchMode=yes -o ConnectTimeout=15 -o StrictHostKeyChecking=accept-new -o ControlMaster=no -o ControlPath=none
     -o ClearAllForwardings=yes -o PermitLocalCommand=no -o ProxyCommand=none)

# Comillas simples de POSIX para cada argumento: lo que viaja es texto que la
# shell del servidor vuelve a partir (regla dura 10 del hub).
q() { printf "'%s'" "${1//\'/\'\\\'\'}"; }
remoto() {
  local linea="ESTUDIO_RAIZ=$(q "$RAIZ")" a
  for a in "$@"; do linea+=" $(q "$a")"; done
  "${SSH[@]}" "$alias_" "$linea"
}
# 🔴 El cerrojo: sin una persona en la terminal, sólo con el permiso que abrió
# su clic, para este alias y esta orden. Borrar los datos, nunca desde el chat.
# Dentro de un turno (ESTUDIO_TURNO) no vale una terminal: una pty se fabrica
# (`script -qc …`) y no es una persona tecleando.
if [[ ! -t 0 || -n "${ESTUDIO_TURNO:-}" ]]; then
  # Restaurar una copia o adoptar la app vieja pisan o paran algo suyo: piden
  # su sí a ESO (estudio.py confirmar), no les basta el de publicar.
  que_pide="$orden"; detalle=()
  [[ "$orden" == respaldo && "${2:-}" =~ ^(restaurar|adoptar)$ ]] && que_pide="respaldo-$2"
  # 🔴 La app de la orden, SIEMPRE que la lleve (sexta revisión): el permiso
  # es de un servidor, y con el de un proyecto se entraba en la app de otro.
  # Sólo mirar, instalar y dns no son de una app.
  case "$orden" in
    mirar|instalar|dns) ;;
    *) detalle=(--app="${1:-}") ;;
  esac
  # Adoptar, atado al proyecto de compose de su sí.
  [[ "$que_pide" == respaldo-adoptar ]] && detalle+=(--compose="${4:-}")
  # La puerta pública: abrirla pide su sí a ESA puerta, así que al estudio
  # se le dice cuál (la app, el servicio y el puerto, tal cual van a ir).
  # Con `=`: un valor que empieza por «-» (las opciones de certificado) no
  # se toma por otra opción.
  if [[ "$orden" == puerto ]]; then
    que_pide="puerto-${2:-}"
    [[ "${2:-}" == certificado ]] || detalle+=(--servicio="${3:-}" --puerto="${4:-}")
  fi
  "${ESTUDIO_PYTHON:-python3}" "$KIT/herramientas/estudio.py" permiso-servidor "$alias_" "$que_pide" \
    ${detalle[@]+"${detalle[@]}"} || exit 1
  for a in "$@"; do
    [[ "$a" != --borrar-datos ]] || { echo "✗ borrar los datos de su app no se hace desde el chat: lo hace ella a mano en una terminal" >&2; exit 1; }
  done
fi

app_valida() { [[ "${1:-}" =~ ^[a-z0-9][a-z0-9-]{0,39}$ ]] || { echo "✗ «${1:-}» no sirve como nombre de app" >&2; exit 2; }; }

# Sube `servidor/` del kit a <raíz>/_kit: así lo que corre allí es de esta versión.
# 🔴 De root y sin el dueño de aquí: root lo ejecuta, y con el uid de esta
# máquina (el 1000) quedaría a nombre del primer usuario del VPS (`ubuntu` en
# muchas imágenes), que podría cambiarlo. Medido el 28-nov con el claude real:
# sin `--no-same-owner`, un servidor que no tiene ese uid ni lo desempaqueta.
subir() {
  tar -C "$KIT/servidor" --exclude=__pycache__ --owner=0 --group=0 --numeric-owner -cf - . | "${SSH[@]}" "$alias_" \
    "mkdir -p $(q "$RAIZ/_kit") && chmod 700 $(q "$RAIZ") && tar -C $(q "$RAIZ/_kit") --no-same-owner -xf -"
}

case "$orden" in
  mirar)
    "${SSH[@]}" "$alias_" "ESTUDIO_RAIZ=$(q "$RAIZ") bash -s" < "$KIT/servidor/mirar.sh" ;;
  instalar)
    subir; remoto bash "$RAIZ/_kit/instalar.sh" "$@" ;;
  preparar)
    app_valida "${1:-}"; subir; remoto bash "$RAIZ/_kit/preparar-app.sh" "$@" ;;
  publicar)
    app_valida "${1:-}"
    git rev-parse --is-inside-work-tree >/dev/null 2>&1 || { echo "✗ esto se corre en la carpeta del proyecto" >&2; exit 1; }
    if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
      echo "✗ hay cambios sin guardar en git: haz commit antes de publicar (se publica lo guardado)" >&2; exit 1
    fi
    # El repositorio del servidor es sólo el destino: la fuente es su
    # proyecto. Si allí hay otra historia (quitó la app y la rehizo, medido
    # en un VPS real el 28-nov), no se fuerza a ciegas —podría ser otra app
    # con el mismo nombre—: se dice, y `--desde-cero` la reemplaza. El .env
    # y datos/ no están en git: siguen.
    forzar=""
    case "${2:-}" in
      "") ;;
      --desde-cero) forzar=+ ;;
      *) echo "✗ publicar <app> [--desde-cero]" >&2; exit 2 ;;
    esac
    subir
    # Los ganchos de esta versión antes de cada push: una app preparada con
    # una anterior recibe así el pre-receive, que rechaza en git lo que no
    # se puede publicar.
    remoto bash "$RAIZ/_kit/ganchos.sh" "$1"
    # Lo que dice el gancho del servidor llega aquí con «remote:» delante.
    salida=$(mktemp)
    if ! GIT_SSH_COMMAND="${SSH[*]}" git push "$alias_:$RAIZ/$1/repo.git" "${forzar}HEAD:refs/heads/main" 2>&1 | tee "$salida"; then
      if [[ -z "$forzar" ]] && grep -qE "non-fast-forward|fetch first|\[rejected\]" "$salida"; then
        rm -f "$salida"
        echo "✗ en tu servidor ya hay una versión de «$1» que no sale de este proyecto: la quitaste y rehiciste el proyecto, o es otra app con el mismo nombre." >&2
        echo "  Si es esta misma app: publicar $1 --desde-cero la reemplaza, sin tocar su .env ni sus datos." >&2
        echo "  Si es otra: ponle otro nombre. --desde-cero arrancaría la nueva sobre los datos de la otra." >&2
        exit 3
      fi
      rm -f "$salida"; exit 1
    fi
    rm -f "$salida"
    # Su GitHub, si el proyecto ya tiene uno: la copia del código fuera de su
    # computadora (lo eligió ella). El despliegue sigue yendo directo a su
    # servidor; esto es aparte y nunca lo frena ni se fuerza.
    gh=$(git config --get-regexp '^remote\.[^.]+\.(push)?url$' 2>/dev/null \
         | awk '$2 ~ /github\.com[:\/]/ {sub(/^remote\./, "", $1); sub(/\.(push)?url$/, "", $1); print $1; exit}' || true)
    rama=$(git symbolic-ref --short -q HEAD || true)
    # A la rama que sigue allí (su `master` local puede ir a `main`), o a la suya.
    sigue=$(git rev-parse --abbrev-ref --symbolic-full-name '@{upstream}' 2>/dev/null || true)
    [[ -n "$gh" && "$sigue" == "$gh/"* ]] && rama_gh=${sigue#"$gh/"} || rama_gh=$rama
    if [[ -n "$gh" && -n "$rama" ]]; then
      if GIT_TERMINAL_PROMPT=0 GIT_SSH_COMMAND="ssh -o BatchMode=yes -o ConnectTimeout=15" \
           timeout 90 git push -q "$gh" "HEAD:refs/heads/$rama_gh" >/dev/null 2>&1; then
        echo "· también guardado en su GitHub ($gh, rama $rama_gh)"
      else
        echo "· no se pudo guardar en su GitHub ($gh): la app sí está publicada. Si su GitHub tiene cambios que este proyecto no, o pide entrar de nuevo, díselo en llano"
      fi
    fi
    remoto bash -c 'cut -d" " -f2- "$0/estado"' "$RAIZ/$1" ;;
  env)
    app_valida "${1:-}"
    if [[ "${2:-}" == poner ]]; then
      # 🔴 Un valor que sólo tiene ella (la llave de un servicio): Claude no
      # lo ve. Lo pega en la tarjeta «valor» del chat y el estudio lo manda
      # aquí por stdin (`--stdin`); a mano, se teclea sin eco. Sin ninguna de
      # las dos cosas no se lee nada: Claude no puede «pegarlo» por ella.
      # `--stdin` es del estudio (la tarjeta «valor»), que llama sin
      # ESTUDIO_TURNO: Claude, desde su turno, pisaría un secreto de ella.
      if [[ "${4:-}" == --stdin && -z "${ESTUDIO_TURNO:-}" ]]; then
        IFS= read -r valor || true
      elif [[ -t 0 && -z "${ESTUDIO_TURNO:-}" ]]; then
        IFS= read -r -s -p "Pega el valor de ${3:-} y pulsa Enter (no se verá): " valor; echo
      else
        echo "✗ un valor suyo no se pone desde aquí: pídeselo con la tarjeta «valor» del estudio (estudio.py valor --clave ${3:-CLAVE})" >&2; exit 1
      fi
      [[ -n "$valor" ]] || { echo "✗ no llegó ningún valor: no se cambia nada" >&2; exit 1; }
      subir
      printf '%s\n' "$valor" | remoto bash "$RAIZ/_kit/env.sh" "$1" poner "${3:-}"
      exit 0
    fi
    subir; remoto bash "$RAIZ/_kit/env.sh" "$@" ;;
  reconstruir)
    app_valida "${1:-}"; subir; remoto bash "$RAIZ/_kit/construir.sh" "$1" ;;
  sitio)
    app_valida "${1:-}"
    if [[ "${2:-}" == --prueba ]]; then
      # Sin dominio: `<app>.<ip-con-guiones>.sslip.io`, que lleva a su IP. La
      # IP la sabe ~/.ssh/config, no Claude (decisión 482): se arma aquí. Medido
      # con el claude real el 28-nov: sin esto le pedía a ella la IP.
      ip=$(ssh -G "$alias_" 2>/dev/null | awk '$1 == "hostname" {print $2; exit}')
      [[ "$ip" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || {
        echo "✗ su servidor no está dado de alta con una IP (es «${ip:-?}»): la dirección de prueba necesita una; usa su dominio" >&2; exit 1; }
      set -- "$1" "$1.${ip//./-}.sslip.io" "${@:3}"
      echo "· dirección de prueba: https://$2"
    fi
    subir; remoto bash "$RAIZ/_kit/sitio.sh" "$@" ;;
  estado)
    app_valida "${1:-}"
    remoto bash -c 'cut -d" " -f2- "$0/estado" 2>/dev/null || echo "no está en este servidor"; tail -n 20 "$0/ultimo.log" 2>/dev/null; true' "$RAIZ/$1" ;;
  quitar)
    app_valida "${1:-}"; subir; remoto bash "$RAIZ/_kit/quitar-app.sh" "$@" ;;
  puerto)
    # Lo de verdad lo comprueba puertos.sh en el servidor; aquí, que la forma
    # sea ésa antes de entrar.
    app_valida "${1:-}"
    case "${2:-}:$#" in
      lista:2) ;;
      abrir:4|cerrar:4)
        [[ "$3" =~ ^[a-z0-9][a-z0-9_.-]{0,62}$ && "$4" =~ ^[1-9][0-9]{3,4}$ ]] || {
          echo "✗ puerto $1 ${2} <servicio> <N>: el servicio como en su compose.yaml y un puerto de 1024 a 65535" >&2; exit 2; } ;;
      certificado:6)
        [[ "$3" == --dominio && "$4" =~ ^[A-Za-z0-9.-]{3,253}$ && "$5" == --uid && "$6" =~ ^[1-9][0-9]{0,9}$ ]] || {
          echo "✗ puerto $1 certificado --dominio <su dominio> --uid <el uid del servicio, nunca 0>" >&2; exit 2; } ;;
      *) echo "✗ puerto <app> lista | abrir <servicio> <N> | cerrar <servicio> <N> | certificado --dominio <d> --uid <N>" >&2; exit 2 ;;
    esac
    subir; remoto bash "$RAIZ/_kit/puertos.sh" "$@" ;;
  respaldo)
    app_valida "${1:-}"
    sub="${2:-estado}"
    case "$sub" in
      ahora|estado|lista)
        subir; remoto python3 "$RAIZ/_kit/respaldo.py" "$sub" "$1" ;;
      programar)
        # Cada noche a las 3:30 de SU hora (la de esta computadora), dicha en
        # UTC al servidor: los VPS suelen ir en UTC, y las 3:30 UTC son su tarde.
        utc=$("${ESTUDIO_PYTHON:-python3}" - <<'HORA'
from datetime import datetime, timezone
local = datetime.now().astimezone().replace(hour=3, minute=30, second=0, microsecond=0)
print(local.astimezone(timezone.utc).strftime("%H:%M"))
HORA
)
        subir; remoto python3 "$RAIZ/_kit/respaldo.py" programar "$1" --utc "$utc" ;;
      restaurar)
        [[ "${3:-}" =~ ^[a-z0-9-]+-[0-9]{8}T[0-9]{6}Z-[a-z-]+\.tar\.gz$ ]] || {
          echo "✗ respaldo $1 restaurar <copia>: el nombre de una copia (respaldo $1 lista)" >&2; exit 2; }
        subir; remoto python3 "$RAIZ/_kit/respaldo.py" restaurar "$1" "$3" ;;
      adoptar)
        [[ "${3:-}" == --proyecto && "${4:-}" =~ ^[a-z0-9][a-z0-9_-]{0,63}$ ]] || {
          echo "✗ respaldo $1 adoptar --proyecto <su proyecto de compose> (lo enseña mirar)" >&2; exit 2; }
        subir; remoto python3 "$RAIZ/_kit/respaldo.py" adoptar "$1" --proyecto "$4" ;;
      *) echo "✗ respaldo <app> ahora|programar|estado|lista|restaurar <copia>|adoptar --proyecto <compose>" >&2; exit 2 ;;
    esac ;;
  dns)
    # Lo que tiene que poner en el panel de su dominio. La IP sale de
    # ~/.ssh/config (decisión 482): ni ella la teclea ni Claude la apunta.
    dominio=$(tr 'A-Z' 'a-z' <<<"${1:-}")
    [[ "$dominio" =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$ ]] || {
      echo "✗ dns <dominio>: p. ej. midominio.com o app.midominio.com" >&2; exit 2; }
    ip=$(ssh -G "$alias_" 2>/dev/null | awk '$1 == "hostname" {print $2; exit}')
    [[ "$ip" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || { echo "✗ su servidor no está dado de alta con una IP (es «${ip:-?}»)" >&2; exit 1; }
    "${ESTUDIO_PYTHON:-python3}" - "$dominio" "$ip" <<'DNS'
import socket, sys
dominio, ip = sys.argv[1], sys.argv[2]
partes = dominio.split(".")
# «midominio.com» y «midominio.com.mx» son el dominio entero (@); lo de
# delante, un subdominio. Sin lista pública de sufijos: los de dos niveles
# más comunes en sus países.
dos = len(partes) >= 3 and len(partes[-1]) == 2 and partes[-2] in ("com", "net", "org", "gob", "edu", "co", "gov", "nom")
raiz = ".".join(partes[-3:] if dos else partes[-2:])
nombre = "@" if dominio == raiz else dominio[: -len(raiz) - 1]
print(f"En el panel de su dominio ({raiz}), un registro:")
print(f"  Tipo: A    Nombre: {nombre}    Valor: {ip}    TTL: el que venga (o 300)")
if nombre == "@":
    print(f"  (y si quiere que también abra con www: Tipo: A  Nombre: www  Valor: {ip})")
print("  Si su panel pide el nombre completo en vez de «" + nombre + "», es " + dominio + ".")
try:
    ahora = sorted({a[4][0] for a in socket.getaddrinfo(dominio, None, socket.AF_INET)})
except OSError:
    ahora = []
if ip in ahora:
    print(f"✓ {dominio} ya apunta a su servidor: ya se puede hacer sitio <app> {dominio}")
elif ahora:
    print(f"· {dominio} apunta ahora a {', '.join(ahora)}, no a su servidor: falta cambiar ese registro")
else:
    print(f"· {dominio} todavía no apunta a ningún sitio: tras ponerlo suele tardar de minutos a una hora")
DNS
    ;;
  *)
    echo "✗ orden desconocida: mirar, instalar, preparar, publicar, env, reconstruir, sitio, estado, quitar, respaldo, dns o puerto" >&2; exit 2 ;;
esac
