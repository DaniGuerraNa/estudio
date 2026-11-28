#!/usr/bin/env bash
# La prueba de publicar contra un VPS DE VERDAD (C-0517): lo que el servidor
# SSH falso no puede probar —apt, Docker, Caddy con su certificado, ufw—, en
# Ubuntu 24.04 o 26.04 y Debian 12. No es parte de la suite: la corre una
# persona, en una terminal, con un VPS recién creado que pueda tirar después.
#
#   bash tests/vps_real.sh <alias> [--dominio app.ejemplo.org] [--cerrar-los-demas]
#   bash tests/vps_real.sh --agregar <nombre> <ip>       primero: su llave, como la tarjeta
#
# <alias> es un `estudio-…` de ~/.ssh/config, el que deja «Agregar mi
# servidor» en el chat (o `--agregar`, que hace lo mismo con servidores.py).
# Sin --dominio se prueba con `<app>.<ip-con-guiones>.sslip.io`, que necesita
# el 80 y el 443 abiertos hacia internet para el certificado.
#
# Qué hace, en orden, y qué comprueba:
#   1. mirar                       sistema, root, y que no cambia nada
#   2. instalar docker|caddy|cortafuegos, y otra vez cada uno: «ya está»
#   3. preparar, publicar (falta el .env), env desde-ejemplo / generar /
#      poner --stdin, reconstruir: la app contesta en 127.0.0.1 de allí
#   4. sitio con HTTPS, y curl desde aquí
#   5. un segundo commit publicado: el .env y los datos siguen
#   6. desde allí: ufw con 22/80/443, el puerto de la app sólo en
#      127.0.0.1, sus límites de memoria y CPU, el .env en 600
#   7. el cerrojo: con el permiso cerrado, servidor.sh no entra
#   8. quitar (sin borrar datos) y que el sitio deja de contestar
#
# 🔴 El cerrojo de servidor.sh (decisión 483 del hub) no se salta: el
# permiso lo abre este guion como lo abriría su clic, en un ESTUDIO_HOME
# temporal, y las órdenes van con la entrada redirigida, como en el chat.
# Borrar los datos de la app (`--borrar-datos`) NO lo hace: es a mano.
set -uo pipefail

KIT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
PY=${ESTUDIO_PYTHON:-python3}
SH="$KIT/herramientas/servidor.sh"
RAIZ=${ESTUDIO_SERVIDOR_RAIZ:-/srv/estudio}

if [[ "${1:-}" == --agregar ]]; then
  [[ -n "${2:-}" && -n "${3:-}" ]] || { echo "uso: $0 --agregar <nombre> <ip>" >&2; exit 2; }
  "$PY" -c "
import sys; sys.path.insert(0, sys.argv[1])
import servidores
s = servidores.agregar(sys.argv[2], sys.argv[3])
print('alias:', s['alias'])
print('llave pública (pégala en «SSH keys» de su panel):')
print(s['publica'])
print('o en la consola de root:')
print(servidores.linea_consola(s['alias']))
" "$KIT/herramientas" "$2" "$3"
  exit $?
fi

alias_="${1:-}"; shift || true
dominio=""; cerrar=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dominio) dominio="${2:-}"; shift 2 ;;
    --cerrar-los-demas) cerrar=--cerrar-los-demas; shift ;;
    *) echo "opción desconocida: $1" >&2; exit 2 ;;
  esac
done
[[ "$alias_" =~ ^estudio-[a-z0-9][a-z0-9-]*$ ]] || { echo "uso: $0 <alias estudio-…> [--dominio D] [--cerrar-los-demas]" >&2; exit 2; }

T=$(mktemp -d "${TMPDIR:-/tmp}/vps-real-XXXX")
export ESTUDIO_HOME="$T/estudio-home"
APP=prueba-vps
P="$T/$APP"
ok=0; mal=0
bien() { echo "✓ $*"; ok=$((ok + 1)); }
falla() { echo "✗ $*"; mal=$((mal + 1)); }
s() { (cd "$P" && bash "$SH" "$alias_" "$@" </dev/null); }
titulo() { echo; echo "── $* ──────────────────────────────────────────"; }

# ── una app mínima, como la dejaría Claude ──────────────────────────────────
mkdir -p "$P"
cat > "$P/compose.yaml" <<'YAML'
services:
  web:
    build: .
    ports: ["127.0.0.1:${PUERTO:-8000}:8000"]
    env_file: .env
    volumes: ["./datos:/datos"]
YAML
cat > "$P/Dockerfile" <<'DOCKER'
FROM python:3.12-slim
WORKDIR /app
COPY app.py VERSION* ./
CMD ["python", "app.py"]
DOCKER
cat > "$P/app.py" <<'APP'
import http.server, os
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        with open("/datos/visitas", "a") as f:   # algo suyo en sus datos, que quitar no borra
            f.write("1\n")
        version = open("VERSION").read().strip() if os.path.exists("VERSION") else "1"
        cuerpo = ("hola desde la prueba; SECRET_KEY " + ("puesta" if os.environ.get("SECRET_KEY") else "FALTA")
                  + "; API_KEY " + ("puesta" if os.environ.get("API_KEY") else "FALTA")
                  + "; version " + version).encode()
        self.send_response(200); self.send_header("Content-Type", "text/plain; charset=utf-8"); self.end_headers()
        self.wfile.write(cuerpo)
http.server.ThreadingHTTPServer(("0.0.0.0", 8000), H).serve_forever()
APP
printf 'SECRET_KEY=\nAPI_KEY=\n' > "$P/.env.ejemplo"
printf '.env\ndatos/\n' > "$P/.gitignore"
git -C "$P" init -q -b main
git -C "$P" add -A
git -C "$P" -c user.name=Prueba -c user.email=p@x commit -qm "primera"
pid=$("$PY" "$KIT/herramientas/estudio.py" registrar "$P" --nombre "Prueba VPS")
git -C "$P" add -A; git -C "$P" -c user.name=Prueba -c user.email=p@x commit -qm "estudio" >/dev/null 2>&1 || true
permiso() {  # lo que hace su clic en «Publicar» o «Quitar del servidor»
  "$PY" -c "
import sys; sys.path.insert(0, '$KIT/herramientas')
import estudio
estudio.abrir_permiso(estudio.proyecto_por_id('$pid'), '$alias_', '$1')"
}
cerrar_permiso() {
  "$PY" -c "
import sys; sys.path.insert(0, '$KIT/herramientas')
import estudio
estudio.cerrar_permiso(estudio.proyecto_por_id('$pid'))"
}

titulo "0 · sin su clic no entra"
s mirar >/dev/null 2>&1 && falla "entró sin permiso" || bien "sin permiso, servidor.sh no entra"
permiso publicar

titulo "1 · mirar"
salida=$(s mirar 2>&1); echo "$salida" | sed 's/^/  /'
grep -q "^sistema:.*\(Ubuntu\|Debian\)" <<<"$salida" && bien "sistema Ubuntu o Debian" || falla "sistema no reconocido"
grep -q "^usuario:.*(root)" <<<"$salida" && bien "entra como root" || falla "no entra como root"

titulo "2 · instalar, y otra vez"
for pieza in docker caddy cortafuegos; do
  extra=""; [[ $pieza == cortafuegos ]] && extra=$cerrar
  if s instalar $pieza $extra; then bien "instalar $pieza"; else falla "instalar $pieza (código $?)"; fi
done
for pieza in docker caddy cortafuegos; do
  salida=$(s instalar $pieza 2>&1); echo "$salida" | sed 's/^/  /'
  grep -qi "ya \(está\|estaba\|están\)" <<<"$salida" && bien "repetir $pieza no reinstala" || falla "repetir $pieza: ¿reinstaló?"
done

titulo "3 · preparar, publicar, .env, reconstruir"
salida=$(s preparar "$APP" 2>&1); echo "$salida" | sed 's/^/  /'
puerto=$(sed -n 's/.*puerto=\([0-9]*\).*/\1/p' <<<"$salida" | head -1)
[[ -n "$puerto" ]] && bien "preparada en el puerto $puerto" || falla "preparar no dio puerto"
salida=$(s publicar "$APP" 2>&1); echo "$salida" | tail -5 | sed 's/^/  /'
grep -q "falta-env\|falta su .env" <<<"$salida" && bien "el primer push dice que falta el .env" || falla "el primer push no avisó del .env"
s env "$APP" desde-ejemplo && bien "env desde-ejemplo" || falla "env desde-ejemplo"
salida=$(s env "$APP" generar SECRET_KEY 2>&1)
bien "env generar SECRET_KEY (salida: $(wc -c <<<"$salida") bytes, sin el valor)"
printf 'valor-de-la-prueba\n' | (cd "$P" && bash "$SH" "$alias_" env "$APP" poner API_KEY --stdin) \
  && bien "env poner --stdin" || falla "env poner --stdin"
[[ "$(s env "$APP" hay API_KEY)" == "sí" ]] && bien "API_KEY tiene valor" || falla "API_KEY sin valor"
if s reconstruir "$APP"; then bien "reconstruir: la app contesta allí"; else falla "reconstruir"; fi

titulo "4 · su dominio con HTTPS"
if [[ -z "$dominio" ]]; then
  ip=$(ssh -G "$alias_" | awk '$1 == "hostname" {print $2}')
  dominio="$APP.${ip//./-}.sslip.io"
fi
if s sitio "$APP" "$dominio"; then bien "sitio $dominio"; else falla "sitio $dominio"; fi
cuerpo=""
for _ in $(seq 1 24); do cuerpo=$(curl -fsS --max-time 10 "https://$dominio/" 2>/dev/null) && break; sleep 5; done
echo "  $cuerpo"
grep -q "SECRET_KEY puesta; API_KEY puesta" <<<"$cuerpo" && bien "https://$dominio contesta con su .env" \
  || falla "https://$dominio no contesta (o sin su .env)"

titulo "5 · publicar los cambios"
echo 2 > "$P/VERSION"; git -C "$P" add -A; git -C "$P" -c user.name=Prueba -c user.email=p@x commit -qm "segunda"
s publicar "$APP" >/dev/null 2>&1 && bien "segundo push" || falla "segundo push"
cuerpo=$(curl -fsS --max-time 10 "https://$dominio/" 2>/dev/null)
grep -q "version 2" <<<"$cuerpo" && grep -q "API_KEY puesta" <<<"$cuerpo" \
  && bien "código nuevo y el .env intacto" || falla "tras el segundo push: «$cuerpo»"

titulo "5b · copias de seguridad"
rr() { ssh -o BatchMode=yes "$alias_" "$(printf '%q ' "$@")"; }
visitas() { rr sh -c "wc -l < $RAIZ/$APP/app/datos/visitas" 2>/dev/null | tr -d ' '; }
s respaldo "$APP" programar && bien "copia de cada noche programada" || falla "respaldo programar"
rr systemctl list-timers --all --no-pager 2>/dev/null | grep -q "estudio" && bien "su temporizador está en systemd" \
  || falla "no hay temporizador del estudio en systemctl list-timers"
antes=$(visitas)
s respaldo "$APP" ahora && bien "copia hecha ahora (visitas: $antes)" || falla "respaldo ahora"
copia=$(s respaldo "$APP" lista 2>/dev/null | grep -oE "[a-z0-9-]+-[0-9]{8}T[0-9]{6}Z-[a-z-]+\.tar\.gz" | tail -1)
[[ -n "$copia" ]] && bien "la copia está en la lista: $copia" || falla "respaldo lista no enseña la copia"
for _ in 1 2 3; do curl -fsS --max-time 10 "https://$dominio/" >/dev/null 2>&1; done
despues=$(visitas)
[[ "$despues" -gt "$antes" ]] && bien "los datos cambiaron después de la copia ($despues)" || falla "las visitas no subieron ($antes → $despues)"
s respaldo "$APP" restaurar "$copia" >/dev/null 2>&1 && falla "restauró sin su sí" || bien "sin su sí, restaurar no entra"
permiso restaurar
s respaldo "$APP" restaurar "$copia" && bien "restaurada con su sí" || falla "respaldo restaurar"
sleep 5
ahora_=$(visitas)
[[ "$ahora_" -ge "$antes" && "$ahora_" -lt "$despues" ]] && bien "los datos volvieron a los de la copia ($ahora_)" \
  || falla "tras restaurar: $ahora_ (copia $antes, después $despues)"
curl -fsS --max-time 10 "https://$dominio/" | grep -q "API_KEY puesta" && bien "la app sigue contestando con su .env" \
  || falla "la app no contesta tras restaurar"
permiso publicar

titulo "6 · desde allí (sólo lectura)"
# Cada argumento con sus comillas: `ssh` los junta con espacios y la shell de
# allí los vuelve a partir; sin esto, un `--format '{{A}} {{B}}'` llegaba
# partido y sólo salía A (lo vio la prueba en un VPS real, 28-nov).
r() { ssh -o BatchMode=yes "$alias_" "$(printf '%q ' "$@")"; }
r ufw status | sed 's/^/  /'
r ufw status | grep -q "Status: active" && bien "ufw activo" || falla "ufw no está activo"
for p in 22 80 443; do r ufw status | grep -qE "^$p(/tcp)? +ALLOW" && bien "ufw abre $p" || falla "ufw no abre $p"; done
r ss -ltnH | awk '{print $4}' | grep -qE "^127\.0\.0\.1:$puerto$" && bien "la app sólo en 127.0.0.1:$puerto" || falla "la app no escucha sólo en loopback"
r ss -ltnH | awk '{print $4}' | grep -qE "^(0\.0\.0\.0|\*|\[::\]):$puerto$" && falla "la app escucha hacia fuera" || true
lim=$(r docker inspect --format '{{.HostConfig.Memory}} {{.HostConfig.NanoCpus}}' "estudio-$APP-web-1" 2>/dev/null)
[[ "$lim" =~ ^[1-9][0-9]*\ [1-9][0-9]*$ ]] && bien "límites de memoria y CPU: $lim" || falla "sin límites: «$lim»"
modo=$(r stat -c %a "$RAIZ/$APP/app/.env" 2>/dev/null)
[[ "$modo" == 600 ]] && bien ".env en 600" || falla ".env en «$modo»"

titulo "7 · el cerrojo"
cerrar_permiso
s estado "$APP" >/dev/null 2>&1 && falla "con el permiso cerrado entró" || bien "con el permiso cerrado no entra"
permiso quitar
(cd "$P" && bash "$SH" "$alias_" quitar "$APP" --borrar-datos </dev/null) >/dev/null 2>&1 \
  && falla "--borrar-datos desde fuera de una terminal" || bien "--borrar-datos no se hace sin terminal"

titulo "8 · quitar"
s quitar "$APP" && bien "quitar" || falla "quitar"
sleep 3
curl -fsS --max-time 10 "https://$dominio/" >/dev/null 2>&1 && falla "el sitio sigue contestando" || bien "el sitio ya no contesta"
r test -s "$RAIZ/$APP/app/datos/visitas" && r test -f "$RAIZ/$APP/app/.env" \
  && bien "sus datos y su .env siguen allí" || falla "¿se borraron sus datos o su .env?"
cerrar_permiso

titulo "9 · el proyecto rehecho, con el mismo nombre"
permiso publicar
rm -rf "$P/.git"; git -C "$P" init -q -b main; echo 3 > "$P/VERSION"
git -C "$P" add -A; git -C "$P" -c user.name=Prueba -c user.email=p@x commit -qm "rehecho"
s publicar "$APP" >/dev/null 2>&1; codigo=$?
[[ $codigo == 3 ]] && bien "otra historia: lo dice y no la pisa" || falla "otra historia: salió con $codigo"
s publicar "$APP" --desde-cero >/dev/null 2>&1 && bien "--desde-cero la reemplaza" || falla "--desde-cero"
s sitio "$APP" "$dominio" >/dev/null 2>&1 || true
cuerpo=$(curl -fsS --max-time 10 "https://$dominio/" 2>/dev/null)
grep -q "version 3" <<<"$cuerpo" && grep -q "API_KEY puesta" <<<"$cuerpo" \
  && bien "el código nuevo, con su .env de antes" || falla "tras --desde-cero: «$cuerpo»"
r test -s "$RAIZ/$APP/app/datos/visitas" && bien "sus datos siguen" || falla "¿se borraron sus datos?"
permiso quitar
s quitar "$APP" >/dev/null 2>&1 || true
cerrar_permiso

echo
echo "Resultado: $ok bien, $mal mal. Carpeta de la prueba: $T"
echo "Los datos de la app siguen en el servidor ($RAIZ/$APP): bórralos a mano si quieres,"
echo "  bash $SH $alias_ quitar $APP --borrar-datos   (en una terminal)"
[[ $mal == 0 ]]
