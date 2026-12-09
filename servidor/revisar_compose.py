#!/usr/bin/env python3
"""Revisa el compose de una app antes de levantarla y da sus límites.

Lee por la entrada lo que imprime `docker compose config --format json` (el
compose ya resuelto: rutas absolutas, `extends` aplicados) y, si todo está
bien, escribe por la salida el archivo de límites que se le suma con `-f`:
memoria y CPU por servicio y, si va detrás de un proxy en contenedor, su red.

🔴 Por qué existe aunque el servidor sea suyo y entre como root: lo escribe
Claude, y en un VPS pequeño una app sin límite de memoria tumba todo lo
demás; y Docker publica sus puertos POR ENCIMA del cortafuegos, así que un
`ports: 8000:8000` deja la app abierta a internet aunque ufw diga que no.
Por eso cada puerto va sólo a 127.0.0.1 y al que se le dio a la app.

Lo que no deja pasar, cada cosa con su motivo en llano:
- `privileged`, `cap_add`, `devices`, `security_opt` sin confinar;
- la red, el pid, el ipc o los usuarios del servidor (`network_mode: host`…);
- el socket de Docker y cualquier carpeta fuera de la de la app, también
  por un volumen con `driver_opts.device`, un `secrets`/`configs` con
  `file:`, `volumes_from` o `sysctls`;
- un puerto publicado fuera de 127.0.0.1 o distinto del suyo;
- una red de fuera que no sea la del proxy que se le configuró;
- un volumen `external` que no es de esta app (los datos de otra, C-0550) y
  un `build.additional_contexts` con una carpeta de fuera;
- un volumen con `name:` de otro, un `env_file` o un `label_file` de fuera
  de la app, `build.ssh` y un `build.dockerfile` de fuera (C-0551).

La excepción, una sola y decidida por ELLA (C-0549 del hub): la puerta
pública de un servicio que termina su propio TLS y no puede ir detrás del
proxy. No la da el compose: la escribe `puertos.sh` como root en
`<raíz>/<app>/puertos-publicos` («servicio N/tcp») tras su sí en la tarjeta
«confirmar». Ese servicio publica ese puerto y nada más, y a cambio cumple
condiciones duras (sin root, sólo lectura, sin permisos, imagen fijada,
montajes de sólo lectura) y se le imponen límites más bajos.

Sólo librería estándar: corre en el servidor, donde no se instala nada para esto.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys

LOOPBACK = {"127.0.0.1", "::1"}
#: Dónde escucha la puerta pública: en todas las direcciones, que es lo que
#: pide un receptor de internet. Una IP concreta del servidor no se admite:
#: no hace falta y es otra forma de que el puerto no sea el que se decidió.
TODAS = {"", "0.0.0.0", "::"}
SERVICIO_VALIDO = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,62}$")
LINEA_PUBLICA = re.compile(r"^([a-z0-9][a-z0-9_.-]{0,62}) ([1-9][0-9]{3,4})/tcp\n$")
USUARIO_NO_ROOT = re.compile(r"^[1-9][0-9]*(:[0-9]+)?$")
#: Lo que se le impone al servicio público, diga lo que diga su compose: está
#: en internet, así que si algo sale mal, que tenga poco con qué hacer daño.
LIMITES_PUBLICO = {"mem_limit": "128m", "cpus": 0.25, "pids_limit": 64, "read_only": True,
                   "cap_drop": ["ALL"], "security_opt": ["no-new-privileges:true"]}


def puerto_publico_valido(n: int) -> bool:
    """Ni los de sistema (<1024) ni los de las apps del estudio (8100-8999)."""
    return 1024 <= n <= 65535 and not 8100 <= n <= 8999


def leer_publicos(ruta: str) -> tuple[str, int]:
    """La puerta pública que decidió ella, o ValueError. Falla cerrado: un
    enlace, algo que no es un archivo, uno que no es de quien revisa (root en
    el servidor) o que otro puede escribir, o una línea que no es exactamente
    «servicio N/tcp», no abren nada."""
    try:
        st = os.lstat(ruta)
    except OSError as exc:
        raise ValueError(f"no se puede leer ({exc.strerror})") from exc
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise ValueError("no es un archivo normal")
    try:
        fd = os.open(ruta, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError as exc:
        raise ValueError(f"no se puede leer ({exc.strerror})") from exc
    with os.fdopen(fd, "rb") as f:
        # Lo que se lee es lo que se comprueba: el mismo archivo abierto.
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("no es un archivo normal")
        if st.st_uid != os.geteuid():
            raise ValueError("no lo escribió el estudio (no es de root)")
        if st.st_mode & 0o022:
            raise ValueError("otros lo pueden cambiar")
        contenido = f.read(200)
    m = LINEA_PUBLICA.match(contenido.decode("ascii", "replace"))
    if not m or not puerto_publico_valido(int(m.group(2))):
        raise ValueError("no es una línea «servicio N/tcp» con un puerto que se pueda abrir")
    return m.group(1), int(m.group(2))


def _imagen_fijada(imagen: str) -> bool:
    """Con su digest o con una versión que no sea `latest`: lo que corre en
    internet no cambia solo con un `pull`."""
    if "@sha256:" in imagen:
        return True
    ultima = imagen.rsplit("/", 1)[-1]
    return ":" in ultima and ultima.rsplit(":", 1)[1] not in ("", "latest")


def dentro(ruta: str, carpeta: str) -> bool:
    try:
        r = os.path.realpath(ruta)
        c = os.path.realpath(carpeta)
    except (OSError, ValueError):
        return False
    return r == c or r.startswith(c.rstrip("/") + "/")


def _revisar_publico(nombre: str, s: dict, n: int) -> list[str]:
    """Las condiciones duras del servicio que ella abrió a internet."""
    errores: list[str] = []
    puertos = s.get("ports") or []
    if len(puertos) != 1 or not isinstance(puertos[0], dict):
        errores.append(f"{nombre}: está en internet y publica exactamente un puerto, el {n}")
    else:
        p = puertos[0]
        if str(p.get("published") or "") != str(n):
            errores.append(f"{nombre}: publica el {p.get('published')}, y la puerta que decidiste es el {n}")
        if str(p.get("protocol") or "tcp") != "tcp":
            errores.append(f"{nombre}: la puerta es {n}/tcp, no {p.get('protocol')}")
        if str(p.get("host_ip") or "") not in TODAS:
            errores.append(f"{nombre}: la puerta va en todas las direcciones (\"{n}:…\"), no en {p.get('host_ip')}")
    if s.get("read_only") is not True:
        errores.append(f"{nombre}: está en internet y va con `read_only: true` (que no pueda cambiar sus archivos)")
    if "ALL" not in [str(c).upper() for c in (s.get("cap_drop") or [])]:
        errores.append(f"{nombre}: está en internet y va con `cap_drop: [ALL]` (sin permisos de sistema)")
    if not USUARIO_NO_ROOT.match(str(s.get("user") or "")):
        errores.append(f"{nombre}: está en internet y no corre como root: `user: \"1000:1000\"` (o el uid de su imagen)")
    if s.get("build"):
        errores.append(f"{nombre}: está en internet y usa una imagen publicada (`image:`), no una que se construye aquí")
    imagen = str(s.get("image") or "")
    if not imagen:
        errores.append(f"{nombre}: le falta su `image:`")
    elif not _imagen_fijada(imagen):
        errores.append(f"{nombre}: `{imagen}` cambia sola; fíjala con su versión, o mejor con su digest (@sha256:…)")
    for v in s.get("volumes") or []:
        # Un tmpfs es memoria, no algo del servidor: no hace falta que sea de sólo lectura.
        if isinstance(v, dict) and v.get("type") != "tmpfs" and v.get("read_only") is not True:
            errores.append(f"{nombre}: está en internet y monta {v.get('source') or v.get('target')} "
                           "para escribir; sólo lectura (`:ro`)")
    return errores


def _contexto_local(valor: str) -> bool:
    """Si un contexto extra del build es una carpeta de este servidor. Una
    imagen (`docker-image://`), otro servicio (`service:`) o una dirección
    (`https://`, `git://`) no lo son: no leen nada de aquí."""
    return not (re.match(r"^[a-z][a-z0-9+.-]*://", valor) or valor.startswith("service:"))


def _rutas(valor) -> list[str]:
    """Las rutas de `env_file` o `label_file`: un texto, una lista de textos
    o, en la forma larga, de `{path: …}`."""
    if isinstance(valor, (str, dict)):
        valor = [valor]
    if not isinstance(valor, list):
        return []
    return [str(v.get("path") or "") if isinstance(v, dict) else str(v) for v in valor]


def revisar(config: dict, carpeta: str, puerto: int, red: str | None = None,
            publico: tuple[str, int] | None = None, app: str | None = None) -> list[str]:
    """Lo que está mal, una frase por cosa; vacío si se puede levantar.
    `publico` es la puerta que ella decidió (`leer_publicos`), o None. `app`
    dice qué volúmenes `external` son suyos; sin ella, ninguno."""
    errores: list[str] = []
    servicios = config.get("services")
    if not isinstance(servicios, dict) or not servicios:
        return ["el compose no tiene ningún servicio"]
    servicio_publico, n_publico = publico if publico else (None, None)
    for nombre, s in servicios.items():
        if not isinstance(s, dict):
            errores.append(f"{nombre}: no se entiende su definición")
            continue
        if s.get("privileged"):
            errores.append(f"{nombre}: `privileged` le da el servidor entero; no hace falta para una app")
        if s.get("cap_add"):
            errores.append(f"{nombre}: `cap_add` le da permisos de administrador del servidor")
        if s.get("devices"):
            errores.append(f"{nombre}: `devices` le da aparatos del servidor")
        for opcion in s.get("security_opt") or []:
            if "unconfined" in str(opcion) or "disable" in str(opcion):
                errores.append(f"{nombre}: `security_opt: {opcion}` le quita el aislamiento")
        for clave in ("network_mode", "pid", "ipc", "userns_mode", "uts", "cgroup"):
            valor = str(s.get(clave) or "")
            if valor == "host" or valor.startswith("container:"):
                errores.append(f"{nombre}: `{clave}: {valor}` comparte el del servidor o el de otro contenedor")
            elif servicio_publico and nombre != servicio_publico and valor == f"service:{servicio_publico}":
                errores.append(f"{nombre}: `{clave}: {valor}` lo mete en el servicio que está en internet")
        if s.get("volumes_from"):
            errores.append(f"{nombre}: `volumes_from` monta lo de otro contenedor del servidor")
        if s.get("sysctls"):
            errores.append(f"{nombre}: `sysctls` cambia el núcleo del servidor; una app no lo necesita")
        construir = s.get("build")
        contexto = construir.get("context") if isinstance(construir, dict) else construir
        if contexto and not dentro(str(contexto), carpeta):
            errores.append(f"{nombre}: construye desde fuera de su carpeta ({contexto})")
        # Los contextos de más del build también se leen de este servidor
        # (C-0550 del hub): `additional_contexts: {llaves: /root/.ssh}` le
        # daba al build lo que quisiera.
        extra = construir.get("additional_contexts") if isinstance(construir, dict) else None
        pares = extra.items() if isinstance(extra, dict) else \
            (str(x).partition("=")[::2] for x in extra) if isinstance(extra, list) else ()
        for clave, valor in pares:
            if _contexto_local(str(valor)) and not dentro(str(valor), carpeta):
                errores.append(f"{nombre}: su build lee «{clave}» de {valor}, fuera de la carpeta de la app")
        # Lo que root lee del servidor y le pasa al contenedor (C-0551 del
        # hub): `env_file: /root/…` le metía en su entorno un archivo de root.
        for clave in ("env_file", "label_file"):
            for ruta in _rutas(s.get(clave)):
                if not ruta or not dentro(ruta, carpeta):
                    errores.append(f"{nombre}: `{clave}` lee {ruta or '?'}, fuera de la carpeta de la app")
        if isinstance(construir, dict):
            if construir.get("ssh"):
                errores.append(f"{nombre}: `build.ssh` le pasa al build el acceso SSH del servidor (sus llaves); "
                               "una app no lo necesita")
            dockerfile = construir.get("dockerfile")
            if dockerfile:
                ruta = dockerfile if os.path.isabs(str(dockerfile)) else os.path.join(str(contexto or carpeta), str(dockerfile))
                if not dentro(ruta, carpeta):
                    errores.append(f"{nombre}: su Dockerfile ({dockerfile}) está fuera de la carpeta de la app")
        for v in s.get("volumes") or []:
            if not isinstance(v, dict):
                continue
            if v.get("type") == "bind":
                origen = str(v.get("source") or "")
                if "docker.sock" in origen:
                    errores.append(f"{nombre}: montar el socket de Docker es darle el servidor entero")
                elif not dentro(origen, carpeta):
                    errores.append(f"{nombre}: monta {origen}, fuera de la carpeta de la app")
        if nombre == servicio_publico:
            errores += _revisar_publico(nombre, s, n_publico)
            continue
        for p in s.get("ports") or []:
            if not isinstance(p, dict):
                errores.append(f"{nombre}: no se entiende el puerto {p}")
                continue
            host_ip = str(p.get("host_ip") or "")
            publicado = str(p.get("published") or "")
            if n_publico and publicado == str(n_publico):
                errores.append(f"{nombre}: publica el {n_publico}, que es la puerta de «{servicio_publico}» y de nadie más")
            elif host_ip not in LOOPBACK:
                errores.append(f"{nombre}: publica el puerto {publicado or p.get('target')} a todo internet; "
                               f"va como \"127.0.0.1:${{PUERTO}}:{p.get('target')}\" (Docker se salta el cortafuegos)")
            elif publicado != str(puerto):
                errores.append(f"{nombre}: publica el {publicado}, y el de esta app es el {puerto} "
                               "(\"127.0.0.1:${PUERTO}:…\")")
    for nombre, n in (config.get("networks") or {}).items():
        if isinstance(n, dict) and n.get("external") and (n.get("name") or nombre) != red:
            errores.append(f"red «{n.get('name') or nombre}»: es de fuera de la app")
    # Las puertas de atrás: montan algo del servidor sin pasar por los
    # `volumes` del servicio (lo vio el revisor de C-0517).
    # Un volumen `external` es uno que ya existe en el servidor: si no es de
    # ESTA app (compose los llama `estudio-<app>_<nombre>`), son los datos de
    # otra (C-0550 del hub).
    propios = f"estudio-{app}_" if app else None
    for nombre, v in (config.get("volumes") or {}).items():
        # Uno que no es `external` pero lleva `name:` también reutiliza el que
        # ya exista con ese nombre (C-0551 del hub). Sin `name`, compose le
        # pone `estudio-<app>_<nombre>`: suyo.
        if isinstance(v, dict) and (v.get("external") or v.get("name")):
            real = str(v.get("name") or nombre)
            if not propios or not real.startswith(propios):
                errores.append(f"volumen «{real}»: es de fuera de esta app (otra app o el servidor); "
                               "sus datos van en un volumen suyo o en ./datos")
        opciones = (v or {}).get("driver_opts") if isinstance(v, dict) else None
        if isinstance(opciones, dict) and opciones.get("device") and not dentro(str(opciones["device"]), carpeta):
            errores.append(f"volumen «{nombre}»: monta {opciones['device']}, fuera de la carpeta de la app")
    for clase in ("secrets", "configs"):
        for nombre, d in (config.get(clase) or {}).items():
            archivo = d.get("file") if isinstance(d, dict) else None
            if archivo and not dentro(str(archivo), carpeta):
                errores.append(f"{clase} «{nombre}»: lee {archivo}, fuera de la carpeta de la app")
    return errores


def limites(config: dict, app: str, memoria: str, cpus: str, red: str | None = None,
            publico: tuple[str, int] | None = None) -> dict:
    """Lo que se le suma al compose: memoria y CPU por servicio y, con `red`,
    el servicio `web` en la red del proxy con un nombre fijo. Al servicio
    público, sus límites duros (`LIMITES_PUBLICO`)."""
    servicios = {}
    for nombre in config.get("services") or {}:
        servicios[nombre] = {"mem_limit": memoria, "cpus": float(cpus), "restart": "unless-stopped"}
        if publico and nombre == publico[0]:
            servicios[nombre].update(json.loads(json.dumps(LIMITES_PUBLICO)))
    salida: dict = {"services": servicios}
    if red and "web" in servicios:
        servicios["web"]["networks"] = {"default": {}, red: {"aliases": [f"estudio-{app}"]}}
        salida["networks"] = {red: {"external": True, "name": red}}
    return salida


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--carpeta", required=True)
    ap.add_argument("--puerto", type=int, required=True)
    ap.add_argument("--app", required=True)
    ap.add_argument("--memoria", default="256m")
    ap.add_argument("--cpus", default="0.5")
    ap.add_argument("--red")
    ap.add_argument("--publicos", help="el archivo de la puerta pública que ella decidió, si lo hay")
    a = ap.parse_args(argv)
    publico = None
    if a.publicos:
        try:
            publico = leer_publicos(a.publicos)
        except ValueError as exc:
            print(f"✗ la puerta pública de esta app no es de fiar ({exc}): no se levanta. "
                  "Ciérrala y vuelve a abrirla con su sí.", file=sys.stderr)
            return 1
    try:
        config = json.load(sys.stdin)
    except (ValueError, OSError):
        print("✗ no se pudo leer el compose resuelto", file=sys.stderr)
        return 1
    errores = revisar(config, a.carpeta, a.puerto, a.red, publico, a.app)
    if errores:
        for e in errores:
            print(f"✗ {e}", file=sys.stderr)
        return 1
    json.dump(limites(config, a.app, a.memoria, a.cpus, a.red, publico), sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
