#!/usr/bin/env bash
# La puerta pública de una app: UN servicio suyo, UN puerto, abierto a internet.
#
#   bash puertos.sh <app> lista                  la que tiene, o «ninguna»
#   bash puertos.sh <app> abrir <servicio> <N>   la apunta (después, construir.sh la levanta)
#   bash puertos.sh <app> cerrar <servicio> <N>  para lo suyo que publique N y, si cerró, la quita
#   bash puertos.sh <app> certificado --dominio <d> --uid <N>
#                                                una CA propia y el certificado del servidor,
#                                                hechos aquí; sólo sale el de la CA (público)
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
# Lo que cambia algo, dentro del cerrojo de la app (comun.sh): un push no
# puede cambiar app/ entre lo que se comprueba aquí y lo que se escribe.
[[ "$sub" == lista ]] || tomar_cerrojo "$d" "$app"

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
    # «web» va detrás del proxy, en 127.0.0.1: la puerta pública es de otro.
    # (Cerrar sí lo admite: la puerta es su puerto, se llame como se llame.)
    [[ "$servicio" != web ]] || { mal "«web» es el servicio que va detrás del proxy: la puerta pública es para otro"; exit 2; }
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
    # 🔴 Primero lo que de verdad la abre: los contenedores. La línea se
    # borra AL FINAL y sólo si se cerró; si no, sigue diciendo que está
    # abierta, que es la verdad. Se paran los de ESTE proyecto y nada más:
    # los del servicio apuntado (si es ése) y cualquiera suyo que publique N,
    # haya línea o no. Por id, de uno en uno (regla dura 12 del hub).
    command -v docker >/dev/null || { mal "no hay Docker en el servidor: no puedo pararla"; exit 1; }
    # La puerta es su puerto: si la apuntada es la del N, es ésta aunque el
    # nombre que se dio sea otro, y se paran los de SU servicio.
    suya=""
    if [[ "$linea" == *" $n/tcp" ]]; then
      suya=${linea% *}
      [[ "$suya" == "$servicio" ]] || nota "la puerta del $n es de «$suya», no de «$servicio»: cierro ésa"
      servicio=$suya
    fi
    ids=""
    if [[ -n "$suya" ]]; then
      ids+=$(docker ps -aq --filter "label=com.docker.compose.project=estudio-$app" \
                           --filter "label=com.docker.compose.service=$servicio")$'\n'
    fi
    ids+=$(docker ps -q --filter "label=com.docker.compose.project=estudio-$app" --filter "publish=$n")
    vistos=" "; fallo=0
    for id in $ids; do
      [[ "$id" =~ ^[0-9a-f]{12,64}$ && "$vistos" != *" $id "* ]] || continue
      vistos+="$id "
      if ! docker stop "$id" >/dev/null || ! docker rm "$id" >/dev/null; then
        mal "no pude parar el contenedor $id"; fallo=1
      fi
    done
    (( fallo == 0 )) || { mal "la puerta sigue apuntada como abierta: vuelve a intentarlo, o míralo a mano"; exit 1; }
    # Pararlo no es haberlo cerrado: se mide (regla dura 17 del hub).
    if command -v ss >/dev/null; then
      if [[ -n "$(ss -ltnH "sport = :$n" 2>/dev/null)" ]]; then
        mal "el $n/tcp sigue escuchando en este servidor (otro programa o un contenedor que no es de esta app): no está cerrado"
        exit 1
      fi
    else
      nota "sin ss no puedo comprobar que el $n ya no escucha"
    fi
    if [[ -n "$suya" ]]; then
      rm -f -- "$archivo"
      bien "puerta de «$servicio» cerrada: $n/tcp ya no está abierto y «$servicio» está parado"
      nota "para volver a levantar la app, quita antes de su compose.yaml el servicio público (o su puerto y su montaje de certs): sin la puerta, no pasa la revisión"
    else
      bien "$n/tcp ya no está abierto"
      if [[ -n "$linea" ]]; then nota "la puerta apuntada de esta app es otra ($linea): ésa sigue como estaba"
      else nota "esta app no tenía ninguna puerta pública apuntada"; fi
    fi ;;

  certificado)
    # 🔴 Los certificados no viajan en el repositorio: se hacen aquí, y las
    # llaves privadas no salen nunca. Sale sólo el de la CA, que es público y
    # es el que va en la configuración del cliente (el coche, p. ej.).
    shift 2
    dominio=""; uid=""
    while [[ $# -gt 0 ]]; do
      # Una opción sin su valor se dice y se sale: `shift 2` no podría y
      # el bucle no acabaría nunca.
      [[ $# -ge 2 ]] || { mal "$1 sin valor"; exit 2; }
      case "$1" in
        --dominio) dominio="$2" ;;
        --uid) uid="$2" ;;
        *) mal "opción desconocida: $1"; exit 2 ;;
      esac
      shift 2
    done
    # Fuera de app/ (último ajuste de la 0.19): así la llave no está ni en el
    # checkout ni en el contexto de ningún build. El servicio público la monta
    # de aquí, de sólo lectura, y es la única ruta de fuera que se le admite.
    certs="$d/certs"; ca_dir="$d/ca"
    # 🔴 Antes de nada: ningún enlace ni nada raro donde se va a escribir o
    # leer. Root escribiría (y chown cambiaría) a través de un enlace que
    # llegó con el código.
    # Cada trozo de la ruta, bajo el cerrojo: ninguno es un enlace.
    for x in "$d" "$certs" "$ca_dir"; do
      [[ ! -L "$x" ]] || { mal "$x es un enlace: no se toca"; exit 1; }
      [[ ! -e "$x" || -d "$x" ]] || { mal "$x no es una carpeta: no se toca"; exit 1; }
    done
    for x in "$certs/ca.crt" "$certs/servidor.crt" "$certs/servidor.key" "$ca_dir/ca.key" "$ca_dir/ca.srl"; do
      [[ ! -L "$x" ]] || { mal "$x es un enlace: no se toca"; exit 1; }
      [[ ! -e "$x" || -f "$x" ]] || { mal "$x no es un archivo normal: no se toca"; exit 1; }
    done
    dominio=$(tr 'A-Z' 'a-z' <<<"$dominio")
    [[ "$dominio" =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$ ]] || {
      mal "--dominio: el nombre con el que se conecta el cliente, p. ej. telemetria.tudominio.com"; exit 2; }
    # El uid del servicio, no el de una persona del servidor: si existe en
    # su /etc/passwd (`ubuntu`, p. ej.), esa persona tendría la llave.
    [[ "$uid" =~ ^[1-9][0-9]{3,4}$ ]] && (( uid >= 1000 && uid <= 65534 )) || {
      mal "--uid: el uid del servicio público (el de su user:), entre 1000 y 65534"; exit 2; }
    quien=$(awk -F: -v u="$uid" '$3 == u {print $1; exit}' "${ESTUDIO_PASSWD:-/etc/passwd}" 2>/dev/null || true)
    [[ -z "$quien" ]] || { mal "el uid $uid es de «$quien», un usuario de este servidor: usa otro en su user: (p. ej. 10001)"; exit 2; }
    command -v openssl >/dev/null || { mal "falta openssl en el servidor"; exit 1; }
    leer_ca() {
      # Sin seguir enlaces: se abre con O_NOFOLLOW y se lee eso mismo.
      python3 - "$certs/ca.crt" <<'LEER'
import os, stat, sys
fd = os.open(sys.argv[1], os.O_RDONLY | os.O_NOFOLLOW)
with os.fdopen(fd, "rb") as f:
    if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
        sys.exit("✗ ca.crt no es un archivo normal")
    datos = f.read(20000).decode("ascii", "replace")
if "PRIVATE" in datos or "-----BEGIN CERTIFICATE-----" not in datos:
    sys.exit("✗ ca.crt no es un certificado")
sys.stdout.write(datos)
LEER
    }
    hechos=0
    for x in "$certs/ca.crt" "$certs/servidor.crt" "$certs/servidor.key" "$ca_dir/ca.key"; do
      [[ -e "$x" ]] && hechos=$((hechos + 1))
    done
    if (( hechos == 4 )); then
      nota "ya tenía sus certificados: no se pisan. El de la CA, para la configuración del cliente:"
      leer_ca; exit
    elif (( hechos > 0 )); then
      mal "hay certificados a medias en $certs o $ca_dir: no se pisan; míralo a mano"; exit 3
    fi
    umask 077
    tmp=$(mktemp -d "$d/.certificado.XXXXXX")
    nuevos=()
    # Si algo falla a medias (el chown, p. ej.), no se deja nada escrito.
    limpiar() { rm -rf -- "$tmp"; (( ${#nuevos[@]} == 0 )) || rm -f -- "${nuevos[@]}"; }
    trap 'limpiar' EXIT
    # EC P-256: lo que piden los receptores con mTLS más comunes.
    openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 3650 \
      -subj "/CN=CA de $app (estudio)" -keyout "$tmp/ca.key" -out "$tmp/ca.crt" \
      -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign" 2>/dev/null
    openssl req -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -subj "/CN=$dominio" \
      -keyout "$tmp/servidor.key" -out "$tmp/servidor.csr" 2>/dev/null
    printf 'subjectAltName=DNS:%s\nextendedKeyUsage=serverAuth\nbasicConstraints=critical,CA:FALSE\n' "$dominio" > "$tmp/ext"
    openssl x509 -req -in "$tmp/servidor.csr" -CA "$tmp/ca.crt" -CAkey "$tmp/ca.key" -CAcreateserial \
      -days 825 -extfile "$tmp/ext" -out "$tmp/servidor.crt" 2>/dev/null
    mkdir -p "$ca_dir" "$certs"
    chmod 700 "$ca_dir"
    nuevos=("$ca_dir/ca.key" "$certs/ca.crt" "$certs/servidor.crt" "$certs/servidor.key")
    install -m 600 "$tmp/ca.key" "$ca_dir/ca.key"
    install -m 644 "$tmp/ca.crt" "$certs/ca.crt"
    install -m 644 "$tmp/servidor.crt" "$certs/servidor.crt"
    install -m 640 "$tmp/servidor.key" "$certs/servidor.key"
    # De root, y del GRUPO del servicio público (su `user: "N:N"`): él la lee
    # por el grupo y no puede cambiarla ni sus permisos; nadie más entra en la
    # carpeta (750). `-h`: nunca a través de un enlace.
    if ! chgrp -h "$uid" "$certs/servidor.key" "$certs"; then
      mal "no pude darle la llave al grupo $uid: no queda nada escrito"; exit 1
    fi
    chmod 750 "$certs"
    nuevos=()
    bien "certificados de $dominio hechos en el servidor (la llave no sale de ahí)"
    nota "en su compose, el servicio público monta exactamente: $certs:/certs:ro (dentro, /certs/servidor.crt y /certs/servidor.key)"
    nota "el de la CA, para la configuración del cliente (es público):"
    leer_ca ;;

  *) mal "puerto <app> lista | abrir <servicio> <N> | cerrar <servicio> <N> | certificado --dominio <d> --uid <N>"; exit 2 ;;
esac
