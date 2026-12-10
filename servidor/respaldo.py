#!/usr/bin/env python3
"""Las copias de seguridad de una app, en SU servidor.

    python3 respaldo.py ahora <app> [--motivo a-mano|noche]   una copia ya
    python3 respaldo.py programar <app> [--utc HH:MM]          una cada noche (temporizador de systemd)
    python3 respaldo.py estado <app> [--json]                  la última, si falló, si va a Drive
    python3 respaldo.py lista <app>                            las que hay
    python3 respaldo.py enviar <app> [<archivo>]               los bytes de una (la última) por stdout
    python3 respaldo.py restaurar <app> <archivo>              la vuelve a poner (antes, otra copia)
    python3 respaldo.py adoptar <app> --proyecto <compose>     copia una app que ya estaba y la para
    python3 respaldo.py drive-conectar                         autoriza Google Drive (el token nace y se queda aquí)
    python3 respaldo.py drive-estado

Qué entra en una copia: cada base SQLite que haya en sus datos (con la copia
en caliente de SQLite, no el archivo a medias), el volcado de cada Postgres o
MySQL/MariaDB de su compose (`pg_dumpall`, `mysqldump`, dentro de su
contenedor: la contraseña no sale de él) y el resto de archivos de sus datos
(`./datos` o sus volúmenes con nombre). Se guarda en
`/srv/estudio/<app>/respaldos/` (700), las 14 últimas.

🔴 Corre como root en su servidor (decisión 469 del hub) y sólo toca lo de
su app: lee sus datos, escribe en su carpeta de copias y, con `restaurar` o
`adoptar`, para y arranca sus contenedores por nombre de proyecto, nunca en
lote (regla dura 12 del hub). Ni `down`, ni `rm`, ni `-v`.

🔴 El token de Google Drive nace en el servidor (`rclone authorize`, con un
túnel desde la computadora de ella para que su navegador lo apruebe) y vive
sólo en `<raíz>/_drive/rclone.conf` (600). No pasa por su computadora, ni por
Claude, ni por ningún registro: aquí no se imprime nunca.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import fcntl
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(os.environ.get("ESTUDIO_RAIZ") or "/srv/estudio")
APP_VALIDA = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
PROYECTO_VALIDO = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
ARCHIVO_VALIDO = re.compile(r"^[a-z0-9-]+-\d{8}T\d{6}Z-[a-z-]+\.tar\.gz$")
CUANTAS = int(os.environ.get("ESTUDIO_RESPALDOS_N") or 14)
SYSTEMD = Path(os.environ.get("ESTUDIO_SYSTEMD_DIR") or "/etc/systemd/system")
RCLONE = os.environ.get("ESTUDIO_RCLONE") or "rclone"
DRIVE = "estudio-drive"
SQLITE = b"SQLite format 3\x00"
#: La imagen entera, no un trozo: `postgrest` o `mysqld-exporter` no son bases.
POSTGRES = re.compile(r"(^|/)(postgres|postgresql|postgis|timescaledb|timescaledb-ha|pgvector)(:|@|$)", re.I)
MYSQL = re.compile(r"(^|/)(mysql|mysql-server|mariadb|percona|percona-server)(:|@|$)", re.I)
#: Lo que un contenedor monta del sistema y no son datos suyos.
DEL_SISTEMA = ("/etc/", "/dev/", "/proc/", "/sys/", "/run/", "/var/run/", "/usr/share/zoneinfo")
#: Los compañeros de una SQLite: van dentro de la copia en caliente.
SIDECARS = ("-wal", "-shm", "-journal")


def bien(t: str) -> None: print(f"✓ {t}", flush=True)
def nota(t: str) -> None: print(f"· {t}", flush=True)


class Fallo(Exception):
    pass


def sello(f) -> str:
    """El momento de una copia, sacado de su nombre: para ordenarlas."""
    m = re.search(r"-(\d{8}T\d{6}Z)-", f if isinstance(f, str) else f.name)
    return m.group(1) if m else ""


def ahora_utc() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def carpeta(app: str) -> Path:
    if not APP_VALIDA.match(app or ""):
        raise Fallo(f"«{app}» no sirve como nombre de app")
    return RAIZ / app


def carpeta_copias(app: str) -> Path:
    # Sólo dentro de una app preparada: crear <raíz>/<app> aquí (como root)
    # dejaba una carpeta de app a medias que nadie preparó (sexta revisión).
    if carpeta(app).is_symlink() or not carpeta(app).is_dir():
        raise Fallo(f"la app «{app}» no está preparada en este servidor")
    d = carpeta(app) / "respaldos"
    d.mkdir(mode=0o700, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def docker(*args: str, entrada: bytes | None = None, salida=None, timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], input=entrada, stdout=salida or subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=timeout)


# ── qué datos tiene la app ──────────────────────────────────────────────────

def contenedores(proyecto: str) -> list[dict]:
    """Los contenedores de ESE proyecto de compose (también los parados)."""
    if not shutil.which("docker"):
        return []
    r = docker("ps", "-a", "-q", "--filter", f"label=com.docker.compose.project={proyecto}")
    ids = r.stdout.decode().split()
    if r.returncode != 0 or not ids:
        return []
    r = docker("inspect", *ids)
    if r.returncode != 0:
        return []
    salida = []
    for c in json.loads(r.stdout or b"[]"):
        etiquetas = (c.get("Config") or {}).get("Labels") or {}
        imagen = (c.get("Config") or {}).get("Image") or ""
        tipo = "postgres" if POSTGRES.search(imagen) else "mysql" if MYSQL.search(imagen) else "app"
        salida.append({"id": c.get("Id", "")[:12], "nombre": (c.get("Name") or "").lstrip("/"),
                       "servicio": etiquetas.get("com.docker.compose.service", ""),
                       "carpeta": etiquetas.get("com.docker.compose.project.working_dir", ""),
                       "imagen": imagen, "tipo": tipo, "corriendo": bool((c.get("State") or {}).get("Running")),
                       "montajes": c.get("Mounts") or []})
    return salida


def fuentes(proyecto: str, base: Path, lista: list[dict] | None = None) -> tuple[list[dict], list[dict], list[str]]:
    """Dónde están sus datos: (carpetas o archivos, bases de servidor, lo que
    monta de fuera de su carpeta y no se copia).

    Cada fuente lleva una clave que no depende del nombre del proyecto
    (`bind:datos`, `file:clientes.db`, `vol:pgdata`): así una copia de la app
    que ya estaba se puede restaurar en la del kit, con el mismo compose."""
    carpetas: dict[str, dict] = {}
    bases = []
    fuera: list[str] = []
    lista = contenedores(proyecto) if lista is None else lista
    for c in lista:
        if c["tipo"] != "app":
            bases.append(c)
        for m in c["montajes"]:
            origen = Path(m.get("Source") or "")
            if m.get("Type") == "volume":
                nombre = m.get("Name") or ""
                clave = "vol:" + (nombre[len(proyecto) + 1:] if nombre.startswith(proyecto + "_") else nombre)
            elif m.get("Type") == "bind":
                try:
                    rel = origen.resolve().relative_to(base.resolve())
                except (ValueError, OSError):
                    if c["tipo"] == "app" and not (str(origen) + "/").startswith(DEL_SISTEMA):
                        fuera.append(str(origen))
                    continue  # la hora del sistema y lo demás de fuera: no se copia
                if origen.is_file():
                    clave = f"file:{rel.as_posix()}"
                elif origen.is_dir():
                    clave = f"bind:{rel.as_posix()}"
                else:
                    continue
            else:
                continue
            if clave in carpetas:
                carpetas[clave]["de_base"] |= c["tipo"] != "app"
                continue
            carpetas[clave] = {"clave": clave, "ruta": origen, "de_base": c["tipo"] != "app"}
    if not lista and (base / "datos").is_dir():
        # Sin contenedores (aún no se levantó, o docker no está): su ./datos.
        carpetas["bind:datos"] = {"clave": "bind:datos", "ruta": base / "datos", "de_base": False}
    # Si una carpeta está dentro de otra, sólo la de fuera.
    elegidas = []
    for f in sorted(carpetas.values(), key=lambda f: len(str(f["ruta"]))):
        if f["de_base"]:
            continue  # la de Postgres/MySQL: va su volcado, no sus archivos en vivo
        if any(str(f["ruta"]).startswith(str(e["ruta"]) + "/") for e in elegidas):
            continue
        elegidas.append(f)
    return elegidas, bases, sorted(set(fuera))


def copia_sqlite(ruta: Path, destino: Path) -> None:
    """La copia en caliente de SQLite: coherente aunque la app esté escribiendo."""
    origen = sqlite3.connect("file:" + urllib.parse.quote(str(ruta)) + "?mode=ro", uri=True, timeout=30)
    copia = sqlite3.connect(destino)
    try:
        origen.backup(copia)
    finally:
        copia.close()
        origen.close()


def es_sqlite(f: Path) -> bool:
    try:
        with open(f, "rb") as h:
            return h.read(16) == SQLITE
    except OSError:
        return False


# ── hacer una copia ─────────────────────────────────────────────────────────

def volcar_base(c: dict, destino: Path) -> None:
    if not c["corriendo"]:
        raise Fallo(f"su base «{c['servicio']}» está parada: no se puede volcar")
    if c["tipo"] == "postgres":
        orden = 'exec pg_dumpall --clean --if-exists -U "${POSTGRES_USER:-postgres}"'
    else:
        # Sólo sus bases: el esquema `mysql` no se puede borrar en MySQL 8
        # (ERROR 3552) y traería las contraseñas de otra instalación.
        orden = ('d=mysqldump; c=mysql; command -v mariadb-dump >/dev/null && d=mariadb-dump && c=mariadb; '
                 'export MYSQL_PWD="${MARIADB_ROOT_PASSWORD:-$MYSQL_ROOT_PASSWORD}"; '
                 'todas=$($c -uroot -N -e "SHOW DATABASES") || exit 1; '
                 'dbs=$(printf "%s\n" "$todas" | grep -Ev "^(mysql|information_schema|performance_schema|sys)$"); '
                 '[ -n "$dbs" ] || { echo "-- sin bases propias"; exit 0; }; '
                 'exec $d -uroot --databases $dbs --single-transaction --routines --events --add-drop-database')
    with open(destino, "wb") as f:
        r = docker("exec", c["nombre"], "sh", "-c", orden, salida=f, timeout=3600)
    if r.returncode != 0 or destino.stat().st_size == 0:
        raise Fallo(f"no se pudo volcar su base «{c['servicio']}»: {r.stderr.decode(errors='replace').strip()[-200:]}")


def hacer(app: str, motivo: str, proyecto: str | None = None, base: Path | None = None) -> Path:
    """Una copia en `respaldos/`; atómica: un corte no deja una a medias."""
    proyecto = proyecto or f"estudio-{app}"
    base = base or carpeta(app) / "app"
    copias = carpeta_copias(app)
    for vieja in copias.glob(".haciendo-*"):
        shutil.rmtree(vieja, ignore_errors=True)
    carpetas, bases, _ = fuentes(proyecto, base)
    if not carpetas and not bases:
        raise Fallo("no encuentro datos que copiar: ni ./datos ni volúmenes en su compose")
    sello = ahora_utc().strftime("%Y%m%dT%H%M%SZ")
    nombre = f"{app}-{sello}-{motivo}.tar.gz"
    trabajo = Path(tempfile.mkdtemp(prefix=".haciendo-", dir=copias))
    try:
        manifiesto = {"version": 1, "app": app, "proyecto": proyecto, "fecha": ahora_utc().isoformat(),
                      "motivo": motivo, "carpetas": [], "sqlite": [], "bases": []}
        with tarfile.open(trabajo / "copia.tar.gz", "w:gz") as tar:
            for i, f in enumerate(carpetas):
                raiz = f["ruta"]
                if f["clave"].startswith("file:"):
                    # Un archivo montado suelto (`./clientes.db:/app/clientes.db`).
                    st = raiz.stat()
                    if es_sqlite(raiz):
                        copia_sqlite(raiz, trabajo / "s.db")
                        tar.add(trabajo / "s.db", f"sqlite/{i}-0.db")
                        (trabajo / "s.db").unlink()
                        manifiesto["sqlite"].append({"clave": f["clave"], "ruta": ".", "archivo": f"sqlite/{i}-0.db",
                                                     "uid": st.st_uid, "gid": st.st_gid, "modo": st.st_mode & 0o7777})
                    else:
                        tar.add(raiz, f"archivos/{i}")
                        manifiesto["carpetas"].append({"clave": f["clave"], "archivo": f"archivos/{i}"})
                    continue
                # Las copias que dejaba un servicio `copias` de antes (`./datos/copias`)
                # no van dentro de cada copia: la harían crecer sin fin.
                todo = [r for r in sorted(raiz.rglob("*"))
                        if not (f["clave"].startswith("bind:") and r.relative_to(raiz).parts[0] == "copias")]
                omitir = set()
                for ruta in todo:
                    if ruta.is_file() and not ruta.is_symlink() and es_sqlite(ruta):
                        rel = ruta.relative_to(raiz).as_posix()
                        dentro = f"sqlite/{i}-{len(manifiesto['sqlite'])}.db"
                        destino = trabajo / "s.db"
                        copia_sqlite(ruta, destino)
                        st = ruta.stat()
                        tar.add(destino, dentro)
                        destino.unlink()
                        manifiesto["sqlite"].append({"clave": f["clave"], "ruta": rel, "archivo": dentro,
                                                     "uid": st.st_uid, "gid": st.st_gid, "modo": st.st_mode & 0o7777})
                        omitir.update(str(ruta) + s for s in ("", *SIDECARS))
                dentro_dir = f"archivos/{i}"
                manifiesto["carpetas"].append({"clave": f["clave"], "archivo": dentro_dir})
                for ruta in todo:
                    if str(ruta) in omitir or ruta.is_symlink() or not (ruta.is_file() or ruta.is_dir()):
                        continue
                    tar.add(ruta, f"{dentro_dir}/{ruta.relative_to(raiz).as_posix()}", recursive=False)
            for c in bases:
                dentro = f"bases/{c['servicio'] or c['nombre']}.sql"
                volcar_base(c, trabajo / "b.sql")
                tar.add(trabajo / "b.sql", dentro)
                (trabajo / "b.sql").unlink()
                manifiesto["bases"].append({"tipo": c["tipo"], "servicio": c["servicio"], "archivo": dentro})
            datos = json.dumps(manifiesto, ensure_ascii=False, indent=2).encode()
            info = tarfile.TarInfo("respaldo.json")
            info.size = len(datos)
            info.mtime = int(time.time())
            tar.addfile(info, io.BytesIO(datos))
        os.chmod(trabajo / "copia.tar.gz", 0o600)
        os.replace(trabajo / "copia.tar.gz", copias / nombre)
    finally:
        shutil.rmtree(trabajo, ignore_errors=True)
    podar(copias)
    return copias / nombre


def podar(copias: Path) -> None:
    """Las 14 últimas de cada noche o a mano. 🔴 Las de «antes de restaurar»
    y las «adoptadas» no se borran solas: pueden ser la única con lo que había
    antes (tres intentos fallidos se llevarían la buena)."""
    diarias = [f for f in copias.glob("*.tar.gz")
               if ARCHIVO_VALIDO.match(f.name) and f.name[:-7].split("Z-", 1)[1] in ("noche", "a-mano")]
    for vieja in sorted(diarias, key=sello)[:-CUANTAS] if len(diarias) > CUANTAS else []:
        vieja.unlink(missing_ok=True)


def apuntar(app: str, **datos) -> None:
    ruta = carpeta_copias(app) / "ultimo.json"
    try:
        actual = json.loads(ruta.read_text())
    except (OSError, ValueError):
        actual = {}
    actual.update(datos)
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(actual, ensure_ascii=False, indent=2) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, ruta)


@contextlib.contextmanager
def cerrojo(app: str):
    with open(carpeta_copias(app) / ".cerrojo", "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Fallo("ya se está haciendo una copia de esta app: espera a que termine") from None
        yield


@contextlib.contextmanager
def cerrojo_de_la_app(app: str):
    """El mismo cerrojo que construir, el gancho, la puerta y quitar
    (comun.sh): copiar o restaurar a la vez que se levanta la app leía o
    pisaba lo que otro estaba cambiando. Se espera, como ellos; quien ya lo
    tiene (ESTUDIO_CERROJO_DE) no lo vuelve a pedir."""
    if os.environ.get("ESTUDIO_CERROJO_DE") == app:
        yield
        return
    d = carpeta(app)
    if d.is_symlink() or not d.is_dir():
        raise Fallo(f"la app «{app}» no está preparada en este servidor")
    fd = os.open(d / ".cerrojo", os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        os.environ["ESTUDIO_CERROJO_DE"] = app
        try:
            yield
        finally:
            os.environ.pop("ESTUDIO_CERROJO_DE", None)
    finally:
        os.close(fd)


def orden_ahora(app: str, motivo: str) -> int:
    with cerrojo_de_la_app(app), cerrojo(app):
        try:
            archivo = hacer(app, motivo)
        except (Fallo, OSError, sqlite3.Error, subprocess.SubprocessError) as exc:
            apuntar(app, fallo=str(exc)[:300], fecha_fallo=ahora_utc().isoformat())
            raise Fallo(f"no se pudo hacer la copia: {exc}") from None
        tam = archivo.stat().st_size
        apuntar(app, fecha=ahora_utc().isoformat(), archivo=archivo.name, bytes=tam, fallo=None, fecha_fallo=None)
        bien(f"copia hecha: {archivo.name} ({tam // 1024 + 1} KB)")
        if drive_conectado():
            ok, motivo_drive = subir_a_drive(app, archivo)
            apuntar(app, drive="ok" if ok else f"fallo: {motivo_drive}", fecha_drive=ahora_utc().isoformat())
            (bien if ok else nota)("también en su Google Drive" if ok else f"no se pudo subir a su Google Drive: {motivo_drive}")
        else:
            apuntar(app, drive="no")
    return 0


# ── cada noche ──────────────────────────────────────────────────────────────

def orden_programar(app: str, utc: str) -> int:
    carpeta(app)
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", utc):
        raise Fallo("--utc: la hora como HH:MM")
    python = shutil.which("python3") or "/usr/bin/python3"
    nombre = f"estudio-respaldo-{app}"
    servicio = f"""# Lo escribe el kit estudio (respaldo.py programar). La copia nocturna de «{app}».
[Unit]
Description=Copia de seguridad de la app {app} (kit estudio)

[Service]
Type=oneshot
Environment=ESTUDIO_RAIZ={RAIZ}
ExecStart={python} {RAIZ}/_kit/respaldo.py ahora {app} --motivo noche
Nice=10
IOSchedulingClass=idle
"""
    temporizador = f"""# Lo escribe el kit estudio (respaldo.py programar).
[Unit]
Description=Copia de seguridad cada noche de la app {app} (kit estudio)

[Timer]
OnCalendar=*-*-* {utc}:00 UTC
RandomizedDelaySec=20min
Persistent=true

[Install]
WantedBy=timers.target
"""
    SYSTEMD.mkdir(parents=True, exist_ok=True)
    (SYSTEMD / f"{nombre}.service").write_text(servicio)
    (SYSTEMD / f"{nombre}.timer").write_text(temporizador)
    for orden in (["systemctl", "daemon-reload"], ["systemctl", "enable", "--now", f"{nombre}.timer"]):
        r = subprocess.run(orden, capture_output=True, text=True)
        if r.returncode != 0:
            raise Fallo(f"systemd no aceptó el temporizador: {r.stderr.strip()[-200:]}")
    apuntar(app, programada=utc)
    bien(f"una copia cada noche a las {utc} (hora UTC del servidor), y se guardan las {CUANTAS} últimas")
    return 0


# ── mirar ───────────────────────────────────────────────────────────────────

def estado(app: str) -> dict:
    d = carpeta(app)
    copias = d / "respaldos"
    try:
        ultimo = json.loads((copias / "ultimo.json").read_text())
    except (OSError, ValueError):
        ultimo = {}
    lista = sorted((f for f in copias.glob("*.tar.gz") if ARCHIVO_VALIDO.match(f.name)), key=sello) \
        if copias.is_dir() else []
    programada = (SYSTEMD / f"estudio-respaldo-{app}.timer").exists()
    return {"app": app, "ultima": ultimo.get("fecha"), "archivo": ultimo.get("archivo"), "bytes": ultimo.get("bytes"),
            "fallo": ultimo.get("fallo"), "fecha_fallo": ultimo.get("fecha_fallo"),
            "drive": "conectado" if drive_conectado() else "no conectado", "drive_ultima": ultimo.get("drive"),
            "programada": ultimo.get("programada") if programada else None, "cuantas": len(lista)}


def orden_estado(app: str, como_json: bool) -> int:
    e = estado(app)
    if como_json:
        print(json.dumps(e, ensure_ascii=False))
        return 0
    print(f"última copia:  {e['ultima'] or 'ninguna todavía'}" + (f" ({e['archivo']})" if e["archivo"] else ""))
    if e["fallo"]:
        print(f"último fallo:  {e['fecha_fallo']}: {e['fallo']}")
    print(f"cada noche:    {e['programada'] + ' UTC' if e['programada'] else 'no (respaldo <app> programar)'}")
    print(f"guardadas:     {e['cuantas']} en el servidor")
    print(f"google drive:  {e['drive']}" + (f" (la última: {e['drive_ultima']})" if e["drive_ultima"] not in (None, "no") else ""))
    return 0


def orden_lista(app: str) -> int:
    copias = carpeta(app) / "respaldos"
    fs = sorted((f for f in copias.glob("*.tar.gz") if ARCHIVO_VALIDO.match(f.name)), key=sello) \
        if copias.is_dir() else []
    if not fs:
        print("todavía no hay ninguna copia")
    for f in fs:
        print(f"{f.name}  {f.stat().st_size // 1024 + 1} KB")
    return 0


def archivo_de(app: str, nombre: str | None) -> Path:
    copias = carpeta(app) / "respaldos"
    if nombre:
        if not ARCHIVO_VALIDO.match(nombre) or not nombre.startswith(app + "-"):
            raise Fallo(f"«{nombre}» no es una copia de {app} (mira: respaldo {app} lista)")
        f = copias / nombre
    else:
        fs = sorted((f for f in copias.glob("*.tar.gz") if ARCHIVO_VALIDO.match(f.name)), key=sello) \
            if copias.is_dir() else []
        if not fs:
            raise Fallo("todavía no hay ninguna copia")
        f = fs[-1]
    if not f.is_file():
        raise Fallo(f"no está la copia {nombre}")
    return f


def orden_enviar(app: str, nombre: str | None) -> int:
    f = archivo_de(app, nombre)
    sys.stderr.write(f"{f.name}\n")
    with open(f, "rb") as h:
        shutil.copyfileobj(h, sys.stdout.buffer)
    return 0


# ── restaurar ───────────────────────────────────────────────────────────────

def miembro_seguro(nombre: str) -> bool:
    partes = Path(nombre).parts
    return bool(partes) and not Path(nombre).is_absolute() and ".." not in partes


def destino_de(clave: str, proyecto: str, base: Path) -> Path:
    tipo, _, resto = clave.partition(":")
    if tipo in ("bind", "file"):
        if not miembro_seguro(resto) and resto != ".":
            raise Fallo(f"la copia trae una carpeta rara ({clave})")
        return base / resto
    r = docker("volume", "inspect", "-f", "{{.Mountpoint}}", f"{proyecto}_{resto}")
    if r.returncode != 0:
        raise Fallo(f"su app no tiene el volumen «{resto}»: publícala primero y vuelve a restaurar")
    return Path(r.stdout.decode().strip())


def escribir_dentro(destino: Path, ruta: Path, origen, modo: int, uid: int, gid: int) -> None:
    """Un archivo de la copia, sólo dentro de `destino` y sin seguir enlaces:
    un enlace en sus datos no puede llevar la escritura a otro sitio."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    real = ruta.parent.resolve() / ruta.name
    if real != destino.resolve() and destino.resolve() not in real.parents:
        raise Fallo(f"la copia apunta fuera de sus datos ({ruta}): no la restauro")
    if ruta.is_symlink():
        ruta.unlink()
    fd = os.open(real, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as h:
        shutil.copyfileobj(origen, h)
    os.chmod(real, modo & 0o7777)
    with contextlib.suppress(PermissionError):
        os.chown(real, uid, gid)


#: Lo que `pg_dumpall --clean` siempre provoca y no es un fallo: su propio
#: rol, que no se puede borrar ni volver a crear.
PG_NORMAL = ("current user cannot be dropped", "already exists")


def poner_volcado(c: dict, tipo: str, origen) -> None:
    orden = ('exec psql -q -U "${POSTGRES_USER:-postgres}" -d postgres' if tipo == "postgres" else
             'd=mysql; command -v mariadb >/dev/null && d=mariadb; '
             'MYSQL_PWD="${MARIADB_ROOT_PASSWORD:-$MYSQL_ROOT_PASSWORD}" exec $d -uroot')
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(["docker", "exec", "-i", c["nombre"], "sh", "-c", orden],
                                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err)
        assert proc.stdin
        try:
            shutil.copyfileobj(origen, proc.stdin)   # por partes: un volcado grande no entra en memoria
        except BrokenPipeError:
            pass
        finally:
            proc.stdin.close()
        rc = proc.wait(timeout=3600)
        err.seek(0)
        salida = err.read().decode(errors="replace")
    # psql sale con 0 aunque falle algo: se mira lo que dijo.
    errores = [l for l in salida.splitlines() if "ERROR" in l and not any(x in l for x in PG_NORMAL)]
    if rc != 0 or errores:
        raise Fallo(f"su base «{c['servicio']}» no aceptó la copia: " + " | ".join((errores or [salida.strip()])[-2:])[-300:])


def esperar_base(c: dict) -> None:
    prueba = ('pg_isready -q -U "${POSTGRES_USER:-postgres}"' if c["tipo"] == "postgres" else
              'MYSQL_PWD="${MARIADB_ROOT_PASSWORD:-$MYSQL_ROOT_PASSWORD}" mysqladmin -uroot ping >/dev/null 2>&1 '
              '|| MYSQL_PWD="${MARIADB_ROOT_PASSWORD:-$MYSQL_ROOT_PASSWORD}" mariadb-admin -uroot ping')
    fin = time.time() + float(os.environ.get("ESTUDIO_ESPERA_BASE") or 90)
    while docker("exec", c["nombre"], "sh", "-c", prueba).returncode != 0:
        if time.time() > fin:
            raise Fallo(f"su base «{c['servicio']}» no arrancó a tiempo")
        time.sleep(2)


def orden_restaurar(app: str, nombre: str) -> int:
    f = archivo_de(app, nombre)
    proyecto, base = f"estudio-{app}", carpeta(app) / "app"
    with cerrojo(app):
        with tarfile.open(f, "r:gz") as tar:
            try:
                manifiesto = json.load(tar.extractfile("respaldo.json"))
            except (KeyError, ValueError, TypeError):
                raise Fallo("esa copia no trae su índice (respaldo.json): no la restauro a ciegas") from None
            lista = contenedores(proyecto)
            if not lista:
                raise Fallo(f"«{app}» no tiene contenedores en este servidor: publícala primero y vuelve a restaurar")
            # Antes de pisar nada, una copia de lo que hay ahora.
            try:
                antes = hacer(app, "antes-de-restaurar")
                nota(f"lo de ahora queda en {antes.name}, por si hay que volver")
            except Fallo as exc:
                if "no encuentro datos" not in str(exc):
                    raise
            r = docker("compose", "-p", proyecto, "stop")
            if r.returncode != 0:
                raise Fallo(f"no se pudo parar la app: {r.stderr.decode(errors='replace').strip()[-200:]}")
            nota("app parada mientras se restaura")
            try:
                for c_ in manifiesto.get("carpetas", []):
                    destino = destino_de(c_["clave"], proyecto, base)
                    if c_["clave"].startswith("file:"):
                        m = tar.getmember(c_["archivo"])
                        with tar.extractfile(m) as origen:
                            escribir_dentro(destino.parent, destino, origen, m.mode, m.uid, m.gid)
                        continue
                    prefijo = c_["archivo"] + "/"
                    for m in tar.getmembers():
                        if not m.name.startswith(prefijo):
                            continue
                        rel = m.name[len(prefijo):]
                        if not miembro_seguro(rel):
                            continue
                        ruta = destino / rel
                        if m.isdir():
                            if ruta.is_symlink():
                                ruta.unlink()
                            ruta.mkdir(parents=True, exist_ok=True)
                            if destino.resolve() not in ruta.resolve().parents and ruta.resolve() != destino.resolve():
                                raise Fallo(f"la copia apunta fuera de sus datos ({ruta}): no la restauro")
                            os.chmod(ruta, m.mode & 0o7777)
                            with contextlib.suppress(PermissionError):
                                os.chown(ruta, m.uid, m.gid)
                        elif m.isfile():
                            with tar.extractfile(m) as origen:
                                escribir_dentro(destino, ruta, origen, m.mode, m.uid, m.gid)
                for s in manifiesto.get("sqlite", []):
                    if s["ruta"] != "." and not miembro_seguro(s["ruta"]):
                        continue
                    destino = destino_de(s["clave"], proyecto, base)
                    ruta = destino if s["ruta"] == "." else destino / s["ruta"]
                    for extra in SIDECARS:
                        Path(str(ruta) + extra).unlink(missing_ok=True)
                    with tar.extractfile(s["archivo"]) as origen:
                        escribir_dentro(destino.parent if s["ruta"] == "." else destino, ruta, origen,
                                        s.get("modo", 0o644), s.get("uid", 0), s.get("gid", 0))
                    bien(f"base {s['clave'].partition(':')[2] if s['ruta'] == '.' else s['ruta']} restaurada")
                for b in manifiesto.get("bases", []):
                    c = next((x for x in lista if x["servicio"] == b["servicio"]), None)
                    if not c:
                        raise Fallo(f"su app ya no tiene el servicio «{b['servicio']}»: esa base no se puede poner")
                    docker("start", c["nombre"])
                    c["corriendo"] = True
                    esperar_base(c)
                    with tar.extractfile(b["archivo"]) as origen:
                        poner_volcado(c, b["tipo"], origen)
                    if b["tipo"] == "postgres":
                        # `pg_dumpall` trae las contraseñas de cuando se copió (de
                        # la app vieja, si se adoptó): la de su .env de ahora, que
                        # vive en el contenedor y no sale de él, vuelve a mandar.
                        docker("exec", "-i", c["nombre"], "sh", "-c",
                               '[ -n "$POSTGRES_PASSWORD" ] || exit 0; exec psql -q -v ON_ERROR_STOP=1 '
                               '-v u="${POSTGRES_USER:-postgres}" -v pw="$POSTGRES_PASSWORD" '
                               '-U "${POSTGRES_USER:-postgres}" -d postgres',
                               entrada=b"ALTER ROLE :\"u\" WITH PASSWORD :'pw';\n")
                    bien(f"base «{b['servicio']}» restaurada")
            finally:
                r = docker("compose", "-p", proyecto, "start")
                (bien if r.returncode == 0 else nota)("app en marcha otra vez" if r.returncode == 0
                                                       else "la app no arrancó sola: reconstruir <app>")
    bien(f"restaurada la copia {f.name}")
    return 0


# ── una app que ya estaba (la montó otro, p. ej. su Claude de antes) ────────

def orden_adoptar(app: str, proyecto: str) -> int:
    """Con su sí: copia los datos de la app que ya corría en otro proyecto de
    compose (para restaurarlos en la del kit) y la para, sin borrar nada.
    Sus líneas de cron que la levantaban se comentan, no se borran."""
    if not PROYECTO_VALIDO.match(proyecto or ""):
        raise Fallo("--proyecto: el nombre de su proyecto de compose (lo enseña mirar)")
    if proyecto == f"estudio-{app}":
        raise Fallo("ése ya es el de esta app")
    if proyecto.startswith("estudio-"):
        # Otra app del estudio: adoptarla la pararía y le copiaría los datos.
        raise Fallo(f"«{proyecto}» es una app del estudio, no la que ya tenía: ésa no se adopta")
    lista = contenedores(proyecto)
    if not lista:
        raise Fallo(f"no hay ningún proyecto de compose «{proyecto}» en este servidor")
    base = Path(next((c["carpeta"] for c in lista if c["carpeta"]), "/nonexistent"))
    # Su carpeta de trabajo es la raíz de lo que se copia: una carpeta de casa
    # entera se llevaría su ~/.ssh, sus .env y lo de otras apps.
    if base in (Path("/"), Path("/root"), Path("/home"), Path("/srv"), Path("/opt")) or base.parent == Path("/home"):
        raise Fallo(f"«{proyecto}» trabaja en {base}, una carpeta demasiado general: esto se pasa a mano")
    _, _, fuera = fuentes(proyecto, base, lista)
    if fuera:
        raise Fallo(f"«{proyecto}» guarda datos fuera de su carpeta ({', '.join(fuera)}): no la paro sin poder "
                    "copiarlos; esto se pasa a mano")
    # Primero se para lo que escribe (no sus bases, que hacen falta para el
    # volcado): así no se pierde lo escrito entre la copia y parar.
    escriben = sorted({c["servicio"] for c in lista if c["tipo"] == "app" and c["corriendo"] and c["servicio"]})
    if escriben:
        r = docker("compose", "-p", proyecto, "stop", *escriben)
        if r.returncode != 0:
            raise Fallo(f"no se pudo parar «{proyecto}»: {r.stderr.decode(errors='replace').strip()[-200:]}")
    try:
        with cerrojo(app):
            archivo = hacer(app, "adoptada", proyecto=proyecto, base=base)
    except BaseException:
        docker("compose", "-p", proyecto, "start")   # sin copia, se queda como estaba
        raise
    bien(f"sus datos copiados en {archivo.name}")
    r = docker("compose", "-p", proyecto, "stop")
    if r.returncode != 0:
        raise Fallo(f"no se pudo parar «{proyecto}»: {r.stderr.decode(errors='replace').strip()[-200:]}")
    bien(f"«{proyecto}» parada (no se borró nada: `docker compose -p {proyecto} start` la vuelve a levantar)")
    tocadas = comentar_cron(str(base))
    if tocadas:
        nota(f"{tocadas} línea(s) del cron de root que la levantaban, comentadas con «# estudio-adoptar:» (no borradas)")
    nota(f"ahora: publicar {app}, y después respaldo {app} restaurar {archivo.name}")
    return 0


def comentar_cron(carpeta_vieja: str) -> int:
    if not shutil.which("crontab") or carpeta_vieja in ("", "/"):
        return 0
    r = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
    if r.returncode != 0:
        return 0
    # La carpeta entera, no un trozo: /root/app no es /root/app2.
    suya = re.compile(re.escape(carpeta_vieja.rstrip("/")) + r"(?=/|\s|$|['\";&|)])")
    lineas, n = [], 0
    for l in r.stdout.splitlines():
        if suya.search(l) and not l.lstrip().startswith("#"):
            lineas.append(f"# estudio-adoptar: {l}")
            n += 1
        else:
            lineas.append(l)
    if n:
        r = subprocess.run(["crontab", "-"], input="\n".join(lineas) + "\n", text=True, capture_output=True)
        if r.returncode != 0:
            nota(f"no pude comentar su cron ({r.stderr.strip()[-120:]}): quítalo a mano o la volverá a levantar")
            return 0
    return n


# ── Google Drive ────────────────────────────────────────────────────────────

def conf_drive() -> Path:
    return RAIZ / "_drive" / "rclone.conf"


def drive_conectado() -> bool:
    return conf_drive().is_file() and shutil.which(RCLONE) is not None


def limpio(texto: str) -> str:
    """Una línea de rclone, sin nada que parezca un token."""
    texto = re.sub(r"\{.*\}", "{…}", texto.replace("\n", " "))
    texto = re.sub(r"(ya29\.|1//)[\w.-]+", "…", texto)
    return texto.strip()[-200:]


def subir_a_drive(app: str, archivo: Path) -> tuple[bool, str]:
    destino = f"{DRIVE}:Estudio/{app}"
    base = [RCLONE, "--config", str(conf_drive()), "--low-level-retries", "3", "--retries", "2"]
    try:
        r = subprocess.run(base + ["copyto", str(archivo), f"{destino}/{archivo.name}"],
                           capture_output=True, text=True, timeout=3600)
        if r.returncode != 0:
            return False, limpio(r.stderr.strip().splitlines()[-1] if r.stderr.strip() else f"salió {r.returncode}")
        r = subprocess.run(base + ["lsf", "--files-only", destino], capture_output=True, text=True, timeout=300)
        if r.returncode == 0:
            suyas = sorted((n for n in r.stdout.split() if ARCHIVO_VALIDO.match(n) and n.startswith(app + "-")
                            and n[:-7].split("Z-", 1)[1] in ("noche", "a-mano")), key=sello)
            for vieja in suyas[:-CUANTAS] if len(suyas) > CUANTAS else []:
                subprocess.run(base + ["deletefile", "--drive-use-trash=false", f"{destino}/{vieja}"],
                               capture_output=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, limpio(str(exc))
    return True, "ok"


def orden_drive_conectar() -> int:
    """`rclone authorize` aquí, con su navegador al otro lado del túnel. Lo
    que sale por stdout son líneas `URL …`, `LISTO` o `FALLO …`: nunca el token."""
    if not shutil.which(RCLONE):
        print("FALLO falta rclone en el servidor: instalar rclone", flush=True)
        return 1
    alcance = base64.urlsafe_b64encode(json.dumps({"scope": "drive.file"}).encode()).decode().rstrip("=")
    carpeta_drive = conf_drive().parent
    carpeta_drive.mkdir(mode=0o700, parents=True, exist_ok=True)
    pidf = carpeta_drive / "authorize.pid"
    # Uno anterior que se quedó esperando (ella cerró la página): ocupa el
    # puerto de Google y el nuevo no podría escuchar. Por su pid y sólo si es él.
    with contextlib.suppress(OSError, ValueError):
        viejo = int(pidf.read_text().strip())
        orden_viejo = Path(f"/proc/{viejo}/cmdline").read_bytes()
        if b"rclone" in orden_viejo and b"authorize" in orden_viejo:
            os.kill(viejo, 15)
            time.sleep(0.5)
    proc = subprocess.Popen([RCLONE, "authorize", "drive", alcance, "--auth-no-open-browser"],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    pidf.write_text(f"{proc.pid}\n")
    url_dicha, dentro, token = False, False, []
    # `authorize` espera a Google sin plazo: éste lo corta aunque no diga nada.
    plazo = threading.Timer(float(os.environ.get("ESTUDIO_ESPERA_DRIVE") or 600), proc.kill)
    plazo.daemon = True
    plazo.start()
    assert proc.stdout
    for linea in proc.stdout:
        if not url_dicha:
            m = re.search(r"http://127\.0\.0\.1:\d+/auth\?state=[\w.~-]+", linea)
            if m:
                print(f"URL {m.group(0)}", flush=True)
                url_dicha = True
        if "--->" in linea:
            dentro = True
            continue
        if "<---" in linea:
            dentro = False
            continue
        if dentro:
            token.append(linea.strip())
    proc.wait()
    plazo.cancel()
    pidf.unlink(missing_ok=True)
    try:
        datos = json.loads("".join(token))
        if not (isinstance(datos, dict) and datos.get("refresh_token")):
            raise ValueError
    except ValueError:
        print("FALLO Google no dio el permiso (¿se cerró la página o pasó el tiempo?)", flush=True)
        return 1
    conf = conf_drive()
    conf.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(conf.parent, 0o700)
    tmp = conf.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as h:
        h.write(f"[{DRIVE}]\ntype = drive\nscope = drive.file\ntoken = {json.dumps(datos, separators=(',', ':'))}\n")
    os.replace(tmp, conf)
    r = subprocess.run([RCLONE, "--config", str(conf), "mkdir", f"{DRIVE}:Estudio"], capture_output=True, text=True,
                       timeout=120)
    if r.returncode != 0:
        print(f"FALLO conectado, pero no pude crear la carpeta Estudio: {limpio(r.stderr)}", flush=True)
        return 1
    print("LISTO", flush=True)
    return 0


def orden_drive_estado() -> int:
    print("conectado" if drive_conectado() else "no conectado")
    return 0


def main(argv: list[str]) -> int:
    a = argparse.ArgumentParser(prog="respaldo.py")
    sub = a.add_subparsers(dest="orden", required=True)
    s = sub.add_parser("ahora"); s.add_argument("app"); s.add_argument("--motivo", default="a-mano", choices=["a-mano", "noche"])
    s = sub.add_parser("programar"); s.add_argument("app"); s.add_argument("--utc", default="08:30")
    s = sub.add_parser("estado"); s.add_argument("app"); s.add_argument("--json", action="store_true")
    s = sub.add_parser("lista"); s.add_argument("app")
    s = sub.add_parser("enviar"); s.add_argument("app"); s.add_argument("archivo", nargs="?")
    s = sub.add_parser("restaurar"); s.add_argument("app"); s.add_argument("archivo")
    s = sub.add_parser("adoptar"); s.add_argument("app"); s.add_argument("--proyecto", required=True)
    sub.add_parser("drive-conectar")
    sub.add_parser("drive-estado")
    x = a.parse_args(argv)
    try:
        if x.orden == "ahora":
            return orden_ahora(x.app, x.motivo)
        if x.orden == "programar":
            return orden_programar(x.app, x.utc)
        if x.orden == "estado":
            return orden_estado(x.app, x.json)
        if x.orden == "lista":
            return orden_lista(x.app)
        if x.orden == "enviar":
            return orden_enviar(x.app, x.archivo)
        if x.orden == "restaurar":
            with cerrojo_de_la_app(x.app):
                return orden_restaurar(x.app, x.archivo)
        if x.orden == "adoptar":
            with cerrojo_de_la_app(x.app):
                return orden_adoptar(x.app, x.proyecto)
        if x.orden == "drive-conectar":
            return orden_drive_conectar()
        return orden_drive_estado()
    except Fallo as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
