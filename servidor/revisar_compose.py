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
- una red de fuera que no sea la del proxy que se le configuró.

Sólo librería estándar: corre en el servidor, donde no se instala nada para esto.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

LOOPBACK = {"127.0.0.1", "::1"}


def dentro(ruta: str, carpeta: str) -> bool:
    try:
        r = os.path.realpath(ruta)
        c = os.path.realpath(carpeta)
    except (OSError, ValueError):
        return False
    return r == c or r.startswith(c.rstrip("/") + "/")


def revisar(config: dict, carpeta: str, puerto: int, red: str | None = None) -> list[str]:
    """Lo que está mal, una frase por cosa; vacío si se puede levantar."""
    errores: list[str] = []
    servicios = config.get("services")
    if not isinstance(servicios, dict) or not servicios:
        return ["el compose no tiene ningún servicio"]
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
        if s.get("volumes_from"):
            errores.append(f"{nombre}: `volumes_from` monta lo de otro contenedor del servidor")
        if s.get("sysctls"):
            errores.append(f"{nombre}: `sysctls` cambia el núcleo del servidor; una app no lo necesita")
        construir = s.get("build")
        contexto = construir.get("context") if isinstance(construir, dict) else construir
        if contexto and not dentro(str(contexto), carpeta):
            errores.append(f"{nombre}: construye desde fuera de su carpeta ({contexto})")
        for v in s.get("volumes") or []:
            if not isinstance(v, dict):
                continue
            if v.get("type") == "bind":
                origen = str(v.get("source") or "")
                if "docker.sock" in origen:
                    errores.append(f"{nombre}: montar el socket de Docker es darle el servidor entero")
                elif not dentro(origen, carpeta):
                    errores.append(f"{nombre}: monta {origen}, fuera de la carpeta de la app")
        for p in s.get("ports") or []:
            if not isinstance(p, dict):
                errores.append(f"{nombre}: no se entiende el puerto {p}")
                continue
            host_ip = str(p.get("host_ip") or "")
            publicado = str(p.get("published") or "")
            if host_ip not in LOOPBACK:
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
    for nombre, v in (config.get("volumes") or {}).items():
        opciones = (v or {}).get("driver_opts") if isinstance(v, dict) else None
        if isinstance(opciones, dict) and opciones.get("device") and not dentro(str(opciones["device"]), carpeta):
            errores.append(f"volumen «{nombre}»: monta {opciones['device']}, fuera de la carpeta de la app")
    for clase in ("secrets", "configs"):
        for nombre, d in (config.get(clase) or {}).items():
            archivo = d.get("file") if isinstance(d, dict) else None
            if archivo and not dentro(str(archivo), carpeta):
                errores.append(f"{clase} «{nombre}»: lee {archivo}, fuera de la carpeta de la app")
    return errores


def limites(config: dict, app: str, memoria: str, cpus: str, red: str | None = None) -> dict:
    """Lo que se le suma al compose: memoria y CPU por servicio y, con `red`,
    el servicio `web` en la red del proxy con un nombre fijo."""
    servicios = {}
    for nombre in config.get("services") or {}:
        servicios[nombre] = {"mem_limit": memoria, "cpus": float(cpus), "restart": "unless-stopped"}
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
    a = ap.parse_args(argv)
    try:
        config = json.load(sys.stdin)
    except (ValueError, OSError):
        print("✗ no se pudo leer el compose resuelto", file=sys.stderr)
        return 1
    errores = revisar(config, a.carpeta, a.puerto, a.red)
    if errores:
        for e in errores:
            print(f"✗ {e}", file=sys.stderr)
        return 1
    json.dump(limites(config, a.app, a.memoria, a.cpus, a.red), sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
