#!/usr/bin/env bash
# La puerta pública de una app: UN servicio suyo, UN puerto, abierto a internet.
#
#   bash puertos.sh <app> lista                  la que tiene, o «ninguna»
#   bash puertos.sh <app> abrir <servicio> <N>   la apunta (después, construir.sh la levanta)
#   bash puertos.sh <app> cerrar <servicio> <N>  la quita y para ese servicio
#
# 🔴 Existe para un caso: un servicio que termina su propio TLS (mTLS, por
# ejemplo) y no puede ir detrás del proxy. Lo decide ELLA con la tarjeta
# «confirmar» del estudio (C-0549 del hub), y desde el chat sólo se llega aquí
# con ese sí a ESE servicio y ESE puerto: nunca «para probar».
#
# Lo que se apunta es `<raíz>/<app>/puertos-publicos`, de root y en 600, con
# una línea «servicio N/tcp». Está fuera de app/, donde ningún contenedor
# puede montar (construir.sh revisa con --carpeta app/), y revisar_compose.py
# lo lee fallando cerrado.
#
# 🔴 Sin ufw: Docker publica sus puertos POR ENCIMA del cortafuegos, así que
# una regla no abre ni cierra nada de esto; abriría el puerto a todo lo demás
# del servidor, y borrarla al cerrar pisaría una que ya tuviera su admin.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/comun.sh"

app="${1:-}"; sub="${2:-}"; servicio="${3:-}"; n="${4:-}"
validar_app "$app"
d=$(carpeta_app "$app")
[[ -d "$d" ]] || { mal "la app «$app» no está preparada en este servidor"; exit 1; }
archivo="$d/puertos-publicos"

# La que tiene ahora, o nada. Un enlace o algo raro no se lee ni se pisa.
actual() {
  if [[ -L "$archivo" || ( -e "$archivo" && ! -f "$archivo" ) ]]; then
    mal "$archivo no es un archivo normal: no se toca (míralo a mano)"; exit 1
  fi
  [[ -f "$archivo" ]] && cat "$archivo" || true
}

validar_puerta() {
  [[ "$servicio" =~ ^[a-z0-9][a-z0-9_.-]{0,62}$ ]] || {
    mal "«$servicio» no sirve como servicio: el nombre que tiene en su compose.yaml (minúsculas, números, _ . -)"; exit 2; }
  [[ "$n" =~ ^[1-9][0-9]{3,4}$ ]] && (( n >= 1024 && n <= 65535 )) || {
    mal "«$n» no sirve: un puerto entre 1024 y 65535"; exit 2; }
  # Los de 8100 a 8999 son los de las apps del estudio, sólo en 127.0.0.1.
  (( n < 8100 || n > 8999 )) || { mal "del 8100 al 8999 son de las apps del estudio: elige otro"; exit 2; }
}

case "$sub" in
  lista)
    linea=$(actual)
    if [[ -n "$linea" ]]; then echo "$linea (abierta a internet)"; else echo "ninguna"; fi ;;

  abrir)
    validar_puerta
    linea=$(actual)
    if [[ "$linea" == "$servicio $n/tcp" ]]; then
      bien "la puerta de «$servicio» en $n/tcp ya estaba apuntada"; exit 0
    fi
    if [[ -n "$linea" ]]; then
      mal "esta app ya tiene una puerta pública ($linea) y sólo puede tener una: ciérrala antes (puerto $app cerrar …)"; exit 3
    fi
    for otro in "$RAIZ"/*/puertos-publicos; do
      [[ -f "$otro" && "$otro" != "$archivo" ]] || continue
      if grep -qE " $n/tcp$" "$otro"; then
        mal "el $n ya es la puerta pública de la app «$(basename "$(dirname "$otro")")»: elige otro"; exit 3
      fi
    done
    if command -v ss >/dev/null; then
      if [[ -n "$(ss -ltnH "sport = :$n" 2>/dev/null)" ]]; then
        mal "el $n está ocupado: ya escucha otro programa en este servidor. Elige otro"; exit 3
      fi
    else
      nota "sin ss no puedo mirar si el $n está libre: si no lo está, Docker lo dirá al levantarla"
    fi
    # Al lado y renombrado: nunca queda a medias. umask: de root y en 600.
    umask 077
    tmp=$(mktemp "$d/.puertos-publicos.XXXXXX")
    printf '%s %s/tcp\n' "$servicio" "$n" > "$tmp"
    chmod 600 "$tmp"
    mv -f "$tmp" "$archivo"
    bien "puerta pública apuntada: «$servicio» en $n/tcp, abierta a cualquiera en internet"
    nota "se abre de verdad al levantarla (reconstruir $app), si su compose cumple las condiciones"
    nota "si su proveedor tiene un cortafuegos en su panel, el $n/tcp también hay que abrirlo allí" ;;

  cerrar)
    validar_puerta
    linea=$(actual)
    if [[ -z "$linea" ]]; then
      nota "esta app no tiene ninguna puerta pública"; exit 0
    fi
    [[ "$linea" == "$servicio $n/tcp" ]] || { mal "la puerta de esta app es «$linea», no «$servicio $n/tcp»: no se cierra nada"; exit 1; }
    rm -f -- "$archivo"
    # Quitar la línea no cierra el puerto: Docker lo publica mientras viva el
    # contenedor. Se paran y se borran los de ESE servicio de ESTA app, por
    # sus etiquetas exactas y de uno en uno por id (regla dura 12 del hub):
    # nada en lote, y ni `down` ni otro servicio. Sus volúmenes no se tocan.
    if command -v docker >/dev/null; then
      ids=$(docker ps -aq --filter "label=com.docker.compose.project=estudio-$app" \
                         --filter "label=com.docker.compose.service=$servicio")
      for id in $ids; do
        [[ "$id" =~ ^[0-9a-f]{12,64}$ ]] || continue
        docker stop "$id" >/dev/null
        docker rm "$id" >/dev/null
      done
    fi
    bien "puerta de «$servicio» cerrada: $n/tcp ya no está abierto y «$servicio» está parado"
    nota "para volver a levantar la app, quita antes ese puerto de su compose.yaml: sin la puerta, no pasa la revisión" ;;

  *) mal "puerto <app> lista | abrir <servicio> <N> | cerrar <servicio> <N>"; exit 2 ;;
esac
