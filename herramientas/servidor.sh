#!/usr/bin/env bash
# Publicar una app del estudio en SU servidor, una orden cada vez.
#
#   bash servidor.sh <alias> mirar                    qué hay en el servidor (no cambia nada)
#   bash servidor.sh <alias> instalar docker|caddy|cortafuegos [--abrir 8080,9000 | --cerrar-los-demas]   sólo lo que falte
#   bash servidor.sh <alias> preparar <app> [--memoria 256m] [--cpus 0.5]
#   bash servidor.sh <alias> publicar <app>           git push de la rama actual a main; la levanta
#   bash servidor.sh <alias> env <app> desde-ejemplo|generar|poner|hay|claves [CLAVE] [n]
#   bash servidor.sh <alias> reconstruir <app>        la levanta otra vez (tras escribir su .env)
#   bash servidor.sh <alias> sitio <app> <dominio> [--contenedor N --dir D --red R]
#   bash servidor.sh <alias> estado <app>             en qué quedó y lo último que dijo
#   bash servidor.sh <alias> quitar <app> [--borrar-datos]
#
# <alias> es el de ~/.ssh/config que dejó «Agregar mi servidor» en el hub: la
# dirección y la llave viven ahí, no aquí. Lo de cada orden en el servidor
# está en `servidor/` de este kit, que se sube antes de usarlo.
#
# 🔴 La lanza la sesión de publicar del hub, y cada llamada es un permiso que
# ella aprueba: por eso una orden hace una cosa con nombre. Nada de aquí lee
# ni enseña el .env: `env poner` lo pide en una ventana aparte.
set -euo pipefail

KIT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
RAIZ=${ESTUDIO_SERVIDOR_RAIZ:-/srv/estudio}
alias_="${1:-}"; orden="${2:-}"
shift 2 || { sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }

[[ "$alias_" =~ ^[a-z0-9][a-z0-9._-]{0,63}$ ]] || { echo "✗ «$alias_» no es un alias de ~/.ssh/config" >&2; exit 2; }
[[ "$RAIZ" =~ ^/[A-Za-z0-9/._-]+$ ]] || { echo "✗ ESTUDIO_SERVIDOR_RAIZ no es una ruta absoluta limpia" >&2; exit 2; }

SSH=(ssh -o BatchMode=yes -o ConnectTimeout=15 -o StrictHostKeyChecking=accept-new)

# Comillas simples de POSIX para cada argumento: lo que viaja es texto que la
# shell del servidor vuelve a partir (regla dura 10 del hub).
q() { printf "'%s'" "${1//\'/\'\\\'\'}"; }
remoto() {
  local linea="ESTUDIO_RAIZ=$(q "$RAIZ")" a
  for a in "$@"; do linea+=" $(q "$a")"; done
  "${SSH[@]}" "$alias_" "$linea"
}
app_valida() { [[ "${1:-}" =~ ^[a-z0-9][a-z0-9-]{0,39}$ ]] || { echo "✗ «${1:-}» no sirve como nombre de app" >&2; exit 2; }; }

# Sube `servidor/` del kit a <raíz>/_kit: así lo que corre allí es de esta versión.
subir() {
  tar -C "$KIT/servidor" -cf - . | "${SSH[@]}" "$alias_" \
    "mkdir -p $(q "$RAIZ/_kit") && chmod 700 $(q "$RAIZ") && tar -C $(q "$RAIZ/_kit") -xf -"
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
    subir
    # Lo que dice el gancho del servidor llega aquí con «remote:» delante.
    GIT_SSH_COMMAND="${SSH[*]}" git push "$alias_:$RAIZ/$1/repo.git" "HEAD:refs/heads/main"
    remoto bash -c 'cut -d" " -f2- "$0/estado"' "$RAIZ/$1" ;;
  env)
    app_valida "${1:-}"
    if [[ "${2:-}" == poner && ! -t 0 ]]; then
      # 🔴 Un valor que sólo tiene ella (la llave de un servicio): Claude no
      # lo ve. Sin terminal (la de Claude no lo es) se abre una ventana aparte
      # de tmux donde ella lo pega; Claude mira después con `hay`.
      if [[ -n "${TMUX:-}" ]] && command -v tmux >/dev/null; then
        tmux new-window -n "valor-${3:-}" "bash $(q "$0") $(q "$alias_") env $(q "$1") poner $(q "${3:-}") </dev/tty; echo; echo 'Puedes cerrar esta ventana.'; sleep 5"
        echo "· abrí la ventana «valor-${3:-}»: ella pega ahí el valor. Comprueba después con: env $1 hay ${3:-}"
        exit 0
      fi
      echo "✗ para poner un valor hace falta una terminal: se lo pide a ella en una ventana de tmux" >&2; exit 1
    fi
    if [[ "${2:-}" == poner ]]; then
      IFS= read -r -s -p "Pega el valor de ${3:-} y pulsa Enter (no se verá): " valor; echo
      [[ -n "$valor" ]] || { echo "✗ no escribiste nada: no se cambia nada" >&2; exit 1; }
      subir
      printf '%s\n' "$valor" | remoto bash "$RAIZ/_kit/env.sh" "$@"
      exit 0
    fi
    subir; remoto bash "$RAIZ/_kit/env.sh" "$@" ;;
  reconstruir)
    app_valida "${1:-}"; subir; remoto bash "$RAIZ/_kit/construir.sh" "$1" ;;
  sitio)
    app_valida "${1:-}"; subir; remoto bash "$RAIZ/_kit/sitio.sh" "$@" ;;
  estado)
    app_valida "${1:-}"
    remoto bash -c 'cut -d" " -f2- "$0/estado" 2>/dev/null || echo "no está en este servidor"; tail -n 20 "$0/ultimo.log" 2>/dev/null; true' "$RAIZ/$1" ;;
  quitar)
    app_valida "${1:-}"; subir; remoto bash "$RAIZ/_kit/quitar-app.sh" "$@" ;;
  *)
    echo "✗ orden desconocida: mirar, instalar, preparar, publicar, env, reconstruir, sitio, estado o quitar" >&2; exit 2 ;;
esac
