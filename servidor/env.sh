#!/usr/bin/env bash
# El .env de una app, escrito en el servidor SIN leerlo nunca.
#
#   bash env.sh <app> desde-ejemplo        crea las claves que pide .env.ejemplo y aún no están
#   bash env.sh <app> generar <CLAVE> [n]  un valor al azar de n bytes (32), que no sale de aquí
#   bash env.sh <app> poner <CLAVE>        el valor por la entrada estándar (una línea)
#   bash env.sh <app> fijar <CLAVE> <valor> un valor que NO es secreto (su dirección web):
#                                          sólo en una clave vacía, que no está o con su valor
#                                          de .env.ejemplo; nunca pisa uno de ella
#   bash env.sh <app> hay <CLAVE>          «sí» si tiene valor, «no» si no: nunca el valor
#   bash env.sh <app> claves               qué claves tiene, con o sin valor: sin valores
#
# 🔴 Ninguna orden imprime un valor, y el archivo queda en 600. Lo que guarda
# son las llaves de la app: ni el hub ni el estudio ni Claude lo leen (regla
# dura 5 del hub). Se escribe al lado y se renombra: nunca queda a medias.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/comun.sh"

app="${1:-}"; orden="${2:-}"; clave="${3:-}"
validar_app "$app"
d=$(carpeta_app "$app")
[[ -d "$d/app" ]] || { mal "la app «$app» no está preparada"; exit 1; }
# Bajo el cerrojo de la app: construir lee este .env, y no a medio escribir.
tomar_cerrojo "$d" "$app"
f="$d/app/.env"
umask 077
# 🔴 Ni el .env ni el .env.ejemplo pueden ser enlaces: llegan con el código, y
# root escribiría (o leería) a través de ellos otro archivo del servidor.
for e in "$f" "$d/app/.env.ejemplo"; do
  [[ -L "$e" ]] && { mal "$(basename "$e") es un enlace a otro archivo: no se toca (tiene que ser un archivo de verdad)"; exit 1; }
done

validar_clave() {
  [[ "$clave" =~ ^[A-Z_][A-Z0-9_]{0,63}$ ]] || { mal "«$clave» no sirve como clave: MAYÚSCULAS, números y _"; exit 2; }
  ! es_de_compose "$clave" || { mal "«$clave» no va en el .env: cambiaría cómo el servidor lee el compose"; exit 2; }
}

# Sustituye (o añade) CLAVE=valor sin pasar el valor a ningún programa por
# argumento: queda sólo en la memoria de este proceso y en el archivo.
poner_valor() {
  local valor="$1" tmp
  touch "$f"; chmod 600 "$f"
  tmp=$(mktemp "$f.XXXXXX")
  grep -v "^$clave=" "$f" > "$tmp" || true
  printf '%s=%s\n' "$clave" "$valor" >> "$tmp"
  chmod 600 "$tmp"
  mv "$tmp" "$f"
}

case "$orden" in
  desde-ejemplo)
    e="$d/app/.env.ejemplo"
    [[ -f "$e" ]] || { mal "la app no trae .env.ejemplo"; exit 1; }
    touch "$f"; chmod 600 "$f"
    n=0
    while IFS= read -r linea || [[ -n "$linea" ]]; do
      [[ "$linea" =~ ^([A-Z_][A-Z0-9_]*)= ]] || continue
      k="${BASH_REMATCH[1]}"
      if es_de_compose "$k"; then mal "$k (del .env.ejemplo) no se escribe: cambiaría cómo el servidor lee el compose"; continue; fi
      if ! grep -q "^$k=" "$f"; then printf '%s\n' "$linea" >> "$f"; n=$((n + 1)); fi
    done < "$e"
    bien "$n claves nuevas en el .env, con el valor de ejemplo (las de verdad se ponen con generar o poner)" ;;
  generar)
    validar_clave
    n="${4:-32}"; [[ "$n" =~ ^[0-9]{1,3}$ ]] || { mal "n: un número de bytes"; exit 2; }
    poner_valor "$(python3 -c 'import secrets, sys; print(secrets.token_hex(int(sys.argv[1])))' "$n")"
    bien "$clave con un valor nuevo al azar (no se enseña)" ;;
  poner)
    validar_clave
    IFS= read -r valor || true
    [[ -n "${valor:-}" ]] || { mal "no llegó ningún valor: no se cambia nada"; exit 1; }
    poner_valor "$valor"
    bien "$clave puesta (no se enseña)" ;;
  fijar)
    # Lo que no es secreto —ALLOWED_HOSTS, la URL de la app— lo pone Claude,
    # que no puede leer ni escribir el .env (medido con el claude real el
    # 28-nov: sin esto le pedía a ella que pegara su propia dirección). Nunca
    # sobre una clave con valor: ésa puede ser de ella.
    validar_clave
    valor="${4:-}"
    [[ -n "$valor" && "$valor" != *$'\n'* && ${#valor} -le 500 ]] || { mal "fijar: un valor de una línea"; exit 2; }
    # El valor de ejemplo que dejó `desde-ejemplo` sí se cambia: no es de ella.
    ejemplo=""
    [[ -f "$d/app/.env.ejemplo" ]] && ejemplo=$(grep -m1 "^$clave=" "$d/app/.env.ejemplo" || true)
    if [[ -f "$f" ]] && grep -q "^$clave=." "$f" && ! { [[ -n "$ejemplo" ]] && grep -qxF -- "$ejemplo" "$f"; }; then
      mal "$clave ya tiene valor: no se pisa (si hay que cambiarlo, que lo ponga ella con la tarjeta)"; exit 1
    fi
    poner_valor "$valor"
    bien "$clave=$valor" ;;
  hay)
    validar_clave
    if [[ -f "$f" ]] && grep -q "^$clave=." "$f"; then echo "sí"; else echo "no"; fi ;;
  claves)
    [[ -f "$f" ]] || { echo "(aún no hay .env)"; exit 0; }
    while IFS= read -r linea; do
      [[ "$linea" =~ ^([A-Z_][A-Z0-9_]*)=(.*)$ ]] || continue
      if [[ -n "${BASH_REMATCH[2]}" ]]; then echo "${BASH_REMATCH[1]}: con valor"; else echo "${BASH_REMATCH[1]}: vacía"; fi
    done < "$f" ;;
  *) mal "orden desconocida: desde-ejemplo, generar, poner, fijar, hay o claves"; exit 2 ;;
esac
