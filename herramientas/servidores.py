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
import os
import re
import subprocess
import tempfile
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
    """`ssh` con la config de `carpeta()` si no es la de siempre."""
    if os.environ.get("ESTUDIO_SSH"):
        return ["ssh", "-F", str(_config()), "-o", f"UserKnownHostsFile={carpeta() / 'known_hosts'}"]
    return ["ssh"]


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
