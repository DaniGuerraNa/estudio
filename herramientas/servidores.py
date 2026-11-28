"""Los servidores donde se publica: la llave de cada uno y su bloque en
`~/.ssh/config` (C-0517, decisión 482 del hub).

Quien publica su app no sabe escribir comandos, pero el panel de su proveedor
le pide «pegar una llave SSH». Así que el estudio la hace por partes, desde
la tarjeta del chat:

1. `agregar`: una llave ed25519 para ESE servidor y su bloque `Host`, sin
   salir a la red, y su parte pública para pegarla.
2. `comprobar`: si ya se entra con ella, sin contraseña.
3. `cambiar_direccion`: el servidor se recreó con otra IP; la llave es la
   misma y su huella vieja se olvida (`HostKeyAlias`).
4. `poner_con_contrasena`: si ella prefiere darle los datos del proveedor (la
   IP y la contraseña de root), el estudio entra UNA vez con la contraseña y
   deja la llave. Después, `cerrar_contrasena` le ofrece cerrar esa puerta.

🔴 Lo que se guarda, y dónde: la dirección en `~/.ssh/config` y la llave en
`~/.ssh/<alias>`, de la persona. El proyecto sólo apunta el alias (un
puntero), nunca la IP; y de aquí no sale nunca la llave privada, que sólo lee
`ssh`. La lista sale del archivo cada vez: no hay otra copia que se desfase.

Sólo alias `estudio-…`: un nombre que ella elija no puede chocar con un
servidor que ya tenía ni apuntar a otro.

Sólo librería estándar, como `estudio.py`.
"""

from __future__ import annotations

import contextlib
import json
import os
import time
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import unicodedata
from pathlib import Path

PREFIJO = "estudio-"
ALIAS = re.compile(rf"^{PREFIJO}[a-z0-9][a-z0-9-]{{0,39}}$")
#: Una IP (v4 o v6) o un nombre. Sin espacios ni comillas, y sin `-` delante:
#: va en una línea de ~/.ssh/config y no puede colar otra directiva.
DIRECCION = re.compile(r"^[A-Za-z0-9_.:][A-Za-z0-9_.:-]{0,252}$")
#: `comprobar` espera a ssh, que se rinde a los 10 s de no llegar.
ESPERA_S = 25
#: El comentario que va encima de cada bloque: el nombre que ella le puso.
_MARCA = "# Servidor del estudio: "


class NoSePudo(ValueError):
    """No se hizo, con el porqué en llano."""


def carpeta() -> Path:
    """`~/.ssh`, o `ESTUDIO_SSH` en las pruebas: `ssh` lee su config del
    directorio del usuario y no de `$HOME`, así que las pruebas no pueden
    cambiarlo moviendo HOME."""
    propia = os.environ.get("ESTUDIO_SSH")
    return Path(propia).expanduser() if propia else Path.home() / ".ssh"


def _config() -> Path:
    return carpeta() / "config"


def _ssh_base() -> list[str]:
    """`ssh` con la config de `carpeta()` si no es la de siempre. Nunca una
    conexión compartida: con un `ControlMaster auto` en su config, la sesión
    abierta con la contraseña haría que «entra con la llave» fuera mentira."""
    sin_compartir = ["-o", "ControlMaster=no", "-o", "ControlPath=none"]
    if os.environ.get("ESTUDIO_SSH"):
        return ["ssh", "-F", str(_config()), "-o", f"UserKnownHostsFile={carpeta() / 'known_hosts'}", *sin_compartir]
    return ["ssh", *sin_compartir]


def alias_de(nombre: str) -> str:
    """El alias del nombre que ella le puso: «Mi VPS» → estudio-mi-vps."""
    plano = unicodedata.normalize("NFKD", nombre or "").encode("ascii", "ignore").decode().lower()
    trozo = re.sub(r"[^a-z0-9]+", "-", plano).strip("-")[:40].strip("-")
    if not trozo:
        raise NoSePudo("ponle un nombre al servidor, con alguna letra o número")
    return PREFIJO + trozo


def es_alias(alias: str | None) -> bool:
    return bool(alias) and bool(ALIAS.fullmatch(alias))


def _nombre_visible(nombre: str) -> str:
    """El nombre en una línea, sin caracteres de control y con 40 como mucho."""
    limpio = "".join(c for c in (nombre or "") if c.isprintable()).strip()
    return " ".join(limpio.split())[:40]


def _leer() -> str:
    try:
        return _config().read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return ""


def _bloques(texto: str) -> dict[str, dict]:
    """Los bloques `Host <uno>` del archivo: sus directivas y el nombre de la
    línea de encima. Un `Host` con varios nombres o un `Match` cierran el
    anterior y no cuentan: no los escribió el estudio."""
    bloques: dict[str, dict] = {}
    actual = None
    nombre_previo = None
    for linea in texto.splitlines():
        limpia = linea.strip()
        if limpia.startswith(_MARCA):
            nombre_previo = limpia[len(_MARCA):].strip()
            continue
        if not limpia or limpia.startswith("#"):
            continue
        partes = limpia.split(None, 1)
        clave = partes[0].lower()
        valor = partes[1].strip() if len(partes) > 1 else ""
        if clave in ("host", "match"):
            actual = None
            if clave == "host" and len(valor.split()) == 1 and valor not in bloques:
                actual = bloques[valor] = {"nombre": nombre_previo}
            nombre_previo = None
            continue
        if actual is not None and clave not in actual:
            actual[clave] = valor
    return bloques


def _escribir(texto: str) -> None:
    """Escribe ~/.ssh/config entero, atómico y con 600. Si es un enlace, se
    escribe su destino: el enlace sigue siéndolo."""
    destino = _config()
    carpeta().mkdir(mode=0o700, parents=True, exist_ok=True)
    if destino.is_symlink():
        destino = destino.resolve()
    fd, tmp = tempfile.mkstemp(prefix=".config.", dir=str(destino.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(texto)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, destino)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def lista() -> list[dict]:
    """Los servidores del estudio en esta máquina: los `estudio-…` que tienen
    su llave al lado. Nunca lanza."""
    try:
        bloques = _bloques(_leer())
    except OSError:
        return []
    salida = []
    for alias, d in bloques.items():
        if not es_alias(alias) or not (carpeta() / alias).is_file():
            continue
        salida.append({"alias": alias, "nombre": d.get("nombre") or alias[len(PREFIJO):],
                       "direccion": d.get("hostname") or "", "usuario": d.get("user") or ""})
    return salida


def de(alias: str) -> dict | None:
    return next((s for s in lista() if s["alias"] == alias), None)


def publica(alias: str) -> str | None:
    """La parte pública de su llave, para pegarla en el panel del proveedor."""
    if not es_alias(alias):
        return None
    try:
        texto = (carpeta() / f"{alias}.pub").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return texto if texto.startswith("ssh-") and "\n" not in texto else None


def linea_consola(alias: str) -> str | None:
    """Lo que se pega en la consola de root del proveedor para dejar la llave:
    una línea, sin nada más que la llave entre comillas simples."""
    llave = publica(alias)
    if not llave or "'" in llave:
        return None
    return (f"mkdir -p ~/.ssh && chmod 700 ~/.ssh && echo '{llave}' >> ~/.ssh/authorized_keys"
            " && chmod 600 ~/.ssh/authorized_keys")


def agregar(nombre: str, direccion: str) -> dict:
    """La llave de ese servidor y su bloque, como root en el 22, sin salir a
    la red. Devuelve el alias y la llave pública. Repetirlo con la misma
    dirección no cambia nada; con otra, se niega: para eso está
    `cambiar_direccion`."""
    alias = alias_de(nombre)
    direccion = (direccion or "").strip()
    if not DIRECCION.fullmatch(direccion):
        raise NoSePudo("la dirección es la IP que te dio el proveedor (por ejemplo 203.0.113.10) o su nombre, sin espacios")
    texto = _leer()
    previo = _bloques(texto).get(alias)
    # 🔴 Antes de crear nada: un alias que ya apunta a OTRO servidor no se
    # reutiliza. Publicaría en la máquina equivocada, con su llave.
    if previo is not None and (previo.get("hostname") or "") != direccion:
        raise NoSePudo(f"ya tienes un servidor «{previo.get('nombre') or alias}» con otra dirección "
                       f"({previo.get('hostname') or '?'}). Si es el mismo, recreado, cámbiale la dirección; "
                       "si es otro, ponle otro nombre.")
    carpeta().mkdir(mode=0o700, parents=True, exist_ok=True)
    llave = carpeta() / alias
    if not llave.is_file():
        try:
            r = subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", f"estudio -> {alias}",
                                "-f", str(llave)], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as exc:
            raise NoSePudo(f"no se pudo crear la llave: falta ssh-keygen en esta computadora ({exc})") from exc
        if r.returncode != 0:
            raise NoSePudo(f"no se pudo crear la llave: {(r.stderr or r.stdout).strip()[:200]}")
    os.chmod(llave, 0o600)
    if previo is None:
        bloque = (f"{_MARCA}{_nombre_visible(nombre) or alias}\n"
                  f"Host {alias}\n"
                  f"    HostName {direccion}\n"
                  "    User root\n"
                  "    Port 22\n"
                  f"    IdentityFile {llave}\n"
                  "    IdentitiesOnly yes\n"
                  # La identidad del servidor se recuerda por el alias y no por
                  # la IP: al recrearlo (otra IP, otra identidad) se olvida la
                  # vieja, y una IP que reutilice otro servidor no hereda la
                  # confianza.
                  f"    HostKeyAlias {alias}\n")
        # Al final: lo que hay arriba sin `Host` delante vale para todos, y
        # meter un bloque antes lo dejaría sólo para éste.
        separador = "" if not texto or texto.endswith("\n\n") else ("\n" if texto.endswith("\n") else "\n\n")
        _escribir(texto + separador + bloque)
    return {"alias": alias, "publica": publica(alias), "nuevo": previo is None}


_TRADUCCION = (
    (("Permission denied",), "el servidor contesta, pero todavía no acepta la llave: pégala en su panel (o en su "
                             "consola) y vuelve a comprobar. Si la acabas de pegar, espera un minuto."),
    # Así cierra un servidor que no acepta ninguna llave sin decir por qué.
    (("Connection closed by", "Connection reset by"),
     "el servidor no me deja entrar con la llave: revisa que la pegaste entera en su panel (o en su consola); "
     "si la acabas de pegar, espera un minuto y vuelve a comprobar."),
    (("IDENTIFICATION HAS CHANGED", "Host key verification failed"),
     "el servidor tiene otra identidad que la última vez: si lo recreaste, cámbiale la dirección aquí"),
    (("Could not resolve",), "esa dirección no existe: revisa que esté bien escrita"),
    (("timed out", "No route", "Connection refused", "unreachable", "Network is unreachable"),
     "no se llega al servidor: puede estar apagado o arrancando todavía; revisa también la dirección"),
)


def comprobar(alias: str, espera: float = ESPERA_S) -> tuple[bool, str]:
    """Si se entra con la llave y sin contraseña; si no, por qué, en llano."""
    if not es_alias(alias) or de(alias) is None:
        return False, "ese servidor no está agregado en esta computadora"
    # 🔴 `accept-new` y no `no`: un servidor recién creado aún no está en
    # known_hosts y la primera entrada fallaría siempre. Una identidad que
    # CAMBIA sí se rechaza, que es lo que importa.
    orden = _ssh_base() + ["-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
                           "-o", "StrictHostKeyChecking=accept-new", alias, "true"]
    try:
        r = subprocess.run(orden, capture_output=True, text=True, timeout=espera, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return False, "el servidor tardó demasiado en contestar: vuelve a probar en un minuto"
    except OSError as exc:
        return False, f"falta ssh en esta computadora ({exc})"
    if r.returncode == 0:
        return True, "Entra con la llave, sin contraseña."
    salida = r.stderr + r.stdout
    for claves, texto in _TRADUCCION:
        if any(c in salida for c in claves):
            return False, texto
    return False, "no se pudo entrar con la llave"


# ── con la contraseña de root que le dio el proveedor (C-0517, 28-nov) ──────
#
# 🔴 La contraseña la teclea ella en un campo del chat y la usa este proceso,
# una vez, para dejar su llave: nunca se escribe en disco, ni en el estado, ni
# en un evento, y Claude no la ve (no pasa por ningún turno). Llega a `ssh`
# por SSH_ASKPASS: un programa de una línea que la lee de una tubería con
# nombre (un FIFO: el dato vive en la memoria del núcleo, no en el disco) y que
# sólo contesta a la PRIMERA pregunta. Sin `sshpass`, que no suele estar.
# Si ssh pregunta algo más —«cambia tu contraseña» en el primer acceso—, el
# programa apunta la pregunta y corta ese ssh (si no, OpenSSH sigue pidiendo
# la nueva una y otra vez, medido contra el servidor falso), y eso se le dice
# en llano.

_ASKPASS = """#!/bin/sh
d=$(dirname "$0")
if [ ! -e "$d/usada" ]; then : > "$d/usada"; head -n 1 "$d/tubo"; exit 0; fi
printf '%s\\n' "$1" >> "$d/pidio"
kill "$PPID" 2>/dev/null
exit 1
"""
#: Lo que pide un proveedor que obliga a cambiarla en el primer acceso.
_CAMBIARLA = re.compile(r"change your password|password (has )?expired|must change|new password|"
                        r"current password|old password|\(current\)", re.I)
#: Lo que se ejecuta allí, con la llave pública por la entrada: sólo añade
#: esa línea si falta, y deja ~/.ssh y authorized_keys como los quiere sshd.
#: Como `ssh-copy-id`, si el archivo no acaba en salto de línea se le pone
#: uno antes: si no, su última llave y la nueva quedarían pegadas y rotas.
_DEJAR_LLAVE = ("umask 077; mkdir -p ~/.ssh && touch ~/.ssh/authorized_keys && chmod 700 ~/.ssh && "
                "chmod 600 ~/.ssh/authorized_keys && { IFS= read -r k; grep -qxF \"$k\" ~/.ssh/authorized_keys || "
                "{ [ -s ~/.ssh/authorized_keys ] && [ -n \"$(tail -c 1 ~/.ssh/authorized_keys)\" ] && "
                "echo >> ~/.ssh/authorized_keys; printf '%s\\n' \"$k\" >> ~/.ssh/authorized_keys; }; }")


def poner_con_contrasena(alias: str, contrasena: str, espera: float = 40) -> tuple[bool, str]:
    """Entra una vez con la contraseña de root y deja la llave de `alias` en
    su `authorized_keys`; después comprueba que la llave entra."""
    if not es_alias(alias) or de(alias) is None:
        return False, "ese servidor no está agregado en esta computadora"
    if not contrasena or "\n" in contrasena or "\r" in contrasena or len(contrasena) > 1024:
        return False, "pega la contraseña en una línea, tal como te la dio tu proveedor"
    llave = publica(alias)
    if not llave:
        return False, "este servidor no tiene llave en esta computadora: agrégalo otra vez"
    # En ~/.ssh (700): un /tmp montado `noexec` no dejaría ejecutar el programa.
    carpeta().mkdir(mode=0o700, parents=True, exist_ok=True)
    # La de una vez anterior, si el estudio murió a mitad (sin dato: la tubería
    # se vació al morir el proceso).
    for vieja in carpeta().glob(".estudio-una-vez-*"):
        with contextlib.suppress(OSError):
            if time.time() - vieja.stat().st_mtime > 600:
                shutil.rmtree(vieja, ignore_errors=True)
    d = Path(tempfile.mkdtemp(prefix=".estudio-una-vez-", dir=carpeta()))
    escritor = None
    try:
        programa = d / "contestar"
        programa.write_text(_ASKPASS)
        programa.chmod(0o700)
        os.mkfifo(d / "tubo", 0o600)
        # O_RDWR no se bloquea esperando a quien lea, y mientras siga abierto
        # el dato espera en la tubería; al cerrarlo, desaparece.
        escritor = os.open(d / "tubo", os.O_RDWR)
        os.write(escritor, contrasena.encode() + b"\n")
        entorno = {k: v for k, v in os.environ.items() if k not in ("SSH_AUTH_SOCK",)}
        entorno.update(SSH_ASKPASS=str(programa), SSH_ASKPASS_REQUIRE="force", DISPLAY=entorno.get("DISPLAY", ":0"))
        orden = _ssh_base() + [
            "-T", "-o", "BatchMode=no", "-o", "PubkeyAuthentication=no",
            "-o", "PreferredAuthentications=keyboard-interactive,password", "-o", "NumberOfPasswordPrompts=1",
            "-o", "ConnectTimeout=15", "-o", "StrictHostKeyChecking=accept-new", "-o", "ClearAllForwardings=yes",
            "-o", "PermitLocalCommand=no", "-o", "ProxyCommand=none", alias, _DEJAR_LLAVE]
        try:
            # Su propia sesión: sin terminal, ssh pregunta al programa y no a una tty.
            r = subprocess.run(orden, input=llave + "\n", capture_output=True, text=True, timeout=espera,
                               env=entorno, start_new_session=True)
        except subprocess.TimeoutExpired:
            return False, "el servidor tardó demasiado en contestar: vuelve a probar en un minuto"
        except OSError as exc:
            return False, f"falta ssh en esta computadora ({exc})"
        pidio = (d / "pidio").read_text() if (d / "pidio").exists() else ""
        if r.returncode != 0:
            salida = r.stderr + r.stdout
            if _CAMBIARLA.search(pidio) or _CAMBIARLA.search(salida):
                return False, ("tu proveedor pide cambiar la contraseña de root la primera vez que se entra. "
                               "Entra una vez en la consola de su panel, cámbiala, y vuelve aquí con la nueva; "
                               "o usa «Lo hago yo» y pega la llave")
            if r.returncode != 255 and (d / "usada").exists():
                # Entró: lo que falló fue dejar la llave allí.
                return False, "entré con la contraseña, pero no pude dejar la llave en el servidor: prueba «Lo hago yo»"
            if "Permission denied" in salida or (d / "usada").exists():
                return False, ("la contraseña no entró: revisa que sea la de root que te dio el proveedor, "
                               "copiada entera y sin espacios de más al principio o al final. Si tu proveedor "
                               "no deja entrar a root con contraseña, usa «Lo hago yo» y pega la llave")
            for claves, texto in _TRADUCCION[2:]:
                if any(c in salida for c in claves):
                    return False, texto
            return False, "no se pudo entrar con la contraseña"
    finally:
        if escritor is not None:
            os.close(escritor)
        for f in d.iterdir():
            f.unlink()
        d.rmdir()
    entra, motivo = comprobar(alias)
    if not entra:
        return False, "dejé la llave, pero todavía no entra con ella: " + motivo
    return True, "Listo: dejé tu llave en el servidor y ya entro con ella, sin contraseña."


#: Lo que se hace allí para cerrar la entrada con contraseña: un archivo en
#: sshd_config.d que va ANTES que el de cloud-init (gana el primero), se
#: valida con `sshd -t` y, si no valida, se quita. Nunca se toca sshd_config.
_CERRAR = r"""set -u
d=${1:-/etc/ssh/sshd_config.d}
[ -d "$d" ] || { echo "sin-carpeta"; exit 3; }
f="$d/00-estudio-sin-contrasena.conf"
printf '# Lo escribe el estudio: se entra sólo con llave. Bórralo para volver a usar contraseña.
PasswordAuthentication no
KbdInteractiveAuthentication no
' > "$f.nuevo"
mv "$f.nuevo" "$f"
if ! sshd -t >/dev/null 2>&1; then rm -f "$f"; echo "no-valida"; exit 4; fi
# Que gane de verdad: sin el `Include` arriba, o con otra regla antes, no vale.
if ! sshd -T 2>/dev/null | grep -qi '^passwordauthentication no'; then rm -f "$f"; echo "no-gana"; exit 5; fi
systemctl try-reload-or-restart ssh >/dev/null 2>&1 || systemctl try-reload-or-restart sshd >/dev/null 2>&1 || true
echo hecho
"""


def cerrar_contrasena(alias: str) -> tuple[bool, str]:
    """Tras dejar la llave, con su sí: que el servidor no acepte contraseñas.
    Sólo si la llave entra (si no, la dejaría fuera)."""
    entra, motivo = comprobar(alias)
    if not entra:
        return False, "antes tiene que entrar con la llave: " + motivo
    destino = os.environ.get("ESTUDIO_SSHD_DIR") or ""   # las pruebas; en un VPS, el de siempre
    orden = _ssh_base() + ["-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "ClearAllForwardings=yes",
                           "-o", "PermitLocalCommand=no", "-o", "ProxyCommand=none", alias,
                           "sh -s" + (" " + shlex.quote(destino) if destino else "")]
    try:
        r = subprocess.run(orden, input=_CERRAR, capture_output=True, text=True, timeout=ESPERA_S)
    except (subprocess.TimeoutExpired, OSError) as exc:
        return False, f"no se pudo llegar al servidor ({exc})"
    if r.returncode != 0 or "hecho" not in r.stdout:
        if "sin-carpeta" in r.stdout:
            return False, "este servidor no tiene /etc/ssh/sshd_config.d: lo dejo como estaba"
        if "no-valida" in r.stdout:
            return False, "el servidor no aceptó el cambio: lo dejo como estaba"
        if "no-gana" in r.stdout:
            return False, "en este servidor otra regla manda sobre la mía: lo dejo como estaba, con contraseña"
        return False, "no se pudo cambiar: lo dejo como estaba"
    entra, motivo = comprobar(alias)
    if not entra:
        return False, ("lo cambié, pero ahora no entro con la llave: " + motivo + ". Para deshacerlo, entra en la "
                       "consola de tu proveedor y borra /etc/ssh/sshd_config.d/00-estudio-sin-contrasena.conf")
    # Medido, no supuesto: que el servidor ya no ofrezca contraseña.
    if _ofrece_contrasena(alias):
        return False, ("lo dejé puesto, pero tu servidor todavía acepta contraseñas (puede que necesite reiniciarse). "
                       "Sigues entrando con tu llave")
    return True, "Hecho: ya sólo se entra con tu llave. La contraseña de root sigue sirviendo en la consola de tu proveedor."


def _ofrece_contrasena(alias: str) -> bool:
    """Si el servidor aún ofrece entrar con contraseña: lo dice su «Permission
    denied (publickey,password)» al pedirle sólo eso, sin teclear ninguna."""
    orden = _ssh_base() + ["-o", "BatchMode=yes", "-o", "PubkeyAuthentication=no", "-o", "ConnectTimeout=10",
                           "-o", "PreferredAuthentications=password,keyboard-interactive", alias, "true"]
    try:
        r = subprocess.run(orden, capture_output=True, text=True, timeout=ESPERA_S, stdin=subprocess.DEVNULL)
    except (subprocess.TimeoutExpired, OSError):
        return True
    m = re.search(r"Permission denied \(([^)]*)\)", r.stderr)
    return not m or bool(re.search(r"password|keyboard-interactive", m.group(1)))


def cambiar_direccion(alias: str, direccion: str) -> None:
    """El servidor se recreó con otra IP: se cambia en su bloque y se olvida
    su identidad vieja. La llave sigue siendo la misma."""
    direccion = (direccion or "").strip()
    if not DIRECCION.fullmatch(direccion):
        raise NoSePudo("la dirección es la IP que te dio el proveedor o su nombre, sin espacios")
    if not es_alias(alias) or de(alias) is None:
        raise NoSePudo("ese servidor no está agregado en esta computadora")
    lineas = _leer().splitlines(keepends=True)
    dentro = cambiada = False
    for i, linea in enumerate(lineas):
        partes = linea.strip().split(None, 1)
        if not partes or partes[0].startswith("#"):
            continue
        clave = partes[0].lower()
        if clave in ("host", "match"):
            dentro = clave == "host" and len(partes) == 2 and partes[1].strip() == alias
            continue
        if dentro and clave == "hostname" and not cambiada:
            sangria = linea[: len(linea) - len(linea.lstrip())]
            lineas[i] = f"{sangria}HostName {direccion}\n"
            cambiada = True
    if not cambiada:
        raise NoSePudo("su bloque en ~/.ssh/config no tiene HostName: revísalo a mano")
    _escribir("".join(lineas))
    conocidos = carpeta() / "known_hosts"
    if conocidos.is_file():
        subprocess.run(["ssh-keygen", "-f", str(conocidos), "-R", alias], capture_output=True, timeout=15)


# ── las copias de su app (C-0517, 28-nov): lo que hace el estudio, no Claude ──
#
# Con su clic («Conectar mi Google Drive», «Traer una copia») o cada día que el
# estudio está encendido. Sin permiso de publicar: no se cambia su app, sólo
# se leen sus copias o se conecta su Drive, y lo pide ella.

KIT_SERVIDOR = Path(__file__).resolve().parent.parent / "servidor"
#: El de `rclone authorize`: Google sólo devuelve a esa dirección.
PUERTO_DRIVE = 53682
COPIA = re.compile(r"[a-z0-9-]+-\d{8}T\d{6}Z-[a-z-]+\.tar\.gz")
URL_DRIVE = re.compile(r"http://127\.0\.0\.1:\d{2,5}/auth\?state=[\w.~-]{1,200}")
#: Lo que se espera a que ella termine en Google (el servidor corta a los 10 min).
ESPERA_DRIVE = 660


def raiz_servidor() -> str:
    raiz = os.environ.get("ESTUDIO_SERVIDOR_RAIZ") or "/srv/estudio"
    if not re.fullmatch(r"/[A-Za-z0-9/._-]+", raiz):
        raise NoSePudo("ESTUDIO_SERVIDOR_RAIZ no es una ruta limpia")
    return raiz


def _ssh_lote(alias: str) -> list[str]:
    if not es_alias(alias) or de(alias) is None:
        raise NoSePudo("ese servidor no está agregado en esta computadora")
    return _ssh_base() + ["-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15",
                          "-o", "StrictHostKeyChecking=accept-new", "-o", "PermitLocalCommand=no"]


def _traducir(salida: str) -> str:
    for claves, texto in _TRADUCCION:
        if any(c in salida for c in claves):
            return texto
    return (salida.strip().splitlines() or ["no contestó"])[-1][:200]


def subir_kit(alias: str) -> None:
    """Lo de `servidor/` del kit a `<raíz>/_kit`, como `servidor.sh` (de root)."""
    raiz = raiz_servidor()
    tar = subprocess.Popen(["tar", "-C", str(KIT_SERVIDOR), "--exclude=__pycache__", "--owner=0", "--group=0",
                            "--numeric-owner", "-cf", "-", "."], stdout=subprocess.PIPE)
    try:
        r = subprocess.run(_ssh_lote(alias) + ["-o", "ClearAllForwardings=yes", alias,
                                               f"mkdir -p {shlex.quote(raiz + '/_kit')} && chmod 700 {shlex.quote(raiz)} "
                                               f"&& tar -C {shlex.quote(raiz + '/_kit')} --no-same-owner -xf -"],
                           stdin=tar.stdout, capture_output=True, timeout=120)
    finally:
        if tar.stdout:
            tar.stdout.close()
        tar.wait()
    if r.returncode != 0:
        raise NoSePudo("no pude llegar a tu servidor: " + _traducir(r.stderr.decode(errors="replace")))


def respaldo(alias: str, *args: str, salida=None, timeout: float = 600) -> subprocess.CompletedProcess:
    """`respaldo.py <args>` en su servidor, como root."""
    raiz = raiz_servidor()
    linea = " ".join([f"ESTUDIO_RAIZ={shlex.quote(raiz)}", "python3", shlex.quote(raiz + "/_kit/respaldo.py"),
                      *map(shlex.quote, args)])
    return subprocess.run(_ssh_lote(alias) + ["-o", "ClearAllForwardings=yes", alias, linea],
                          stdin=subprocess.DEVNULL, stdout=salida or subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=timeout)


def estado_copias(alias: str, app: str) -> dict:
    r = respaldo(alias, "estado", app, "--json", timeout=60)
    if r.returncode != 0:
        raise NoSePudo(_traducir(r.stderr.decode(errors="replace")))
    try:
        return json.loads(r.stdout)
    except ValueError:
        raise NoSePudo("su servidor no contestó lo esperado") from None


def _sello(nombre: str) -> str:
    return (re.findall(r"\d{8}T\d{6}Z", nombre) or [""])[0]


def traer_copia(alias: str, app: str, carpeta_local: Path, quedarse: int = 7) -> str:
    """La última copia de su servidor a `carpeta_local` (600). Devuelve su nombre."""
    carpeta_local.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(carpeta_local, 0o700)
    # 🔴 Son los datos de sus clientes: nunca a git (ni a su GitHub), aunque
    # el proyecto no lo creara el estudio y su .gitignore no lo diga.
    ignora = carpeta_local / ".gitignore"
    if not ignora.exists():
        ignora.write_text("# Copias de la base de su app: no se versionan nunca (las trae el estudio).\n*\n")
    # Una por descarga: la del día y «Traer una ahora» pueden coincidir.
    fd, nombre_parcial = tempfile.mkstemp(prefix=".bajando-", suffix=".part", dir=carpeta_local)
    parcial = Path(nombre_parcial)
    try:
        with os.fdopen(fd, "wb") as f:
            r = respaldo(alias, "enviar", app, salida=f, timeout=3600)
        err = r.stderr.decode(errors="replace")
        nombre = (err.strip().splitlines() or [""])[-1]
        if r.returncode != 0 or not COPIA.fullmatch(nombre):
            raise NoSePudo("no se pudo traer la copia: " + _traducir(err))
        os.replace(parcial, carpeta_local / nombre)
    finally:
        parcial.unlink(missing_ok=True)
    suyas = sorted(carpeta_local.glob(f"{app}-*.tar.gz"), key=lambda f: _sello(f.name))
    for vieja in suyas[:-quedarse] if len(suyas) > quedarse else []:
        vieja.unlink(missing_ok=True)
    return nombre


class ConexionDrive:
    """`rclone authorize` en su servidor, con un túnel desde aquí para que su
    navegador le dé el permiso a Google. 🔴 El token nace y se queda en el
    servidor: por este ssh sólo vuelven `URL …`, `LISTO` o `FALLO …`."""

    def __init__(self, alias: str, puerto_local: int = PUERTO_DRIVE, puerto_remoto: int = PUERTO_DRIVE):
        self.alias, self.local, self.remoto = alias, puerto_local, puerto_remoto
        self.estado, self.url, self.motivo = "empezando", None, None
        self.proc: subprocess.Popen | None = None

    def empezar(self, espera_url: float = 40) -> None:
        subir_kit(self.alias)
        raiz = raiz_servidor()
        orden = _ssh_lote(self.alias) + [
            "-o", "ExitOnForwardFailure=yes", "-L", f"127.0.0.1:{self.local}:127.0.0.1:{self.remoto}", self.alias,
            f"ESTUDIO_RAIZ={shlex.quote(raiz)} python3 {shlex.quote(raiz + '/_kit/respaldo.py')} drive-conectar"]
        self.proc = subprocess.Popen(orden, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True, start_new_session=True)
        hay_url = threading.Event()
        errores: list[str] = []
        threading.Thread(target=lambda: errores.extend(self.proc.stderr), daemon=True).start()

        def leer():
            for linea in self.proc.stdout:
                linea = linea.strip()
                # Sólo una dirección local de `authorize`: la página la pone en un
                # enlace, y un servidor comprometido podría mandar otra cosa.
                if linea.startswith("URL ") and URL_DRIVE.fullmatch(linea[4:]):
                    # En las pruebas los dos puertos difieren; en su máquina, no.
                    self.url = linea[4:].replace(f"127.0.0.1:{self.remoto}/", f"127.0.0.1:{self.local}/", 1)
                    self.estado = "esperando"
                    hay_url.set()
                elif linea == "LISTO":
                    self.estado = "listo"
                elif linea.startswith("FALLO "):
                    self.estado, self.motivo = "fallo", linea[6:][:300]
            self.proc.wait()
            if self.estado not in ("listo", "fallo"):
                err = "".join(errores)
                if "forwarding" in err.lower() or "address already in use" in err.lower():
                    self.motivo = (f"el puerto {self.local} de esta computadora está ocupado (¿otro rclone abierto?): "
                                   "ciérralo y vuelve a probar")
                else:
                    self.motivo = _traducir(err) if err.strip() else "se cortó antes de terminar"
                self.estado = "fallo"
            hay_url.set()

        threading.Thread(target=leer, daemon=True, name=f"drive-{self.alias}").start()
        plazo = threading.Timer(ESPERA_DRIVE, self.cancelar)
        plazo.daemon = True
        plazo.start()
        hay_url.wait(espera_url)
        if self.estado == "empezando":
            self.cancelar()
            self.estado, self.motivo = "fallo", "tu servidor no contestó a tiempo"

    def cancelar(self) -> None:
        if self.proc and self.proc.poll() is None:
            with contextlib.suppress(OSError):
                os.killpg(self.proc.pid, 15)

    def vista(self) -> dict:
        return {"estado": self.estado, "url": self.url, "motivo": self.motivo}
