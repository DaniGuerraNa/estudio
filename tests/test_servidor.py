"""Publicar en su servidor (C-0517): las órdenes de `servidor/` y su envoltorio.

Dos partes:

1. Las órdenes del servidor, corridas aquí con `ESTUDIO_RAIZ` en una carpeta
   temporal y un `docker` falso que apunta lo que se le pide: revisar el
   compose, el .env sin leerlo, construir, preparar y quitar.
2. De punta a punta, por SSH de verdad contra `servidor_ssh_falso.py`
   (asyncssh): la llave, entrar, subir el kit, `git push` con su gancho, el
   .env escrito sin que el valor salga, `scp`, y quitar. Necesita un Python
   con asyncssh en `ESTUDIO_PY_SSH` (o en este); si no lo hay, se salta y lo dice.

🔴 Nada de esto toca el `~/.ssh` de quien lo corre: `ssh` lee su config del
directorio del usuario, no de `$HOME`, así que va envuelto con `-F` y su
propio known_hosts temporal.
"""
from __future__ import annotations

import contextlib
import http.server
import io
import json
import os
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import unittest.mock
from datetime import datetime, timedelta, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SERVIDOR = RAIZ / "servidor"
ENVOLTORIO = RAIZ / "herramientas" / "servidor.sh"
FALSO_SSH = Path(__file__).resolve().parent / "servidor_ssh_falso.py"
ESTUDIO = RAIZ / "herramientas" / "estudio.py"
sys.path.insert(0, str(SERVIDOR))
sys.path.insert(0, str(RAIZ / "herramientas"))
import revisar_compose  # noqa: E402
import servidores  # noqa: E402

DOCKER_FALSO = r'''#!/usr/bin/env python3
# Un docker que no hace nada: apunta lo que se le pide y da un compose resuelto.
import json, os, sys
args = sys.argv[1:]
with open(@LOG@, "a") as f:
    f.write(" ".join(args) + "\n")
if args[:1] == ["--version"]:
    print("Docker version 0-falso"); sys.exit(0)
mundo = os.path.join(os.path.dirname(@LOG@), "mundo.json")
if os.path.exists(mundo):
    m = json.load(open(mundo))
    if args[:2] == ["network", "inspect"] and args[-1] in m["redes"]:
        miembros = {n: {"Name": n} for n, c in m["contenedores"].items() if args[-1] in c["redes"]}
        print(json.dumps([{"Name": args[-1], "Containers": miembros}])); sys.exit(0)
    if args[:2] == ["network", "inspect"] and not args[-1].endswith("-constructor"):
        sys.exit(1)
    if args[:1] == ["inspect"]:
        c = m["contenedores"].get(args[-1])
        if c is None:
            sys.exit(1)
        etiquetas = {"com.docker.compose.project": c.get("proyecto", ""), "com.docker.compose.service": c.get("servicio", "")}
        print(json.dumps([{"Id": args[-1], "Name": "/" + args[-1], "State": {"Running": c["en_marcha"]},
                           "Path": c.get("programa", "caddy"),
                           "Config": {"Image": c.get("imagen", "caddy:2"), "Labels": etiquetas},
                           "Mounts": [{"Source": o} for o in c.get("montajes", [])],
                           "NetworkSettings": {"Networks": {r: {} for r in c["redes"]}}}]))
        sys.exit(0)
    if args[:1] == ["exec"] and "validate" in args:
        sys.exit(0 if m.get("valida", True) else 1)
    if args[:1] == ["exec"] and "reload" in args:
        sys.exit(0 if m.get("recarga", True) else 1)
if args[:1] == ["ps"] and "label=com.docker.compose.service=web" in args:
    print("abc123def456"); sys.exit(0)
if args[:1] == ["ps"]:
    falsos = os.path.join(os.path.dirname(@LOG@), "ps-falso")
    if os.path.exists(falsos):
        print(open(falsos).read().strip())
    sys.exit(0)
marca_red = os.path.join(os.path.dirname(@LOG@), "red-constructor")
if args[:2] == ["network", "create"]:
    open(marca_red, "w").close(); sys.exit(0)
if args[:2] == ["network", "inspect"] and args[-1].endswith("-constructor"):
    if not os.path.exists(marca_red):
        sys.exit(1)
    print(json.dumps([{"Name": args[-1], "Driver": "bridge", "Internal": False, "Containers": {}}])); sys.exit(0)
if args[:3] == ["image", "inspect", "--format"]:
    # Las de antes: la etiqueta de proyecto que diga imagenes-falsas.json.
    falsas = os.path.join(os.path.dirname(@LOG@), "imagenes-falsas.json")
    etiquetas = json.load(open(falsas)) if os.path.exists(falsas) else {}
    if args[-1] not in etiquetas:
        sys.exit(1)
    print(etiquetas[args[-1]]); sys.exit(0)
if args[:2] == ["buildx", "inspect"]:
    if os.environ.get("CONSTRUCTOR_FALSO") == "ninguno":
        sys.exit(1)
    print("Name: " + args[2] + "\nDriver: " + os.environ.get("CONSTRUCTOR_FALSO", "docker-container"))
    sys.exit(0)
if args[:1] == ["rm"]:
    falsos = os.path.join(os.path.dirname(@LOG@), "ps-falso")
    if os.path.exists(falsos):
        quedan = [l for l in open(falsos).read().split() if l not in args[1:]]
        open(falsos, "w").write("\n".join(quedan))
    sys.exit(0)
if args[:1] == ["compose"]:
    if "version" in args:
        print("v0-falso"); sys.exit(0)
    if "config" in args:
        f = args[args.index("-f") + 1]
        carpeta = os.path.dirname(f)
        propio = os.path.join(carpeta, "config-falsa.json")
        if os.path.exists(propio):
            print(open(propio).read()); sys.exit(0)
        print(json.dumps({"services": {"web": {
            "build": {"context": carpeta},
            "ports": [{"host_ip": "127.0.0.1", "target": 8000, "published": os.environ["PUERTO"]}],
            "volumes": [{"type": "bind", "source": os.path.join(carpeta, "datos"), "target": "/datos"}]}},
            "networks": {"default": {"name": args[args.index("-p") + 1] + "_default", "ipam": {}}}}))
        sys.exit(0)
    sys.exit(0)
sys.exit(0)
'''


def puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def correr(orden, entorno=None, entrada=None, cwd=None):
    return subprocess.run(orden, input=entrada, capture_output=True, text=True, timeout=120,
                          env={**os.environ, **(entorno or {})}, cwd=cwd)


class AppContestando:
    """Algo que contesta en el puerto de la app: la sonda de construir."""

    def __init__(self, puerto: int):
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", puerto), http.server.SimpleHTTPRequestHandler)
        self.srv.RequestHandlerClass.log_message = lambda *a: None
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def parar(self):
        self.srv.shutdown()
        self.srv.server_close()


class ConRaiz(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="estudio-servidor-"))
        self.raiz = self.tmp / "srv"
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.log = self.tmp / "docker.log"
        docker = self.bin / "docker"
        docker.write_text(DOCKER_FALSO.replace("@LOG@", repr(str(self.log))))
        docker.chmod(0o755)
        self.entorno = {"ESTUDIO_RAIZ": str(self.raiz), "PATH": f"{self.bin}:{os.environ['PATH']}", "ESTUDIO_ESPERA": "3"}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def orden(self, script, *args, entrada=None):
        return correr(["bash", str(SERVIDOR / script), *args], self.entorno, entrada)

    def preparada(self, app="demo"):
        r = self.orden("preparar-app.sh", app)
        self.assertEqual(r.returncode, 0, r.stderr)
        return self.raiz / app

    def docker(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []


class TestRevisarCompose(unittest.TestCase):
    CARPETA = "/srv/estudio/demo"

    def config(self, **web):
        base = {"build": {"context": f"{self.CARPETA}/app"},
                "ports": [{"host_ip": "127.0.0.1", "target": 8000, "published": "8100"}]}
        base.update(web)
        return {"services": {"web": base, "base": {"image": "postgres:16", "volumes": [
            {"type": "volume", "source": "datos", "target": "/var/lib/postgresql/data"}]}}}

    def errores(self, config, red=None):
        return revisar_compose.revisar(config, self.CARPETA, 8100, red)

    def test_un_compose_normal_pasa_y_cada_servicio_lleva_su_limite(self):
        self.assertEqual(self.errores(self.config()), [])
        lim = revisar_compose.limites(self.config(), "demo", "256m", "0.5")
        self.assertEqual(lim["services"]["web"]["mem_limit"], "256m")
        self.assertEqual(lim["services"]["base"]["cpus"], 0.5)

    def test_lo_que_da_el_servidor_entero_no_pasa(self):
        casos = {
            "privileged": {"privileged": True},
            "cap_add": {"cap_add": ["SYS_ADMIN"]},
            "devices": {"devices": ["/dev/sda:/dev/sda"]},
            "network_mode": {"network_mode": "host"},
            "pid": {"pid": "host"},
            "security_opt": {"security_opt": ["seccomp:unconfined"]},
            "docker.sock": {"volumes": [{"type": "bind", "source": "/var/run/docker.sock", "target": "/var/run/docker.sock"}]},
            "fuera": {"volumes": [{"type": "bind", "source": "/etc", "target": "/x"}]},
            "trampa": {"volumes": [{"type": "bind", "source": f"{self.CARPETA}/../otra", "target": "/x"}]},
            "construir fuera": {"build": {"context": "/root"}},
        }
        for nombre, web in casos.items():
            with self.subTest(nombre):
                self.assertTrue(self.errores(self.config(**web)), nombre)

    def test_tampoco_por_las_puertas_de_atras_de_compose(self):
        """Lo que monta algo del servidor sin pasar por `volumes` del servicio."""
        dentro = f"{self.CARPETA}/app/datos"
        casos = {
            "volumen que es un bind": {"volumes": {"datos": {"driver_opts": {"type": "none", "o": "bind", "device": "/etc"}}}},
            "secreto de fuera": {"secrets": {"s": {"file": "/root/.ssh/id_ed25519"}}},
            "config de fuera": {"configs": {"c": {"file": "/etc/shadow"}}},
        }
        for nombre, arriba in casos.items():
            with self.subTest(nombre):
                self.assertTrue(self.errores({**self.config(), **arriba}), nombre)
        for nombre, web in {"volumes_from": {"volumes_from": ["otro-contenedor"]},
                            "sysctls": {"sysctls": {"net.ipv4.ip_forward": "1"}}}.items():
            with self.subTest(nombre):
                self.assertTrue(self.errores(self.config(**web)), nombre)
        # Lo suyo sí pasa: un secreto y un volumen dentro de su carpeta.
        # (El secreto, aparte: dentro de un volumen de escritura no pasaría, C-0553.)
        propio = {**self.config(), "secrets": {"s": {"file": f"{self.CARPETA}/app/secretos/clave"}},
                  "volumes": {"datos": {"driver_opts": {"type": "none", "o": "bind", "device": dentro}}}}
        self.assertEqual(self.errores(propio), [])

    def test_un_puerto_abierto_a_internet_no_pasa_porque_docker_se_salta_ufw(self):
        abierto = self.config(ports=[{"host_ip": "", "target": 8000, "published": "8100"}])
        self.assertIn("internet", self.errores(abierto)[0])
        otro = self.config(ports=[{"host_ip": "127.0.0.1", "target": 8000, "published": "80"}])
        self.assertIn("8100", self.errores(otro)[0])

    def test_una_red_de_fuera_solo_si_es_la_del_proxy(self):
        c = self.config()
        c["networks"] = {"web": {"external": True, "name": "web"}}
        self.assertTrue(self.errores(c))
        self.assertEqual(self.errores(c, red="web"), [])
        # A la red del proxy la conecta construir.sh, con su alias (sexta revisión).
        lim = revisar_compose.limites(c, "demo", "256m", "0.5", red="web")
        self.assertNotIn("networks", lim["services"]["web"])



class TestComposeQueSeLlevaLoDeOtro(unittest.TestCase):
    """C-0550 del hub: dos puertas que `revisar` no miraba. Un volumen
    `external` monta los datos de OTRA app (o de lo que sea del servidor), y
    `build.additional_contexts` le da al build una carpeta de fuera."""

    CARPETA = "/srv/estudio/demo/app"

    def config(self, volumenes=None, **build):
        web = {"build": {"context": self.CARPETA, **build},
               "ports": [{"host_ip": "127.0.0.1", "target": 8000, "published": "8100"}],
               "volumes": [{"type": "volume", "source": "datos", "target": "/datos"}]}
        return {"services": {"web": web}, "volumes": volumenes or {"datos": {"name": "estudio-demo_datos"}}}

    def errores(self, config):
        return revisar_compose.revisar(config, self.CARPETA, 8100, app="demo")

    def test_un_volumen_external_de_otra_app_o_del_servidor_no_pasa(self):
        for nombre in ("estudio-otra_pgdata", "estudio-demo-vieja_datos", "pgdata", "estudio-demo"):
            with self.subTest(nombre):
                malo = self.config({"datos": {"external": True, "name": nombre}})
                self.assertTrue(any(nombre in e for e in self.errores(malo)), self.errores(malo))
        # Sin `name`, el nombre es la clave, tal cual: tampoco.
        self.assertTrue(self.errores(self.config({"pgdata": {"external": True}})))
        # Sin saber de qué app es, ninguno: falla cerrado.
        suyo = self.config({"datos": {"external": True, "name": "estudio-demo_datos"}})
        self.assertTrue(revisar_compose.revisar(suyo, self.CARPETA, 8100))

    def test_un_volumen_external_suyo_y_los_normales_pasan(self):
        self.assertEqual(self.errores(self.config()), [])
        self.assertEqual(self.errores(self.config({"datos": {"external": True, "name": "estudio-demo_datos"}})), [])

    def test_un_contexto_de_build_de_fuera_no_pasa(self):
        for nombre, contextos in {"una carpeta del servidor": {"llaves": "/root/.ssh"},
                                  "su carpeta de arriba": {"repo": "/srv/estudio/demo"},
                                  "con ../": {"x": f"{self.CARPETA}/../../otra/app"}}.items():
            with self.subTest(nombre):
                self.assertTrue(self.errores(self.config(additional_contexts=contextos)), nombre)
        # Desde la tercera revisión, `build` va por lista de admitidos y
        # `additional_contexts` no está: tampoco los de dentro.
        dentro = {"assets": f"{self.CARPETA}/assets", "base": "docker-image://python:3.12-slim"}
        self.assertTrue(self.errores(self.config(additional_contexts=dentro)))



class TestComposeQueLeeLoDeFuera(unittest.TestCase):
    """C-0551 del hub: lo que el compose lee del servidor por otras puertas."""

    CARPETA = "/srv/estudio/demo/app"

    def config(self, web=None, volumenes=None, **build):
        servicio = {"build": {"context": self.CARPETA, **build},
                    "ports": [{"host_ip": "127.0.0.1", "target": 8000, "published": "8100"}]}
        servicio.update(web or {})
        c = {"services": {"web": servicio}}
        if volumenes:
            c["volumes"] = volumenes
        return c

    def errores(self, config):
        return revisar_compose.revisar(config, self.CARPETA, 8100, app="demo")

    def test_un_volumen_con_el_nombre_de_otra_app_no_pasa_aunque_no_sea_external(self):
        for nombre in ("estudio-otra_pgdata", "pgdata", "estudio-demo"):
            with self.subTest(nombre):
                self.assertTrue(self.errores(self.config(volumenes={"datos": {"name": nombre}})), nombre)
        self.assertEqual(self.errores(self.config(volumenes={"datos": {"name": "estudio-demo_datos"}})), [])
        self.assertEqual(self.errores(self.config(volumenes={"datos": {}})), [])

    def test_un_env_file_de_fuera_no_pasa_en_ninguna_de_sus_formas(self):
        for nombre, env in {"corta": ["/root/.secretos.env"],
                            "larga": [{"path": "/etc/default/algo", "required": False}],
                            "su carpeta de arriba": [f"{self.CARPETA}/../limites"],
                            "texto suelto": "/root/x.env"}.items():
            with self.subTest(nombre):
                self.assertTrue(self.errores(self.config({"env_file": env})), nombre)
        suyo = [f"{self.CARPETA}/.env", {"path": f"{self.CARPETA}/otra.env", "required": False}]
        self.assertEqual(self.errores(self.config({"env_file": suyo})), [])

    def test_build_ssh_un_dockerfile_y_un_label_file_de_fuera_no_pasan(self):
        casos = {"ssh por omisión": {"build": {"context": self.CARPETA, "ssh": ["default"]}},
                 "ssh con llave": {"build": {"context": self.CARPETA, "ssh": {"default": "/root/.ssh/id_ed25519"}}},
                 "dockerfile de fuera": {"build": {"context": self.CARPETA, "dockerfile": "/root/Dockerfile"}},
                 "label_file de fuera": {"label_file": ["/etc/shadow"]}}
        for nombre, web in casos.items():
            with self.subTest(nombre):
                self.assertTrue(self.errores(self.config(web)), nombre)
        bien = {"build": {"context": self.CARPETA, "dockerfile": "Dockerfile.prod"},
                "label_file": [f"{self.CARPETA}/etiquetas"]}
        self.assertEqual(self.errores(self.config(bien)), [])
        self.assertEqual(self.errores(self.config({"build": {"context": self.CARPETA,
                                                             "dockerfile": f"{self.CARPETA}/docker/Dockerfile"}})), [])

    def test_las_claves_que_dan_el_servidor_no_pasan_en_ningun_servicio(self):
        """Lo que el revisor de la 0.19 vio, y lo que se encontró al mirar la
        salida de `docker compose config` de la 5.0 (todas estas llegan)."""
        c = self.CARPETA
        casos = {
            "use_api_socket": {"use_api_socket": True},
            "provider": {"provider": {"type": "algo", "options": {"a": "b"}}},
            "build.network host": {"build": {"context": c, "network": "host"}},
            "build.network de otro": {"build": {"context": c, "network": "estudio-otra_default"}},
            "build.privileged": {"build": {"context": c, "privileged": True}},
            "build.entitlements": {"build": {"context": c, "entitlements": ["network.host"]}},
            "device_cgroup_rules": {"device_cgroup_rules": ["c 1:3 mr"]},
            "cgroup_parent": {"cgroup_parent": "/sistema"},
            "runtime": {"runtime": "runc"},
            "gpus": {"gpus": "all"},
            "deploy devices": {"deploy": {"resources": {"reservations": {"devices": [{"capabilities": ["gpu"]}]}}}},
            "oom_kill_disable": {"oom_kill_disable": True},
            "oom_score_adj negativo": {"oom_score_adj": -500},
            "post_start privileged": {"post_start": [{"command": ["id"], "privileged": True}]},
            "pre_stop privileged": {"pre_stop": [{"command": ["id"], "privileged": True}]},
        }
        for nombre, web in casos.items():
            with self.subTest(nombre):
                self.assertTrue(self.errores(self.config(web)), nombre)
        self.assertTrue(self.errores({**self.config(), "include": ["/root/otro.yaml"]}))
        bien = {"build": {"context": c}, "oom_score_adj": 100, "post_start": [{"command": ["true"]}]}
        self.assertEqual(self.errores(self.config(bien)), [])
        # `build.network` ya no está en la lista de admitidos (tercera revisión): ni `none`.
        self.assertTrue(self.errores(self.config({"build": {"context": c, "network": "none"}})))


class TestMontajesQueSeCambianPorUnEnlace(unittest.TestCase):
    """C-0553 del hub: Docker resuelve los enlaces al montar, no al revisar.
    Un contenedor que escribe en una carpeta que contiene el origen de otro
    montaje puede cambiar ese origen por un enlace entre la revisión y el
    `up`; y un origen que ya es (o pasa por) un enlace no se monta."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="estudio-enlaces-"))
        self.app = self.tmp / "app"
        (self.app / "datos").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def bind(self, origen, destino, ro=False):
        v = {"type": "bind", "source": str(origen), "target": destino}
        if ro:
            v["read_only"] = True
        return v

    def errores(self, servicios):
        return revisar_compose.revisar({"services": servicios}, str(self.app), 8100, app="demo")

    def test_nadie_escribe_en_una_carpeta_que_contiene_el_origen_de_otro_montaje(self):
        servicios = {"web": {"image": "x:1", "volumes": [self.bind(self.app, "/srv")]},
                     "base": {"image": "y:1", "volumes": [self.bind(self.app / "datos", "/datos")]}}
        self.assertTrue(any("/srv" in e or "contiene" in e for e in self.errores(servicios)), self.errores(servicios))
        # También dentro del mismo servicio, y con una carpeta de en medio.
        (self.app / "todo" / "datos").mkdir(parents=True)
        mismo = {"web": {"image": "x:1", "volumes": [self.bind(self.app / "todo", "/t"),
                                                     self.bind(self.app / "todo" / "datos", "/d", ro=True)]}}
        self.assertTrue(self.errores(mismo))
        # De sólo lectura no puede cambiar nada: pasa.
        servicios["web"]["volumes"] = [self.bind(self.tmp / "app" / "todo", "/srv", ro=True)]
        self.assertEqual(self.errores(servicios), [])

    def test_la_carpeta_entera_de_la_app_no_se_monta_para_escribir(self):
        self.assertTrue(self.errores({"web": {"image": "x:1", "volumes": [self.bind(self.app, "/srv")]}}))
        # La entera, ni de sólo lectura: contiene certs/, que sólo monta el público.
        self.assertTrue(self.errores({"web": {"image": "x:1", "volumes": [self.bind(self.app, "/srv", ro=True)]}}))
        self.assertEqual(self.errores({"web": {"image": "x:1", "volumes": [self.bind(self.app / "datos", "/d")]}}), [])

    def test_un_origen_que_es_o_pasa_por_un_enlace_no_se_monta(self):
        (self.app / "de-verdad").mkdir()
        (self.app / "atajo").symlink_to(self.app / "de-verdad")      # se queda dentro, y aun así no
        (self.app / "datos" / "base").symlink_to(self.app / "de-verdad")
        for origen in (self.app / "atajo", self.app / "atajo" / "sub", self.app / "datos" / "base"):
            with self.subTest(str(origen)):
                e = self.errores({"web": {"image": "x:1", "volumes": [self.bind(origen, "/d", ro=True)]}})
                self.assertTrue(any("enlace" in x for x in e), e)
        # Uno que aún no existe (Docker lo crea) no es un enlace.
        self.assertEqual(self.errores({"web": {"image": "x:1", "volumes": [self.bind(self.app / "nueva", "/n")]}}), [])


class TestSegundaRevision(unittest.TestCase):
    """Lo que reprodujo con Docker de verdad la segunda revisión de la 0.19."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="estudio-revision2-"))
        self.app = self.tmp / "app"
        (self.app / "datos").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def errores(self, servicios, arriba=None, publico=None, red=None):
        return revisar_compose.revisar({"services": servicios, **(arriba or {})}, str(self.app), 8100, red,
                                       publico, app="demo")

    def web(self, **cambios):
        w = {"image": "x:1", "ports": [{"host_ip": "127.0.0.1", "target": 8000, "published": "8100"}]}
        w.update(cambios)
        if "build" in w:
            w.pop("image")   # con build, su imagen la nombra el servidor (quinta revisión)
        return w

    def bind(self, origen, ro=False, destino="/d"):
        v = {"type": "bind", "source": str(origen), "target": destino}
        if ro:
            v["read_only"] = True
        return v

    def test_una_ruta_con_dolar_no_pasa_en_ningun_sitio(self):
        """`config` deja `$$` y `up -f -` vuelve a interpolar: se revisaba
        una ruta y se montaba otra."""
        a, x = self.app, str(self.app / "datos$${X}")
        servicios = {
            "bind": {"volumes": [self.bind(x, ro=True)]},
            "contexto": {"build": {"context": x}},
            "dockerfile": {"build": {"context": str(a), "dockerfile": "Dockerfile$${X}"}},
            "contextos extra": {"build": {"context": str(a), "additional_contexts": {"y": x}}},
            "env_file": {"env_file": [{"path": x, "required": False}]},
            "label_file": {"label_file": [x]},
        }
        for nombre, cambios in servicios.items():
            with self.subTest(nombre):
                self.assertTrue(any("$" in e for e in self.errores({"web": self.web(**cambios)})), nombre)
        for nombre, arriba in {"secrets": {"secrets": {"s": {"file": x}}}, "configs": {"configs": {"c": {"file": x}}},
                               "driver_opts": {"volumes": {"v": {"driver_opts": {"type": "none", "o": "bind", "device": x}}}}}.items():
            with self.subTest(nombre):
                self.assertTrue(any("$" in e for e in self.errores({"web": self.web()}, arriba)), nombre)

    def test_nada_de_escritura_es_igual_ni_contiene_un_origen_que_docker_resuelve(self):
        a = self.app
        (a / "src").mkdir()
        (a / "conf").mkdir()
        rw = lambda p: {"volumes": [self.bind(p)]}  # noqa: E731
        casos = {
            "el mismo bind en otro servicio": ({"web": self.web(**rw(a / "datos")),
                                                "otro": {"image": "y:1", "volumes": [self.bind(a / "datos", ro=True)]}}, {}),
            "contiene un build.context": ({"web": self.web(**rw(a / "src")),
                                           "b": {"build": {"context": str(a / "src" / "b")}}}, {}),
            "es un build.context": ({"web": self.web(**rw(a / "src"), build={"context": str(a / "src")})}, {}),
            "contiene un dockerfile": ({"web": self.web(**rw(a / "src"),
                                                        build={"context": str(a), "dockerfile": "src/Dockerfile"})}, {}),
            "contiene un contexto extra": ({"web": self.web(**rw(a / "src"),
                                                            build={"context": str(a), "additional_contexts": {"z": str(a / "src" / "z")}})}, {}),
            "contiene un secreto": ({"web": self.web(**rw(a / "conf"))}, {"secrets": {"s": {"file": str(a / "conf" / "s")}}}),
            "contiene un config": ({"web": self.web(**rw(a / "conf"))}, {"configs": {"c": {"file": str(a / "conf" / "c")}}}),
            "contiene un device": ({"web": self.web(**rw(a / "conf"))},
                                   {"volumes": {"v": {"driver_opts": {"type": "none", "o": "bind", "device": str(a / "conf" / "v")}}}}),
            "un volumen con device en escritura y el mismo bind": (
                {"web": self.web(volumes=[{"type": "volume", "source": "v", "target": "/v"}]),
                 "otro": {"image": "y:1", "volumes": [self.bind(a / "datos", ro=True)]}},
                {"volumes": {"v": {"driver_opts": {"type": "none", "o": "bind", "device": str(a / "datos")}}}}),
        }
        for nombre, (servicios, arriba) in casos.items():
            with self.subTest(nombre):
                self.assertTrue(self.errores(servicios, arriba), nombre)
        # Lo de siempre sigue pasando: construir desde app/ y escribir en ./datos.
        (a / ".dockerignore").write_text(".env\ndatos\n")
        self.assertEqual(self.errores({"web": self.web(build={"context": str(a)}, **rw(a / "datos"))}), [])

    def test_un_origen_cualquiera_que_pasa_por_un_enlace_no_pasa(self):
        a = self.app
        (a / "de-verdad").mkdir()
        (a / "atajo").symlink_to(a / "de-verdad")
        e = lambda servicios, arriba=None: self.errores(servicios, arriba)  # noqa: E731
        self.assertTrue(e({"web": self.web(build={"context": str(a / "atajo")})}))
        self.assertTrue(e({"web": self.web()}, {"secrets": {"s": {"file": str(a / "atajo" / "s")}}}))
        self.assertTrue(e({"web": self.web()}, {"volumes": {"v": {"driver_opts": {"type": "none", "o": "bind",
                                                                                  "device": str(a / "atajo")}}}}))

    def test_los_volumenes_con_nombre_solo_de_la_forma_admitida(self):
        a = self.app
        bien = [{}, {"driver": "local"}, {"driver_opts": {"type": "none", "o": "bind", "device": str(a / "datos")}},
                {"name": "estudio-demo_v", "driver": "local"}]
        for v in bien:
            with self.subTest(v):
                self.assertEqual(self.errores({"web": self.web()}, {"volumes": {"v": v}}), [])
        mal = [{"driver": "rclone"}, {"driver": "local", "driver_opts": {"type": "nfs", "o": "addr=10.0.0.1", "device": ":/x"}},
               {"driver_opts": {"type": "none", "o": "bind,uid=0", "device": str(a / "datos")}},
               {"driver_opts": {"type": "none", "o": "bind", "device": str(a / "datos"), "otra": "x"}},
               {"driver_opts": {"type": "tmpfs", "device": "tmpfs"}},
               {"driver_opts": {"type": "none", "o": "bind"}}]
        for v in mal:
            with self.subTest(v):
                self.assertTrue(self.errores({"web": self.web()}, {"volumes": {"v": v}}), v)
        self.assertTrue(self.errores({"web": self.web()}, {"models": {"m": {"model": "ai/x"}}}))

    def test_nadie_escribe_en_sus_certificados(self):
        a = self.app
        (a / "certs").mkdir()
        for origen in (a / "certs", a / "certs" / "sub"):
            with self.subTest(str(origen)):
                self.assertTrue(self.errores({"web": self.web(volumes=[self.bind(origen)])}))
        # De sólo lectura, sólo el público (tercera revisión).
        self.assertTrue(self.errores({"web": self.web(volumes=[self.bind(a / "certs", ro=True)])}))
        t = telemetria(str(a), 4443)
        self.assertEqual(self.errores({"telemetria": t, "web": self.web()}, publico=("telemetria", 4443)), [])

    def test_el_publico_no_se_llama_web_ni_entra_en_la_red_del_proxy(self):
        t = telemetria(str(self.app), 4443)
        self.assertTrue(any("web" in e for e in self.errores({"web": t}, publico=("web", 4443))))
        lim = revisar_compose.limites({"services": {"web": t}}, "demo", "256m", "0.5", "proxy", ("web", 4443))
        self.assertNotIn("networks", lim["services"]["web"])
        with self.assertRaises(ValueError):
            import estudio
            estudio.validar_puerta("web", 4443)

    def test_el_publico_va_con_uid_y_gid_y_ninguno_es_cero(self):
        for cambios in ({"user": "1000"}, {"user": "1000:0"}, {"group_add": ["00"]}, {"group_add": [0]},
                        {"group_add": ["staff"]}, {"group_add": ["root"]}, {"user": "1000:01x"}):
            with self.subTest(cambios):
                t = telemetria(str(self.app), 4443, **cambios)
                self.assertTrue(self.errores({"telemetria": t, "web": self.web()}, publico=("telemetria", 4443)))
        t = telemetria(str(self.app), 4443, user="1000:1000", group_add=["1001", 1002])
        self.assertEqual(self.errores({"telemetria": t, "web": self.web()}, publico=("telemetria", 4443)), [])



class TestTerceraRevision(unittest.TestCase):
    """Listas de ADMITIDOS donde la segunda revisión aún prohibía caso a caso."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="estudio-revision3-"))
        self.app = self.tmp / "app"
        (self.app / "certs").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def web(self, **cambios):
        w = {"image": "x:1", "ports": [{"host_ip": "127.0.0.1", "target": 8000, "published": "8100"}],
             "networks": {"default": None}}
        w.update(cambios)
        if "build" in w:
            w.pop("image")   # con build, su imagen la nombra el servidor (quinta revisión)
        return w

    def errores(self, servicios, redes=None, red=None, publico=None):
        c = {"services": servicios, "networks": redes if redes is not None else
             {"default": {"name": "estudio-demo_default", "ipam": {}}}}
        return revisar_compose.revisar(c, str(self.app), 8100, red, publico, app="demo")

    def test_las_redes_solo_la_suya_y_la_del_proxy_tal_cual(self):
        self.assertEqual(self.errores({"web": self.web()}), [])
        proxy = {"default": {"name": "estudio-demo_default", "ipam": {}}, "web": {"external": True, "name": "web"}}
        self.assertEqual(self.errores({"web": self.web()}, proxy, red="web"), [])
        # Ni web entra en la del proxy desde el compose: la conecta el servidor (sexta revisión).
        self.assertTrue(self.errores({"web": self.web(networks={"default": None, "web": None})}, proxy, red="web"))
        malas = {
            "otro nombre para la suya": {"default": {"name": "estudio-otra_default", "ipam": {}}},
            "con driver": {"default": {"name": "estudio-demo_default", "driver": "macvlan", "ipam": {}}},
            "con driver_opts": {"default": {"name": "estudio-demo_default", "driver_opts": {"parent": "eth0"}, "ipam": {}}},
            "con ipam": {"default": {"name": "estudio-demo_default", "ipam": {"config": [{"subnet": "172.17.0.0/16"}]}}},
            "attachable": {"default": {"name": "estudio-demo_default", "ipam": {}, "attachable": True}},
            "una red más": {"default": {"name": "estudio-demo_default", "ipam": {}}, "interna": {"name": "estudio-demo_interna", "ipam": {}}},
            "la del proxy sin proxy": proxy,
            "otra de fuera": {"default": {"name": "estudio-demo_default", "ipam": {}}, "x": {"external": True, "name": "estudio-otra_default"}},
        }
        for nombre, redes in malas.items():
            with self.subTest(nombre):
                self.assertTrue(self.errores({"web": self.web()}, redes), nombre)
        for nombre, en_servicio in {"una ip": {"default": {"ipv4_address": "172.18.0.9"}},
                                     "alias": {"default": {"aliases": ["estudio-otra"]}},
                                     "una que no está": {"otra": None}}.items():
            with self.subTest(nombre):
                self.assertTrue(self.errores({"web": self.web(networks=en_servicio)}), nombre)

    def test_el_publico_solo_en_su_red(self):
        t = telemetria(str(self.app), 4443, networks={"default": None})
        proxy = {"default": {"name": "estudio-demo_default", "ipam": {}}, "web": {"external": True, "name": "web"}}
        self.assertEqual(self.errores({"web": self.web(), "telemetria": t}, publico=("telemetria", 4443)), [])
        t["networks"] = {"default": None, "web": None}
        self.assertTrue(self.errores({"web": self.web(), "telemetria": t}, proxy, red="web", publico=("telemetria", 4443)))

    def test_build_solo_con_sus_claves_y_sin_cache_local(self):
        a = str(self.app)
        bien = {"context": a, "dockerfile": "Dockerfile", "dockerfile_inline": None, "args": {"A": "1"}, "target": "prod",
                "labels": {"x": "y"}, "cache_from": ["type=registry,ref=ghcr.io/ella/app:cache"],
                "cache_to": ["type=inline"], "platforms": ["linux/amd64"], "pull": True, "no_cache": False}
        bien = {k: v for k, v in bien.items() if v is not None}
        self.assertEqual(self.errores({"web": self.web(build=bien)}), [])
        for nombre, cambios in {"secrets": {"secrets": ["s"]}, "extra_hosts": {"extra_hosts": ["x:1.2.3.4"]},
                                "shm_size": {"shm_size": "2g"}, "isolation": {"isolation": "hyperv"},
                                "ulimits": {"ulimits": {"nofile": 1}}, "additional_contexts": {"additional_contexts": {"x": a}},
                                "cache_from local": {"cache_from": ["type=local,src=/root"]},
                                "cache_to local": {"cache_to": ["type=local,dest=/srv/estudio/otra"]},
                                "cache_from con src": {"cache_from": ["src=/root/cache"]},
                                "cache_to con dest": {"cache_to": ["dest=/tmp/x"]}}.items():
            with self.subTest(nombre):
                self.assertTrue(self.errores({"web": self.web(build={"context": a, **cambios})}), nombre)

    def test_solo_el_publico_monta_sus_certificados(self):
        for origen in (self.app / "certs", self.app):
            with self.subTest(str(origen)):
                ro = {"type": "bind", "source": str(origen), "target": "/c", "read_only": True}
                self.assertTrue(self.errores({"web": self.web(volumes=[ro])}))
        t = telemetria(str(self.app), 4443, networks={"default": None})
        self.assertEqual(self.errores({"web": self.web(), "telemetria": t}, publico=("telemetria", 4443)), [])


class TestElComposeOriginal(unittest.TestCase):
    """`include`, `extends`, `env_file` y `label_file`, sólo donde compose
    las entiende: un `environment` o unas `labels` que se llamen así no."""

    def revisar(self, texto: str) -> list[str]:
        with tempfile.TemporaryDirectory() as t:
            ruta = Path(t) / "compose.yaml"
            ruta.write_text(texto)
            return revisar_compose.revisar_original(str(ruta))

    def test_un_environment_o_unas_labels_con_esos_nombres_pasan(self):
        texto = ("services:\n  web:\n    image: x:1\n    env_file: .env\n"
                 "    environment:\n      include: a\n      extends: b\n      env_file: /etc/hostname\n      label_file: c\n"
                 "    labels:\n      extends: d\n      env_file: e\n"
                 "x-notas:\n  include: nada\n")
        self.assertEqual(self.revisar(texto), [])

    def test_donde_compose_las_entiende_no_pasan(self):
        for texto in ("include: [otro.yaml]\nservices: {web: {image: x:1}}\n",
                      "include:\n  - path: otro.yaml\n    env_file: /etc/hostname\nservices: {web: {image: x:1}}\n",
                      "services:\n  web: {image: x:1, extends: {file: o.yaml, service: b}}\n",
                      "services:\n  web: {image: x:1, label_file: etiquetas}\n",
                      "services:\n  web: {image: x:1, env_file: /etc/hostname}\n",
                      "x-m: &m {env_file: /etc/hostname}\nservices:\n  web:\n    image: x:1\n    <<: *m\n"):
            with self.subTest(texto):
                self.assertTrue(self.revisar(texto))


class TestCuartaRevision(ConRaiz):
    """Cuarta revisión de la 0.19: nada vivo de antes entre revisar y
    levantar, nada de la app que root ejecute, y yaml sin etiquetas."""

    def lista(self, app="demo"):
        d = self.preparada(app)
        (d / "app" / "compose.yaml").write_text("services: {web: {build: .}}\n")
        return d

    def test_construye_para_y_quita_lo_de_antes_vuelve_a_revisar_y_levanta_sin_construir(self):
        d = self.lista()
        (self.tmp / "ps-falso").write_text("aaa111\nbbb222\n")
        AppC = AppContestando(int((d / "puerto").read_text()))
        try:
            r = self.orden("construir.sh", "demo")
        finally:
            AppC.parar()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        log = [l for l in self.log.read_text().splitlines() if l]
        def donde(cond):
            return [i for i, l in enumerate(log) if cond(l)]
        configs = donde(lambda l: l.startswith("compose") and " config " in f" {l} ")
        build = donde(lambda l: l.startswith("compose") and " build" in f" {l}")
        ps = donde(lambda l: l.startswith("ps") and "label=com.docker.compose.project=estudio-demo" in l)
        stop = donde(lambda l: l.split()[:1] == ["stop"])
        rm = donde(lambda l: l.split()[:1] == ["rm"])
        up = donde(lambda l: l.startswith("compose") and " up " in f" {l} ")
        self.assertEqual(len(configs), 2, log)
        self.assertEqual(len(up), 1, log)
        self.assertTrue(configs[0] < build[0] < ps[0] < stop[0] < rm[-1] < configs[1] < up[0], log)
        self.assertEqual([log[i].split()[-1] for i in stop], ["aaa111", "bbb222"])
        self.assertEqual([log[i].split()[-1] for i in rm], ["aaa111", "bbb222"])
        self.assertIn("--no-build", log[up[0]])
        self.assertNotIn("--build ", log[up[0]] + " ")
        self.assertFalse([l for l in log if " down" in f" {l}" or "-v" in l.split()])

    def test_limites_se_lee_y_nunca_se_ejecuta(self):
        d = self.lista()
        marca = self.tmp / "ejecutado"
        for texto in (f"MEMORIA=256m\ntouch {marca}\n", f"MEMORIA=$(touch {marca})\nCPUS=0.5\n",
                      f"MEMORIA=256m; touch {marca}\nCPUS=0.5\n"):
            with self.subTest(texto):
                (d / "limites").write_text(texto)
                r = self.orden("construir.sh", "demo")
                self.assertFalse(marca.exists())
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("limites", r.stderr)
        (d / "limites").write_text("MEMORIA=512m\nCPUS=1.5\n")
        self.orden("construir.sh", "demo")
        self.assertIn('"mem_limit": "512m"', (d / "limites.json").read_text())

    def test_un_env_con_variables_de_compose_no_se_levanta_ni_se_escribe(self):
        d = self.lista()
        (d / "app" / ".env").write_text("X=1\nCOMPOSE_PROFILES=p\n")
        r = self.orden("construir.sh", "demo")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("COMPOSE_PROFILES", r.stderr)
        self.assertNotIn("compose", self.log.read_text() if self.log.exists() else "")
        r = self.orden("env.sh", "demo", "generar", "COMPOSE_FILE")
        self.assertNotEqual(r.returncode, 0)

    def test_compose_y_env_son_origenes_y_nadie_los_escribe(self):
        with tempfile.TemporaryDirectory() as t:
            a = os.path.join(t, "app")
            os.makedirs(os.path.join(a, "conf"))
            compose = os.path.join(a, "conf", "compose.yaml")
            leidos = (compose, os.path.join(a, ".env"))
            def config(origen, ro):
                return {"services": {"web": {"image": "x:1", "ports": [{"host_ip": "127.0.0.1", "target": 8000, "published": "8100"}],
                                             "volumes": [{"type": "bind", "source": origen, "target": "/x", "read_only": ro}]}}}
            for origen in (compose, os.path.join(a, "conf"), os.path.join(a, ".env")):
                with self.subTest(origen):
                    self.assertTrue(revisar_compose.revisar(config(origen, False), a, 8100, leidos=leidos))
                    self.assertEqual(revisar_compose.revisar(config(origen, True), a, 8100, leidos=leidos), [])

    def test_un_volumen_que_ya_existe_tiene_que_ser_el_del_compose(self):
        with tempfile.TemporaryDirectory() as t:
            a = os.path.join(t, "app")
            os.makedirs(os.path.join(a, "datos"))
            os.makedirs(os.path.join(a, "otra"))
            os.symlink(t, os.path.join(a, "atajo"))
            bind = lambda dev: {"type": "none", "o": "bind", "device": dev}  # noqa: E731
            config = {"volumes": {"datos": {"name": "estudio-demo_datos", "driver_opts": bind(os.path.join(a, "datos"))},
                      "cache": {"name": "estudio-demo_cache"}}}
            def existe(nombre, opciones, driver="local"):
                return [{"Name": nombre, "Driver": driver, "Options": opciones}]
            bien = (existe("estudio-demo_datos", bind(os.path.join(a, "datos"))) + existe("estudio-demo_cache", None)
                    + existe("estudio-demo_cache2", {}))
            self.assertEqual(revisar_compose.revisar_volumenes_existentes(config, a, "demo", bien), [])
            for nombre, malo in {
                "fuera": existe("estudio-demo_datos", bind(t)),
                "otra de dentro": existe("estudio-demo_datos", bind(os.path.join(a, "otra"))),
                "con dólar": existe("estudio-demo_cache", bind(os.path.join(a, "da$tos"))),
                "por un enlace": existe("estudio-demo_cache", bind(os.path.join(a, "atajo", "x"))),
                "sin opciones donde el compose las pone": existe("estudio-demo_datos", None),
                "otro driver": existe("estudio-demo_cache", None, "nfs"),
                "uno que no usa, de fuera": existe("estudio-demo_viejo", bind("/etc")),
            }.items():
                with self.subTest(nombre):
                    errores = revisar_compose.revisar_volumenes_existentes(config, a, "demo", malo)
                    self.assertTrue(errores)
                    self.assertIn("a mano", " ".join(errores))

    def test_ninguna_etiqueta_de_yaml_ni_claves_que_no_sean_texto(self):
        base = "services:\n  web:\n    image: x:1\n"
        malos = {
            "binaria en clave": base + "    !!binary ZW52X2ZpbGU=: [/etc/hostname]\n",
            "binaria en valor": base + "    command: !!binary aG9sYQ==\n",
            "propia": base + "    command: !foo hola\n",
            "reset de compose": base + "    ports: !reset []\n",
            "python": base + "    command: !!python/name:os.system\n",
            "str explícita": base + "    !!str env_file: /etc/hostname\n",
            "clave numérica": base + "    environment:\n      1: x\n",
            "clave booleana": base + "    environment:\n      on: x\n",
            "clave nula": base + "    environment:\n      ~: x\n",
            "services lista": "services: [web]\n",
            "servicio con nombre numérico": "services:\n  1: {image: x:1}\n",
            "profiles": base + "    profiles: [p]\n",
        }
        with tempfile.TemporaryDirectory() as t:
            ruta = Path(t) / "compose.yaml"
            for nombre, texto in malos.items():
                with self.subTest(nombre):
                    ruta.write_text(texto)
                    self.assertTrue(revisar_compose.revisar_original(str(ruta)))
            ruta.write_text("x-b: &b {image: 'x:1'}\nservices:\n  web:\n    <<: *b\n    environment: {A: '1'}\n")
            self.assertEqual(revisar_compose.revisar_original(str(ruta)), [])


class TestQuintaRevision(unittest.TestCase):
    """Quinta revisión de la 0.19: de una app a OTRA del mismo servidor."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="estudio-revision5-"))
        self.app = self.tmp / "app"
        self.app.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def web(self, **cambios):
        w = {"image": "x:1", "ports": [{"host_ip": "127.0.0.1", "target": 8000, "published": "8100"}]}
        w.update(cambios)
        return {k: v for k, v in w.items() if v is not None}

    def errores(self, servicios, **kw):
        return revisar_compose.revisar({"services": servicios}, str(self.app), 8100, app="demo", **kw)

    def test_lo_construido_lo_nombra_el_servidor_y_nadie_usa_un_nombre_del_estudio(self):
        construye = {"context": str(self.app)}
        self.assertEqual(self.errores({"web": self.web(image=None, build=construye)}), [])
        for nombre, web in {
            "build con image de otra": self.web(image="estudio-otra_web", build=construye),
            "build con image de un registro": self.web(image="postgres:16", build=construye),
            "build con tags": self.web(image=None, build={**construye, "tags": ["postgres:16"]}),
            "image del estudio": self.web(image="estudio-otra_web"),
            "image del estudio con versión": self.web(image="estudio-otra_web:latest"),
            "image del estudio con registro": self.web(image="docker.io/library/estudio-otra_web"),
            "image del estudio de antes": self.web(image="estudio-otra-web"),
        }.items():
            with self.subTest(nombre):
                self.assertTrue(self.errores({"web": web}))
        lim = revisar_compose.limites({"services": {"web": self.web(image=None, build=construye),
                                                    "base": {"image": "postgres:16"}}}, "demo", "256m", "0.5")
        self.assertEqual(lim["services"]["web"]["image"], "estudio-demo_web")
        self.assertNotIn("image", lim["services"]["base"])

    def test_un_nombre_de_servicio_que_no_sirve_para_imagen_no_pasa(self):
        construye = {"context": str(self.app)}
        self.assertTrue(self.errores({"web": self.web(), "a..b": {"build": construye}}))

    def test_ni_montajes_de_imagen_ni_otros_tipos(self):
        for tipo in ("image", "npipe", "cluster"):
            with self.subTest(tipo):
                v = {"type": tipo, "source": "estudio-otra_web", "target": "/x"}
                self.assertTrue(self.errores({"web": self.web(volumes=[v])}))
        self.assertEqual(self.errores({"web": self.web(volumes=[{"type": "tmpfs", "target": "/tmp"}])}), [])

    def test_nada_que_le_quite_el_nombre_o_la_direccion_a_otra(self):
        for clave, valor in {"container_name": "estudio-otra", "hostname": "estudio-otra", "domainname": "x.com",
                             "links": ["base:estudio-otra"], "external_links": ["estudio-otra-web-1"],
                             "mac_address": "02:42:ac:11:00:02"}.items():
            with self.subTest(clave):
                self.assertTrue(self.errores({"web": self.web(**{clave: valor})}))
        # Los que sólo cambian lo que resuelve ÉL, no los demás: se quedan.
        self.assertEqual(self.errores({"web": self.web(dns=["1.1.1.1"], dns_search=["x.com"],
                                                       extra_hosts=["api:10.0.0.1"])}), [])

    def test_en_la_red_del_proxy_solo_entra_web_y_nadie_tiene_net_raw(self):
        redes = {"default": {"name": "estudio-demo_default", "ipam": {}}, "proxy": {"external": True, "name": "proxy"}}
        c = {"services": {"web": self.web(networks={"default": None, "proxy": None}),
                          "base": {"image": "postgres:16", "networks": {"default": None, "proxy": None}}},
             "networks": redes}
        errores = revisar_compose.revisar(c, str(self.app), 8100, "proxy", app="demo")
        # Desde la sexta revisión, ninguno (ni web): la conecta construir.sh.
        self.assertTrue(any(e.startswith("base") for e in errores), errores)
        self.assertTrue(any(e.startswith("web") for e in errores), errores)
        lim = revisar_compose.limites({"services": {"web": self.web(), "base": {"image": "postgres:16"},
                                                    "t": telemetria(str(self.app), 4443)}},
                                      "demo", "256m", "0.5", "proxy", ("t", 4443))
        self.assertNotIn("networks", lim["services"]["web"])
        self.assertNotIn("networks", lim["services"]["base"])
        self.assertEqual(lim["services"]["web"]["cap_drop"], ["NET_RAW"])
        self.assertEqual(lim["services"]["base"]["cap_drop"], ["NET_RAW"])
        self.assertEqual(lim["services"]["t"]["cap_drop"], ["ALL"])

    def test_lo_que_no_va_en_la_imagen_lo_deja_fuera_un_dockerignore(self):
        a = self.app
        (a / ".env").write_text("X=1\n")
        (a / "datos").mkdir()
        construye = {"context": str(a)}
        def errores(build=construye):
            return self.errores({"web": self.web(image=None, build=build)})
        e = errores()
        self.assertTrue(e)
        self.assertIn(".dockerignore", " ".join(e))
        for bueno in (".env\ndatos\n", "# lo del servidor\n/.env\n/datos/\nnode_modules\n", "**/.env\ndatos/**\n"):
            with self.subTest(bueno):
                (a / ".dockerignore").write_text(bueno)
                self.assertEqual(errores(), [])
        for malo in (".env\n", "datos\n", ".env\ndatos\n!datos/publico\n", ".env\ndatos\n!.env\n", "env\ndatos\n"):
            with self.subTest(malo):
                (a / ".dockerignore").write_text(malo)
                self.assertTrue(errores())
        # El de su Dockerfile manda sobre el general (BuildKit).
        (a / ".dockerignore").write_text(".env\ndatos\n")
        (a / "Dockerfile.dockerignore").write_text("node_modules\n")
        self.assertTrue(errores())
        self.assertTrue(errores({**construye, "dockerfile": "Dockerfile"}))
        (a / "Dockerfile.dockerignore").unlink()
        # Un contexto sin .env ni datos no necesita nada.
        (a / "src").mkdir()
        self.assertEqual(errores({"context": str(a / "src")}), [])


class TestConstruirConSuConstructor(ConRaiz):
    def test_construye_con_su_constructor_baja_antes_de_parar_y_levanta_sin_bajar(self):
        d = self.preparada()
        (d / "app" / "compose.yaml").write_text("services: {web: {build: .}}\n")
        (d / "app" / ".dockerignore").write_text(".env\ndatos\n")
        app_c = AppContestando(int((d / "puerto").read_text()))
        try:
            r = self.orden("construir.sh", "demo")
        finally:
            app_c.parar()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        log = [l for l in self.log.read_text().splitlines() if l]
        i = lambda cond: next(n for n, l in enumerate(log) if cond(l))  # noqa: E731
        build = i(lambda l: l.startswith("compose") and " build" in l)
        self.assertIn("--builder estudio-demo", log[build])
        pull = i(lambda l: l.startswith("compose") and " pull" in l)
        self.assertIn("--ignore-buildable", log[pull])
        parar = i(lambda l: l.startswith("buildx stop estudio-demo"))
        ps = i(lambda l: l.startswith("ps") and "estudio-demo" in l)
        up = i(lambda l: l.startswith("compose") and " up " in l)
        self.assertTrue(build < parar < ps and pull < ps < up, log)
        self.assertIn("--pull never", log[up])

    def test_un_constructor_con_su_nombre_que_ve_las_imagenes_del_servidor_no_se_usa(self):
        d = self.preparada()
        (d / "app" / "compose.yaml").write_text("services: {web: {build: .}}\n")
        self.entorno["CONSTRUCTOR_FALSO"] = "docker"
        r = self.orden("construir.sh", "demo")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("docker buildx rm estudio-demo", r.stderr)
        self.assertNotIn("--builder", self.log.read_text())

    def test_quitar_borra_su_constructor(self):
        self.preparada()
        r = subprocess.run(["bash", str(SERVIDOR / "quitar-app.sh"), "demo"], capture_output=True, text=True,
                           env={**os.environ, **self.entorno}, stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("buildx rm estudio-demo", self.log.read_text())

    def test_las_copias_esperan_al_cerrojo_de_la_app(self):
        import fcntl
        d = self.preparada()
        for orden in (["ahora", "demo"], ["restaurar", "demo", "x.tar.gz"], ["adoptar", "demo", "--proyecto", "viejo"]):
            with self.subTest(orden[0]):
                with open(d / ".cerrojo", "a") as cerrojo:
                    fcntl.flock(cerrojo, fcntl.LOCK_EX)
                    p = subprocess.Popen([sys.executable, str(SERVIDOR / "respaldo.py"), *orden],
                                         env={**os.environ, **self.entorno}, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
                    time.sleep(1.5)
                    self.assertIsNone(p.poll(), f"{orden[0]} no esperó al cerrojo")
                p.communicate(timeout=60)


class TestSextaRevision(unittest.TestCase):
    """Sexta revisión de la 0.19: la imagen de otra app por su id, la red del
    proxy y el alias compartido."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="estudio-revision6-"))
        self.app = self.tmp / "app"
        self.app.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def web(self, **cambios):
        w = {"image": "x:1", "ports": [{"host_ip": "127.0.0.1", "target": 8000, "published": "8100"}]}
        w.update(cambios)
        return {k: v for k, v in w.items() if v is not None}

    def errores(self, servicios, red=None, redes=None):
        c = {"services": servicios}
        if redes is not None:
            c["networks"] = redes
        return revisar_compose.revisar(c, str(self.app), 8100, red, app="demo")

    def test_una_imagen_es_una_referencia_de_registro_con_nombre_nunca_un_id(self):
        d = "@sha256:" + "a" * 64
        for buena in ("postgres:16", "busybox", "ghcr.io/ella/app:1.2", "localhost:5000/app:1", "library/redis:7",
                      "busybox" + d, "tesla/fleet-telemetry:v0.7.0" + d, "registry-1.docker.io/x/caddy:2"):
            with self.subTest(buena):
                self.assertEqual(self.errores({"web": self.web(image=buena)}), [])
        for mala in ("671d035f5f25", "671d", "ab", "deadbeef:latest", "sha256:671d035f5f25", "sha256:" + "a" * 64,
                     "Postgres:16", "postgres:16 ", "postgres::16", "/postgres", "postgres@sha256:abc",
                     "0123/4567", "ghcr.io/abc"):
            with self.subTest(mala):
                self.assertTrue(self.errores({"web": self.web(image=mala)}))

    def test_pull_policy_lo_pone_el_servidor(self):
        for valor in ("never", "missing", "always", "build", "if_not_present"):
            with self.subTest(valor):
                self.assertTrue(self.errores({"web": self.web(pull_policy=valor)}))
        lim = revisar_compose.limites({"services": {"web": self.web(image=None, build={"context": str(self.app)}),
                                                    "base": {"image": "postgres:16"}}}, "demo", "256m", "0.5")
        self.assertEqual(lim["services"]["base"]["pull_policy"], "always")
        self.assertNotEqual(lim["services"]["web"].get("pull_policy"), "always")

    def test_la_red_del_proxy_no_es_de_ninguna_app_y_no_la_pone_el_compose(self):
        propia = {"default": {"name": "estudio-demo_default", "ipam": {}}}
        for red in ("estudio-otra_default", "estudio-demo_default"):
            with self.subTest(red):
                self.assertTrue(self.errores({"web": self.web()}, red=red))
        # Al proxy lo conecta construir.sh, con un alias propio: ni el
        # compose ni limites la ponen (compose le añadiría el alias «web»).
        proxy = {**propia, "proxy": {"external": True, "name": "proxy"}}
        self.assertTrue(self.errores({"web": self.web(networks={"default": None, "proxy": None})}, "proxy", proxy))
        lim = revisar_compose.limites({"services": {"web": self.web()}}, "demo", "256m", "0.5", "proxy")
        self.assertNotIn("networks", lim["services"]["web"])
        self.assertNotIn("networks", lim)


class TestConstruirSextaRevision(ConRaiz):
    def lista(self):
        d = self.preparada()
        (d / "app" / "compose.yaml").write_text("services: {web: {build: .}}\n")
        (d / "app" / ".dockerignore").write_text(".env\ndatos\n")
        return d

    def construir(self, d):
        app_c = AppContestando(int((d / "puerto").read_text()))
        try:
            return self.orden("construir.sh", "demo")
        finally:
            app_c.parar()

    def test_borra_sus_imagenes_de_antes_por_nombre_exacto_y_fija_su_constructor(self):
        d = self.lista()
        self.entorno["CONSTRUCTOR_FALSO"] = "ninguno"
        (self.tmp / "imagenes-falsas.json").write_text(json.dumps({"estudio-demo-web": "estudio-demo"}))
        r = self.construir(d)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        log = [l for l in self.log.read_text().splitlines() if l]
        quitar = [l for l in log if l.startswith("image rm")]
        self.assertEqual(quitar, ["image rm estudio-demo-web"])
        rm = max(n for n, l in enumerate(log) if l.startswith("rm") or l.startswith("ps"))
        up = next(n for n, l in enumerate(log) if l.startswith("compose") and " up " in l)
        self.assertTrue(log.index(quitar[0]) < up)
        crear = next(l for l in log if l.startswith("buildx create"))
        self.assertIn("image=moby/buildkit@sha256:", crear)
        # Su propia red: una bridge sólo suya (séptima revisión).
        self.assertIn("network=estudio-demo-constructor", crear)
        self.assertTrue(any(l.startswith("network create") and l.endswith("estudio-demo-constructor") for l in log))

    def test_una_imagen_de_antes_con_el_nombre_pero_de_otro_proyecto_no_se_borra(self):
        d = self.lista()
        (self.tmp / "imagenes-falsas.json").write_text(json.dumps({"estudio-demo-web": "estudio-demo-web-otra"}))
        self.assertEqual(self.construir(d).returncode, 0)
        self.assertFalse([l for l in self.log.read_text().splitlines() if l.startswith("image rm")])

    def test_web_se_conecta_al_proxy_solo_si_contesta(self):
        d = self.lista()
        (d / "red-proxy").write_text("proxy\n")
        r = self.orden("construir.sh", "demo")          # nadie contesta en su puerto
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("network connect", self.log.read_text())

    def test_conecta_web_a_la_red_del_proxy_con_un_alias_que_no_es_de_nadie(self):
        d = self.lista()
        (d / "red-proxy").write_text("proxy\n")
        r = self.construir(d)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        log = self.log.read_text().splitlines()
        self.assertIn("network connect --alias app.demo.estudio proxy abc123def456", log)
        (d / "red-proxy").write_text("estudio-otra_default\n")
        self.assertNotEqual(self.construir(d).returncode, 0)

    def mundo(self, **cambios):
        sitios = str(self.tmp / "sitios")
        # En «proxy», sólo el Caddy y el web de una app; los que fallan por
        # otra cosa, en «proxy2», para que lo que se mire sea eso.
        m = {"redes": ["proxy", "proxy2", "estudio-otra_default", "otra-red"], "valida": True,
             "contenedores": {"caddy": {"en_marcha": True, "redes": ["proxy", "otra-red"], "montajes": [sitios]},
                              "parado": {"en_marcha": False, "redes": ["proxy2"], "montajes": [sitios]},
                              "suelto": {"en_marcha": True, "redes": ["bridge"], "montajes": [sitios]},
                              "de-una-app": {"en_marcha": True, "redes": ["proxy2"], "proyecto": "estudio-otra",
                                             "montajes": [sitios]},
                              "no-es-caddy": {"en_marcha": True, "redes": ["proxy2"], "imagen": "nginx:1",
                                              "programa": "nginx", "montajes": [sitios]},
                              "web-de-otra": {"en_marcha": True, "redes": ["proxy"], "imagen": "estudio-otra_web",
                                              "programa": "httpd", "proyecto": "estudio-otra", "servicio": "web"},
                              "base-a-mano": {"en_marcha": True, "redes": ["otra-red"], "imagen": "postgres:16",
                                              "programa": "postgres", "proyecto": "mi-compose", "servicio": "db"}}}
        m.update(cambios)
        (self.tmp / "mundo.json").write_text(json.dumps(m))

    def test_sitio_comprueba_la_red_y_el_contenedor_antes_de_escribir_nada(self):
        d = self.lista()
        (d / "red-proxy").write_text("la-de-antes\n")
        sitios = self.tmp / "sitios"
        sitios.mkdir()
        self.mundo()
        for nombre, (contenedor, red) in {"red de una app": ("caddy", "estudio-otra_default"),
                                          "red que no existe": ("caddy", "no-existe"),
                                          "contenedor que no existe": ("nadie", "proxy"),
                                          "contenedor parado": ("parado", "proxy2"),
                                          "contenedor fuera de la red": ("suelto", "proxy"),
                                          "contenedor de una app": ("de-una-app", "proxy2"),
                                          "contenedor que no es un Caddy": ("no-es-caddy", "proxy2"),
                                          "red con más que el proxy y los web": ("caddy", "otra-red")}.items():
            with self.subTest(nombre):
                r = self.orden("sitio.sh", "demo", "demo.ejemplo.com", "--contenedor", contenedor, "--dir", str(sitios),
                               "--red", red)
                self.assertNotEqual(r.returncode, 0, nombre)
                self.assertEqual((d / "red-proxy").read_text(), "la-de-antes\n")
                self.assertEqual(list(sitios.iterdir()), [])
                self.assertNotIn("compose", self.log.read_text() if self.log.exists() else "")
        # Si el proxy no acepta el sitio, todo queda como estaba de verdad.
        self.mundo(valida=False)
        r = self.orden("sitio.sh", "demo", "demo.ejemplo.com", "--contenedor", "caddy", "--dir", str(sitios), "--red", "proxy")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual((d / "red-proxy").read_text(), "la-de-antes\n")
        self.assertEqual(list(sitios.iterdir()), [])
        # Y si sí, apunta al alias propio de la app.
        self.mundo()
        app_c = AppContestando(int((d / "puerto").read_text()))
        try:
            r = self.orden("sitio.sh", "demo", "demo.ejemplo.com", "--contenedor", "caddy", "--dir", str(sitios),
                           "--red", "proxy")
        finally:
            app_c.parar()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((d / "red-proxy").read_text(), "proxy\n")
        self.assertIn("reverse_proxy app.demo.estudio:8000", (sitios / "estudio-demo.caddy").read_text())

    def test_sitio_solo_escribe_en_la_carpeta_que_monta_ese_caddy_y_sin_seguir_enlaces(self):
        d = self.lista()
        (d / "red-proxy").write_text("la-de-antes\n")
        sitios = self.tmp / "sitios"
        sitios.mkdir()
        self.mundo()
        def sitio(carpeta):
            return self.orden("sitio.sh", "demo", "demo.ejemplo.com", "--contenedor", "caddy", "--dir", str(carpeta),
                              "--red", "proxy")
        otra = self.tmp / "otra"
        otra.mkdir()
        (self.tmp / "atajo").symlink_to(sitios)
        dentro = self.raiz / "demo" / "app"
        for nombre, carpeta in {"que no monta": otra, "por un enlace": self.tmp / "atajo", "de una app": dentro}.items():
            with self.subTest(nombre):
                if nombre == "de una app":
                    self.mundo(contenedores={**json.loads((self.tmp / "mundo.json").read_text())["contenedores"],
                                             "caddy": {"en_marcha": True, "redes": ["proxy"], "montajes": [str(dentro)]}})
                r = sitio(carpeta)
                self.assertNotEqual(r.returncode, 0, nombre)
                self.assertNotIn("compose", self.log.read_text() if self.log.exists() else "")
                self.assertEqual((d / "red-proxy").read_text(), "la-de-antes\n")
                self.assertFalse((carpeta / "estudio-demo.caddy").exists())
        # Si el de antes es un enlace, ni se lee ni se pisa lo de su destino.
        self.mundo()
        destino = self.tmp / "importante"
        destino.write_text("no tocar\n")
        (sitios / "estudio-demo.caddy").symlink_to(destino)
        r = sitio(sitios)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("enlace", r.stderr)
        self.assertNotIn("compose", self.log.read_text() if self.log.exists() else "")
        self.assertEqual(destino.read_text(), "no tocar\n")
        self.assertTrue((sitios / "estudio-demo.caddy").is_symlink())

    def test_sitio_deshace_la_red_y_el_sitio_si_el_proxy_no_recarga(self):
        d = self.lista()
        (d / "red-proxy").write_text("la-de-antes\n")
        sitios = self.tmp / "sitios"
        sitios.mkdir()
        (sitios / "estudio-demo.caddy").write_text("lo de antes\n")
        self.mundo(recarga=False)
        app_c = AppContestando(int((d / "puerto").read_text()))
        try:
            r = self.orden("sitio.sh", "demo", "demo.ejemplo.com", "--contenedor", "caddy", "--dir", str(sitios),
                           "--red", "proxy")
        finally:
            app_c.parar()
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual((d / "red-proxy").read_text(), "la-de-antes\n")
        self.assertEqual((sitios / "estudio-demo.caddy").read_text(), "lo de antes\n")
        self.assertIn("network disconnect proxy abc123def456", self.log.read_text())


class TestRespaldoSextaRevision(ConRaiz):
    def test_no_crea_la_carpeta_de_una_app_que_no_esta_preparada(self):
        for orden in (["ahora", "nadie"], ["estado", "nadie"], ["lista", "nadie"], ["adoptar", "nadie", "--proyecto", "viejo"]):
            with self.subTest(orden[0]):
                correr([sys.executable, str(SERVIDOR / "respaldo.py"), *orden], self.entorno)
                self.assertFalse((self.raiz / "nadie").exists())

    def test_adoptar_no_toma_una_app_del_estudio(self):
        self.preparada()
        r = correr([sys.executable, str(SERVIDOR / "respaldo.py"), "adoptar", "demo", "--proyecto", "estudio-otra"],
                   self.entorno)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("estudio", r.stderr)
        self.assertNotIn("estudio-otra", self.log.read_text() if self.log.exists() else "")

def hay_docker_de_verdad() -> bool:
    if not shutil.which("docker"):
        return False
    for orden in (["docker", "version"], ["docker", "image", "inspect", "busybox:latest"]):
        if subprocess.run(orden, capture_output=True, timeout=30).returncode != 0:
            return False
    return True


@unittest.skipUnless(hay_docker_de_verdad(), "hace falta Docker y la imagen busybox:latest en esta máquina")
class TestConDockerDeVerdad(unittest.TestCase):
    """Lo que un docker falso no puede decir: qué monta Docker de verdad.
    Cada prueba crea su proyecto `estudio-<app>` con un nombre al azar y lo
    quita al final por sus etiquetas, de uno en uno: nada más."""

    def setUp(self):
        import secrets
        self.tmp = Path(tempfile.mkdtemp(prefix="estudio-docker-"))
        self.app = f"prueba-{secrets.token_hex(4)}"
        self.entorno = {"ESTUDIO_RAIZ": str(self.tmp / "srv"), "ESTUDIO_ESPERA": "30"}
        r = correr(["bash", str(SERVIDOR / "preparar-app.sh"), self.app], self.entorno)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.d = self.tmp / "srv" / self.app
        self.a = self.d / "app"
        (self.a / "datos").mkdir()
        (self.a / "datos" / "LEEME").write_text("lo de la app\n")

    def tearDown(self):
        proyecto = f"label=com.docker.compose.project=estudio-{self.app}"
        for id_ in correr(["docker", "ps", "-aq", "--filter", proyecto]).stdout.split():
            correr(["docker", "rm", "-f", id_])
        for red in correr(["docker", "network", "ls", "-q", "--filter", proyecto]).stdout.split():
            correr(["docker", "network", "rm", red])
        # Su constructor y sus imágenes, por nombre exacto.
        correr(["docker", "buildx", "rm", f"estudio-{self.app}"])
        correr(["docker", "network", "rm", f"estudio-{self.app}-constructor"])
        for imagen in (f"estudio-{self.app}_web", f"estudio-{self.app}-web"):
            correr(["docker", "rmi", "-f", imagen])
        shutil.rmtree(self.tmp, ignore_errors=True)

    def compose(self, volumen: str) -> None:
        (self.a / "compose.yaml").write_text(
            "services:\n  web:\n    image: busybox:latest\n"
            '    command: ["httpd", "-f", "-p", "8000", "-h", "/d"]\n'
            '    ports: ["127.0.0.1:${PUERTO:-8000}:8000"]\n'
            f'    volumes: ["{volumen}"]\n')

    def construir(self):
        return correr(["bash", str(SERVIDOR / "construir.sh"), self.app], self.entorno, cwd="/")

    def contenedores(self) -> list[str]:
        return correr(["docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project=estudio-{self.app}"]).stdout.split()

    def test_lo_que_se_monta_por_stdin_es_lo_que_se_reviso(self):
        self.compose("./datos:/d:ro")
        r = self.construir()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        montajes = json.loads(correr(["docker", "inspect", f"estudio-{self.app}-web-1",
                                      "--format", "{{json .Mounts}}"]).stdout)
        self.assertEqual([(m["Source"], m["Destination"], m["RW"]) for m in montajes],
                         [(str(self.a / "datos"), "/d", False)])
        self.assertEqual(correr(["docker", "exec", f"estudio-{self.app}-web-1", "cat", "/d/LEEME"]).stdout,
                         "lo de la app\n")

    def revisar_de_verdad(self, compose: str, otros: dict | None = None):
        """`docker compose config` de verdad sobre archivos de verdad, y el
        revisor como lo llama construir.sh: con el compose original."""
        (self.a / "compose.yaml").write_text(compose)
        (self.a / ".env").write_text("X=1\n")
        for nombre, texto in (otros or {}).items():
            (self.a / nombre).write_text(texto)
        config = correr(["docker", "compose", "-p", f"estudio-{self.app}", "-f", str(self.a / "compose.yaml"),
                         "config", "--format", "json"], {"PUERTO": "8100"})
        self.assertEqual(config.returncode, 0, config.stderr)
        return correr([sys.executable, str(SERVIDOR / "revisar_compose.py"), "--carpeta", str(self.a), "--puerto", "8100",
                       "--app", self.app, "--original", str(self.a / "compose.yaml")], entrada=config.stdout)

    def test_lo_que_config_ya_resolvio_se_mira_en_el_compose_original(self):
        base = ('services:\n  web:\n    image: busybox:latest\n    ports: ["127.0.0.1:${PUERTO:-8000}:8000"]\n')
        otro = {"otro.yaml": "services:\n  base:\n    image: busybox:latest\n", "etiquetas": "a=b\n"}
        casos = {
            "env_file de fuera": base + "    env_file: [/etc/hostname]\n",
            "env_file con dos": base + "    env_file: [.env, .env]\n",
            "env_file largo de fuera": base + "    env_file:\n      - path: /etc/hostname\n",
            "include": "include: [otro.yaml]\n" + base,
            "extends": base + "    extends: {file: otro.yaml, service: base}\n",
            "label_file": base + "    label_file: etiquetas\n",
            "con un ancla": "x-malo: &malo\n  env_file: /etc/hostname\n" + base + "    <<: *malo\n",
            # yaml la lee como bytes y compose como «env_file»: lee /etc/hostname.
            "clave binaria": base + "    !!binary ZW52X2ZpbGU=: [/etc/hostname]\n",
            "profiles": base + "    profiles: [p]\n",
        }
        for nombre, compose in casos.items():
            with self.subTest(nombre):
                r = self.revisar_de_verdad(compose, otro)
                self.assertNotEqual(r.returncode, 0, nombre)
        for compose in (base + "    env_file: .env\n", base + "    env_file: [.env]\n",
                        base + "    env_file:\n      - path: .env\n", base):
            with self.subTest(compose):
                r = self.revisar_de_verdad(compose)
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_un_contenedor_de_antes_no_cambia_lo_revisado_mientras_se_construye(self):
        """Cuarta revisión: un contenedor del despliegue anterior seguía vivo
        mientras se construía, cambió ./x/y por `../..` y `web` montó la
        carpeta de la app en el servidor para escribir."""
        x = self.a / "x"
        (x / "y").mkdir(parents=True)
        (self.a / "compose.yaml").write_text(
            "services:\n  web:\n    image: busybox:latest\n"
            '    command: ["httpd", "-f", "-p", "8000", "-h", "/d"]\n'
            '    ports: ["127.0.0.1:${PUERTO:-8000}:8000"]\n    volumes: ["./datos:/d:ro"]\n'
            "  viejo:\n    image: busybox:latest\n    volumes: [\"./x:/x\"]\n"
            "    command: [\"sh\", \"-c\", \"while [ ! -e /x/disparo ]; do sleep 0.2; done; sleep 2; "
            "rm -rf /x/y; ln -s ../.. /x/y; sleep 3600\"]\n")
        r = self.construir()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # El siguiente ya no trae a «viejo»; web se construye (6 s) y monta ./x/y.
        (self.a / "Dockerfile").write_text("FROM busybox:latest\nRUN sleep 6\n")
        (self.a / ".dockerignore").write_text(".env\ndatos\n")
        (self.a / "compose.yaml").write_text(
            "services:\n  web:\n    build: .\n"
            '    command: ["httpd", "-f", "-p", "8000", "-h", "/y"]\n'
            '    ports: ["127.0.0.1:${PUERTO:-8000}:8000"]\n    volumes: ["./x/y:/y"]\n')
        (x / "disparo").write_text("")
        r = self.construir()
        self.assertTrue((x / "y").is_symlink(), "el contenedor de antes no llegó a cambiarla")
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("enlace", r.stdout + r.stderr)
        for id_ in self.contenedores():
            for m in json.loads(correr(["docker", "inspect", id_, "--format", "{{json .Mounts}}"]).stdout):
                self.assertNotEqual(os.path.realpath(m["Source"]), str(self.d))

    def test_un_volumen_que_ya_existia_con_otra_carpeta_no_se_monta(self):
        fuera = self.tmp / "fuera"
        fuera.mkdir()
        nombre = f"estudio-{self.app}_datos"
        r = correr(["docker", "volume", "create", "--driver", "local", "--opt", "type=none", "--opt", "o=bind",
                    "--opt", f"device={fuera}", nombre])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.addCleanup(correr, ["docker", "volume", "rm", nombre])
        (self.a / "compose.yaml").write_text(
            "services:\n  web:\n    image: busybox:latest\n"
            '    command: ["httpd", "-f", "-p", "8000", "-h", "/d"]\n'
            '    ports: ["127.0.0.1:${PUERTO:-8000}:8000"]\n    volumes: ["datos:/d"]\nvolumes:\n  datos: {}\n')
        r = self.construir()
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(nombre, r.stderr)
        self.assertIn("a mano", r.stderr)
        self.assertEqual(self.contenedores(), [])

    def test_el_publico_monta_sus_certificados_de_fuera_de_app_y_solo_el(self):
        if not shutil.which("openssl"):
            self.skipTest("hace falta openssl")
        digest = correr(["docker", "image", "inspect", "alpine:latest", "--format", "{{index .RepoDigests 0}}"]).stdout.strip()
        if "@sha256:" not in digest:
            self.skipTest("hace falta alpine:latest con su digest")
        n = puerto_libre()
        while 8100 <= n <= 8999:
            n = puerto_libre()
        (self.tmp / "passwd").write_text("")
        self.entorno["ESTUDIO_PASSWD"] = str(self.tmp / "passwd")
        uid = os.getuid()
        r = correr(["bash", str(SERVIDOR / "puertos.sh"), self.app, "certificado", "--dominio", "t.ejemplo.com",
                    "--uid", str(uid)], self.entorno)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(correr(["bash", str(SERVIDOR / "puertos.sh"), self.app, "abrir", "telemetria", str(n)],
                                self.entorno).returncode, 0)
        certs = self.d / "certs"

        def compose(montaje_de_web=""):
            (self.a / "compose.yaml").write_text(
                "services:\n  web:\n    image: busybox:latest\n"
                '    command: ["httpd", "-f", "-p", "8000", "-h", "/d"]\n'
                '    ports: ["127.0.0.1:${PUERTO:-8000}:8000"]\n'
                f'    volumes: ["./datos:/d:ro"{montaje_de_web}]\n'
                f"  telemetria:\n    image: {digest}\n    user: \"{uid}:{uid}\"\n    read_only: true\n"
                f"    cap_drop: [ALL]\n    command: [\"nc\", \"-lk\", \"-p\", \"{n}\", \"-e\", \"cat\"]\n"
                f'    ports: ["{n}:{n}"]\n    volumes: ["{certs}:/certs:ro"]\n')
        # Otro servicio que también la monte, no; ni ella para escribir.
        compose(f', "{certs}:/c:ro"')
        self.assertNotEqual(self.construir().returncode, 0)
        (self.a / "compose.yaml").write_text((self.a / "compose.yaml").read_text())
        compose()
        texto = (self.a / "compose.yaml").read_text()
        (self.a / "compose.yaml").write_text(texto.replace(f"{certs}:/certs:ro", f"{certs}:/certs"))
        self.assertNotEqual(self.construir().returncode, 0)
        self.assertEqual(self.contenedores(), [])
        compose()
        r = self.construir()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        montajes = json.loads(correr(["docker", "inspect", f"estudio-{self.app}-telemetria-1",
                                      "--format", "{{json .Mounts}}"]).stdout)
        self.assertEqual([(m["Source"], m["Destination"], m["RW"]) for m in montajes], [(str(certs), "/certs", False)])
        leida = correr(["docker", "exec", f"estudio-{self.app}-telemetria-1", "head", "-c", "27", "/certs/servidor.key"])
        self.assertEqual(leida.stdout, "-----BEGIN PRIVATE KEY-----")

    def test_un_enlace_con_dolar_en_el_nombre_ya_no_se_monta(self):
        """Reproducido el 9-dic: se revisaba `datos$${X}` (no existe) y se
        montaba `datos${X}`, un enlace a la carpeta de arriba de la app."""
        (self.a / "datos${X}").symlink_to(self.d)
        self.compose("./datos$${X}:/d:ro")
        r = self.construir()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("$", r.stderr)
        self.assertEqual(self.contenedores(), [])

class TestCortafuegos(ConRaiz):
    """`instalar cortafuegos` con `id`, `ufw`, `ss` y `sshd` falsos: lo que
    haría en un servidor de verdad se apunta en un registro y no se hace."""

    def setUp(self):
        super().setUp()
        if not Path("/etc/os-release").read_text().count("ID=ubuntu") + \
                Path("/etc/os-release").read_text().count("ID=debian"):
            self.skipTest("instalar.sh sólo arranca en Ubuntu o Debian")
        self.ufw_log = self.tmp / "ufw.log"
        self.escucha = self.tmp / "escucha"
        falsos = {
            "id": '[ "$1" = "-u" ] && echo 0 || echo root',
            "sshd": 'echo "port 22"',
            "ss": f'cat {self.escucha}',
            "ufw": f'echo "$*" >> {self.ufw_log}; [ "$1" = status ] && echo "Status: inactive"; exit 0',
        }
        for nombre, cuerpo in falsos.items():
            (self.bin / nombre).write_text(f"#!/bin/sh\n{cuerpo}\n")
            (self.bin / nombre).chmod(0o755)

    def escuchando(self, *direcciones):
        self.escucha.write_text("".join(f"LISTEN 0 4096 {d} 0.0.0.0:*\n" for d in direcciones))

    def ufw(self):
        return self.ufw_log.read_text().splitlines() if self.ufw_log.exists() else []

    def test_con_otro_servicio_abierto_no_lo_enciende_y_dice_como_elegir(self):
        self.escuchando("0.0.0.0:22", "0.0.0.0:25565", "127.0.0.1:5432", "[::]:8080", "[::1]:631")
        r = self.orden("instalar.sh", "cortafuegos")
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("8080 25565", r.stderr)
        self.assertIn("--abrir 8080,25565", r.stdout)
        self.assertNotIn("--force enable", " ".join(self.ufw()))

    def test_con_abrir_los_deja_abiertos_y_lo_enciende(self):
        self.escuchando("0.0.0.0:22", "0.0.0.0:25565")
        r = self.orden("instalar.sh", "cortafuegos", "--abrir", "25565")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("allow 25565/tcp", self.ufw())
        self.assertIn("allow 22/tcp", self.ufw())
        self.assertIn("--force enable", self.ufw())

    def test_vacio_lo_enciende_sin_preguntar_y_nunca_lo_apaga(self):
        self.escuchando("0.0.0.0:22")
        r = self.orden("instalar.sh", "cortafuegos")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.ufw()[-1], "status")
        for linea in self.ufw():
            self.assertNotRegex(linea, r"disable|delete|reset|deny 22")

    def test_sin_nada_escuchando_hacia_fuera_lo_enciende_en_vez_de_cortar_mudo(self):
        """Con `pipefail`, el `grep -v` vacío salía 1 y el guion acababa sin
        decir nada (medido con el claude real el 28-nov). Y sin `sshd -T`."""
        (self.bin / "sshd").write_text("#!/bin/sh\nexit 1\n")
        self.escuchando("127.0.0.1:22")
        r = self.orden("instalar.sh", "cortafuegos")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("--force enable", self.ufw())
        self.assertIn("allow 22/tcp", self.ufw())

    def test_un_abrir_que_no_son_puertos_no_hace_nada(self):
        self.escuchando("0.0.0.0:22")
        r = self.orden("instalar.sh", "cortafuegos", "--abrir", "22;reboot")
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("--force enable", self.ufw())


class TestEnv(ConRaiz):
    def test_generar_deja_un_valor_al_azar_en_600_y_no_lo_ensena(self):
        d = self.preparada()
        r = self.orden("env.sh", "demo", "generar", "SECRET_KEY")
        self.assertEqual(r.returncode, 0, r.stderr)
        env = d / "app" / ".env"
        self.assertEqual(stat.S_IMODE(env.stat().st_mode), 0o600)
        valor = env.read_text().strip().split("=", 1)[1]
        self.assertEqual(len(valor), 64)
        self.assertNotIn(valor, r.stdout + r.stderr)
        # Otra vez: se sustituye, no se duplica.
        self.orden("env.sh", "demo", "generar", "SECRET_KEY")
        self.assertEqual(env.read_text().count("SECRET_KEY="), 1)
        self.assertNotIn(valor, env.read_text())

    def test_poner_lee_el_valor_de_la_entrada_y_claves_no_lo_dice(self):
        d = self.preparada()
        r = self.orden("env.sh", "demo", "poner", "API_KEY", entrada="sk-valor-de-ella\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("sk-valor-de-ella", r.stdout + r.stderr)
        self.assertIn("API_KEY=sk-valor-de-ella", (d / "app" / ".env").read_text())
        self.assertEqual(self.orden("env.sh", "demo", "hay", "API_KEY").stdout.strip(), "sí")
        self.assertEqual(self.orden("env.sh", "demo", "hay", "OTRA").stdout.strip(), "no")
        claves = self.orden("env.sh", "demo", "claves").stdout
        self.assertIn("API_KEY: con valor", claves)
        self.assertNotIn("sk-valor", claves)

    def test_sin_valor_no_se_cambia_nada(self):
        d = self.preparada()
        r = self.orden("env.sh", "demo", "poner", "API_KEY", entrada="")
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((d / "app" / ".env").exists())

    def test_desde_ejemplo_anade_solo_lo_que_falta(self):
        d = self.preparada()
        (d / "app" / ".env.ejemplo").write_text("# comentario\nSECRET_KEY=cambiame\nDEBUG=0\n")
        self.orden("env.sh", "demo", "poner", "SECRET_KEY", entrada="el-bueno\n")
        self.orden("env.sh", "demo", "desde-ejemplo")
        env = (d / "app" / ".env").read_text()
        self.assertIn("SECRET_KEY=el-bueno", env)
        self.assertNotIn("cambiame", env)
        self.assertIn("DEBUG=0", env)

    def test_una_clave_rara_no_se_escribe(self):
        self.preparada()
        for mala in ("minus", "A=B", "-x", "X Y"):
            self.assertNotEqual(self.orden("env.sh", "demo", "generar", mala).returncode, 0, mala)



@unittest.skipUnless(hay_docker_de_verdad(), "hace falta Docker de verdad (y busybox:latest)")
class TestConDosApps(unittest.TestCase):
    """Quinta revisión: lo que una app podía hacerle a OTRA del mismo
    servidor. Dos apps con nombre al azar; se quita sólo lo suyo, por nombre
    exacto: contenedores (por etiqueta), redes, constructores e imágenes."""

    def setUp(self):
        import secrets
        self.tmp = Path(tempfile.mkdtemp(prefix="estudio-dos-"))
        self.entorno = {"ESTUDIO_RAIZ": str(self.tmp / "srv"), "ESTUDIO_ESPERA": "30"}
        self.apps = []
        for _ in range(2):
            app = f"prueba-{secrets.token_hex(4)}"
            r = correr(["bash", str(SERVIDOR / "preparar-app.sh"), app], self.entorno)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.apps.append(app)
            self.addCleanup(self.quitar_lo_suyo, app)
        self.a, self.b = self.apps

    def quitar_lo_suyo(self, app):
        proyecto = f"label=com.docker.compose.project=estudio-{app}"
        for id_ in correr(["docker", "ps", "-aq", "--filter", proyecto]).stdout.split():
            correr(["docker", "rm", "-f", id_])
        for red in correr(["docker", "network", "ls", "-q", "--filter", proyecto]).stdout.split():
            correr(["docker", "network", "rm", red])
        correr(["docker", "buildx", "rm", f"estudio-{app}"])
        correr(["docker", "network", "rm", f"estudio-{app}-constructor"])
        for imagen in (f"estudio-{app}_web", f"estudio-{app}-web"):
            correr(["docker", "rmi", "-f", imagen])
        shutil.rmtree(self.tmp, ignore_errors=True)

    def carpeta(self, app):
        return self.tmp / "srv" / app / "app"

    def escribir(self, app, compose, dockerfile=None):
        a = self.carpeta(app)
        (a / "compose.yaml").write_text(compose)
        if dockerfile is not None:
            (a / "Dockerfile").write_text(dockerfile)

    def construir(self, app):
        return correr(["bash", str(SERVIDOR / "construir.sh"), app], self.entorno, cwd="/")

    WEB = ('    command: ["httpd", "-f", "-p", "8000", "-h", "/"]\n'
           '    ports: ["127.0.0.1:${PUERTO:-8000}:8000"]\n')

    def imagen_de(self, app):
        nombre = correr(["docker", "inspect", f"estudio-{app}-web-1", "--format", "{{.Config.Image}}"]).stdout.strip()
        return nombre, correr(["docker", "image", "inspect", nombre, "--format", "{{.Id}}"]).stdout.strip()

    def la_a_construida(self):
        self.escribir(self.a, "services:\n  web:\n    build: .\n" + self.WEB,
                      "FROM busybox:latest\nRUN echo de-la-a > /marca\n")
        r = self.construir(self.a)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return self.imagen_de(self.a)

    def test_lo_que_construye_una_app_no_pisa_la_imagen_de_otra(self):
        nombre, id_a = self.la_a_construida()
        self.escribir(self.b, f"services:\n  web:\n    build: .\n    image: {nombre}\n" + self.WEB,
                      "FROM busybox:latest\nRUN echo de-la-b > /marca\n")
        r = self.construir(self.b)
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(correr(["docker", "image", "inspect", nombre, "--format", "{{.Id}}"]).stdout.strip(), id_a)
        # Y sin `image:`, la suya tiene un nombre que la A no puede producir.
        self.escribir(self.b, "services:\n  web:\n    build: .\n" + self.WEB)
        r = self.construir(self.b)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.imagen_de(self.b)[0], f"estudio-{self.b}_web")
        self.assertEqual(correr(["docker", "image", "inspect", nombre, "--format", "{{.Id}}"]).stdout.strip(), id_a)
        # Ni NET_RAW (ARP en la red del proxy).
        caps = correr(["docker", "inspect", f"estudio-{self.b}-web-1", "--format", "{{json .HostConfig.CapDrop}}"]).stdout
        self.assertIn("NET_RAW", caps)

    def test_el_build_no_ve_las_imagenes_de_otra_app_y_si_las_de_un_registro(self):
        nombre, _ = self.la_a_construida()
        for dockerfile in (f"FROM {nombre}\nRUN cat /marca\n",
                           f"FROM busybox:latest\nCOPY --from={nombre} /marca /marca\n"):
            with self.subTest(dockerfile):
                self.escribir(self.b, "services:\n  web:\n    build: .\n" + self.WEB, dockerfile)
                r = self.construir(self.b)
                self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.escribir(self.b, "services:\n  web:\n    build: .\n" + self.WEB, "FROM busybox:latest\n")
        r = self.construir(self.b)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # Y el constructor queda parado (servidores de 1 GB).
        estado = correr(["docker", "buildx", "inspect", f"estudio-{self.b}"]).stdout
        self.assertRegex(estado, r"Status:\s+(stopped|inactive)")

    def test_la_cache_de_build_de_una_app_no_la_lee_otra(self):
        cache = "RUN --mount=type=cache,id=compartida,target=/c"
        self.escribir(self.a, "services:\n  web:\n    build: .\n" + self.WEB,
                      f"FROM busybox:latest\n{cache} sh -c 'echo secreto > /c/f'\n")
        r = self.construir(self.a)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.escribir(self.b, "services:\n  web:\n    build: .\n" + self.WEB,
                      f"FROM busybox:latest\n{cache} test ! -e /c/f\n")
        r = self.construir(self.b)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_una_imagen_que_no_esta_en_un_registro_no_se_levanta_y_lo_de_antes_sigue(self):
        import secrets
        self.escribir(self.a, "services:\n  web:\n    image: busybox:latest\n" + self.WEB)
        r = self.construir(self.a)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        antes = correr(["docker", "ps", "-q", "--filter", f"label=com.docker.compose.project=estudio-{self.a}"]).stdout.split()
        # Una etiqueta que sólo existe en este servidor (como la que otra app pudo poner antes).
        local = f"busybox:estudio-{secrets.token_hex(4)}"
        correr(["docker", "tag", "busybox:latest", local])
        self.addCleanup(correr, ["docker", "rmi", local])
        self.escribir(self.a, f"services:\n  web:\n    image: {local}\n" + self.WEB)
        r = self.construir(self.a)
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        ahora = correr(["docker", "ps", "-q", "--filter", f"label=com.docker.compose.project=estudio-{self.a}"]).stdout.split()
        self.assertEqual(ahora, antes)


@unittest.skipUnless(hay_docker_de_verdad(), "hace falta Docker de verdad (y busybox:latest)")
class TestConDosAppsSextaRevision(TestConDosApps):
    test_lo_que_construye_una_app_no_pisa_la_imagen_de_otra = None
    test_el_build_no_ve_las_imagenes_de_otra_app_y_si_las_de_un_registro = None
    test_la_cache_de_build_de_una_app_no_la_lee_otra = None
    test_una_imagen_que_no_esta_en_un_registro_no_se_levanta_y_lo_de_antes_sigue = None

    def la_a_con_su_secreto(self):
        self.escribir(self.a, "services:\n  web:\n    build: .\n" + self.WEB,
                      "FROM busybox:latest\nRUN echo secreto-de-la-a > /marca\n")
        (self.carpeta(self.a) / ".dockerignore").write_text(".env\ndatos\n")
        r = self.construir(self.a)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return correr(["docker", "image", "inspect", f"estudio-{self.a}_web", "--format", "{{.Id}}"]).stdout.strip()

    def test_la_imagen_de_otra_app_por_su_id_no_arranca(self):
        id_a = self.la_a_con_su_secreto().split(":", 1)[1]
        for corto in (id_a[:12], id_a[:4]):
            with self.subTest(corto):
                self.escribir(self.b, f"services:\n  web:\n    image: \"{corto}\"\n    pull_policy: never\n"
                              '    command: ["sh", "-c", "cat /marca; httpd -f -p 8000 -h /"]\n'
                              '    ports: ["127.0.0.1:${PUERTO:-8000}:8000"]\n')
                r = self.construir(self.b)
                self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(correr(["docker", "ps", "-aq", "--filter",
                                         f"label=com.docker.compose.project=estudio-{self.b}"]).stdout.split(), [])

    def test_sus_imagenes_de_antes_se_borran_por_nombre_exacto_y_las_de_otra_no(self):
        # Como las dejaba compose: con su etiqueta de proyecto.
        for app in self.apps:
            r = correr(["docker", "build", "-q", "-t", f"estudio-{app}-web", "--label",
                        f"com.docker.compose.project=estudio-{app}", "-"], entrada="FROM busybox:latest\n")
            self.assertEqual(r.returncode, 0, r.stderr)
        self.la_a_con_su_secreto()
        hay = lambda nombre: correr(["docker", "image", "inspect", nombre]).returncode == 0  # noqa: E731
        self.assertFalse(hay(f"estudio-{self.a}-web"))
        self.assertTrue(hay(f"estudio-{self.b}-web"))
        imagen = correr(["docker", "buildx", "inspect", f"estudio-{self.a}"]).stdout
        self.assertIn("moby/buildkit@sha256:", imagen)

    def test_en_la_red_del_proxy_cada_web_tiene_su_alias_y_ninguno_se_llama_web(self):
        import secrets
        red = f"proxy-{secrets.token_hex(4)}"
        self.assertEqual(correr(["docker", "network", "create", red]).returncode, 0)
        def quitar_la_red():
            for app in self.apps:          # sus contenedores primero: si no, la red sigue en uso
                self.quitar_lo_suyo(app)
            correr(["docker", "network", "rm", red])
        self.addCleanup(quitar_la_red)
        for app in self.apps:
            (self.tmp / "srv" / app / "red-proxy").write_text(red + "\n")
            self.escribir(app, "services:\n  web:\n    image: busybox:latest\n" + self.WEB)
            r = self.construir(app)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        ip_a = correr(["docker", "inspect", f"estudio-{self.a}-web-1", "--format",
                       f"{{{{(index .NetworkSettings.Networks \"{red}\").IPAddress}}}}"]).stdout.strip()
        self.assertTrue(ip_a)
        r = correr(["docker", "run", "--rm", "--network", red, "busybox:latest", "sh", "-c",
                    f"nslookup app.{self.a}.estudio 127.0.0.11; echo ---; nslookup web 127.0.0.11"])
        suyo, _, web = r.stdout.partition("---")
        self.assertIn(ip_a, suyo)
        self.assertNotIn("Name:", web)   # busybox sólo escribe «Name:» si lo encuentra
        # Y la red de otra app no sirve de red del proxy.
        (self.tmp / "srv" / self.a / "red-proxy").write_text(f"estudio-{self.b}_default\n")
        self.assertNotEqual(self.construir(self.a).returncode, 0)

class TestInstalarCortado(ConRaiz):
    """`instalar` cortado a mitad (se cae la conexión, se reinicia el VPS) y
    vuelto a lanzar lo termina. Medido en un Debian 12 de 1 GB que se congeló
    desempaquetando Docker: después apt decía «dpkg was interrupted» y el kit
    confundía su propio Docker a medias con uno de ella (28-nov)."""

    def setUp(self):
        super().setUp()
        if not Path("/etc/os-release").read_text().count("ID=ubuntu") + \
                Path("/etc/os-release").read_text().count("ID=debian"):
            self.skipTest("instalar.sh sólo arranca en Ubuntu o Debian")
        self.dpkg_dir = self.tmp / "dpkg"
        (self.dpkg_dir / "updates").mkdir(parents=True)
        self.apt_log = self.tmp / "apt.log"
        self.docker_log = self.log
        (self.bin / "docker").unlink()  # el VPS empieza sin Docker…
        # …y sin el de esta máquina: un PATH sólo con lo que usa instalar.sh.
        sistema = self.tmp / "sistema"
        sistema.mkdir()
        for prog in ("bash", "sh", "env", "cat", "ls", "rm", "mkdir", "chmod", "touch", "sleep", "awk", "sed",
                     "grep", "head", "tail", "printf", "seq", "date", "mktemp", "tr", "cut", "sort", "df",
                     "dirname", "mv", "cp", "python3", "ss", "readlink"):
            if shutil.which(prog):
                (sistema / prog).symlink_to(shutil.which(prog))
        self.entorno["PATH"] = f"{self.bin}:{sistema}"
        t = self.tmp
        falsos = {
            "id": '[ "$1" = "-u" ] && echo 0 || echo root',
            "systemctl": "exit 0",
            # Ocupado mientras exista la marca «ocupado».
            "pgrep": f'[ -f {t}/ocupado ] && {{ n=$(cat {t}/ocupado); [ "$n" -gt 0 ] && {{ echo $((n-1)) > {t}/ocupado; exit 0; }}; }}; exit 1',
            "fuser": "exit 1",
            # dpkg: «a medias» mientras haya algo en updates/; --configure -a lo termina.
            "dpkg": f"""case "$1" in
  --audit) [ -n "$(ls -A {self.dpkg_dir}/updates)" ] && echo "docker.io: a medio configurar" ;;
  --configure) echo "dpkg $*" >> {self.apt_log}; rm -f {self.dpkg_dir}/updates/* ;;
esac
exit 0""",
            # apt-get install docker.io: deja docker SIN compose, apunta que
            # dpkg está a medias y se queda «desempaquetando» (aquí se le mata);
            # sin la marca «lento», lo termina de una.
            "apt-get": f"""echo "apt-get $*" >> {self.apt_log}
for a in "$@"; do
  if [ "$a" = docker.io ] || [ "$a" = docker-ce ]; then
    printf '#!/bin/sh\\n[ "$1" = compose ] && [ ! -f {t}/compose ] && exit 1\\necho "Docker version 0-falso"; exit 0\\n' > {self.bin}/docker
    chmod 755 {self.bin}/docker
    touch {self.dpkg_dir}/updates/0001
    [ -f {t}/lento ] && sleep 60
    touch {t}/compose; rm -f {self.dpkg_dir}/updates/*
  fi
done
exit 0""",
        }
        for nombre, cuerpo in falsos.items():
            (self.bin / nombre).write_text(f"#!/bin/sh\n{cuerpo}\n")
            (self.bin / nombre).chmod(0o755)
        self.entorno.update(ESTUDIO_DPKG_DIR=str(self.dpkg_dir), ESTUDIO_ESPERA_APT="3", ESTUDIO_PAUSA_APT="1")

    def apt(self):
        return self.apt_log.read_text() if self.apt_log.exists() else ""

    def test_matado_a_mitad_de_apt_la_siguiente_vez_lo_termina_y_completa_su_docker(self):
        (self.tmp / "lento").touch()
        proc = subprocess.Popen(["bash", str(SERVIDOR / "instalar.sh"), "docker"], env={**os.environ, **self.entorno},
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        try:
            fin = time.time() + 20
            while not (self.dpkg_dir / "updates" / "0001").exists() and time.time() < fin:
                time.sleep(0.1)
            self.assertTrue((self.bin / "docker").exists(), "no llegó a desempaquetar")
        finally:
            os.killpg(proc.pid, 9)  # el corte: el VPS se congela o se cae la conexión
            proc.communicate()
        self.assertFalse((self.tmp / "compose").exists())
        (self.tmp / "lento").unlink()
        r = self.orden("instalar.sh", "docker")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("quedó a medias; la termino", r.stdout)
        self.assertIn("dpkg --configure -a", self.apt())
        # Arreglar dependencias nunca a costa de quitar algo suyo.
        arreglo = [l for l in self.apt().splitlines() if " -f install" in l]
        self.assertTrue(arreglo and all("--no-remove" in l for l in arreglo), self.apt())
        self.assertIn("lo completo", r.stdout)
        self.assertTrue((self.tmp / "compose").exists())
        # Y una tercera vez, ya no hay nada que hacer.
        r = self.orden("instalar.sh", "docker")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("ya están", r.stdout)

    def test_instalar_docker_pone_python3_yaml_si_falta(self):
        """El revisor lee el compose original con yaml: Ubuntu y Debian lo
        traen (cloud-init), y si no, `instalar docker` lo pone."""
        (self.bin / "docker").write_text('#!/bin/sh\necho "Docker version 0-falso"\nexit 0\n')
        (self.bin / "docker").chmod(0o755)
        (self.bin / "python3").write_text(f'#!/bin/sh\ncase "$*" in *"import yaml"*) [ -f {self.tmp}/yaml ] || exit 1 ;; esac\n'
                                          f'exec {sys.executable} "$@"\n')
        (self.bin / "python3").chmod(0o755)
        (self.bin / "apt-get").write_text(f'#!/bin/sh\necho "apt-get $*" >> {self.apt_log}\n'
                                          f'case "$*" in *python3-yaml*) touch {self.tmp}/yaml ;; esac\nexit 0\n')
        r = self.orden("instalar.sh", "docker")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("install -y python3-yaml", self.apt())
        self.assertIn("python3-yaml instalado", r.stdout)
        (self.tmp / "yaml").touch()
        self.apt_log.unlink()
        self.assertEqual(self.orden("instalar.sh", "docker").returncode, 0)
        self.assertNotIn("python3-yaml", self.apt())

    def _docker_sin_buildx(self, origen):
        """El Docker de Ubuntu (docker.io) trae compose pero no buildx, que va
        en el paquete «docker-buildx»; el de docker.com, en «docker-buildx-plugin».
        Medido en el servidor de una usuaria, Ubuntu 24.04 con docker.io 29.1.3
        (10-dic): `instalar docker` decía «ya están» y el build fallaba."""
        (self.bin / "docker").write_text(
            f'#!/bin/sh\nif [ "$1" = buildx ]; then [ -f {self.tmp}/buildx ] || {{ echo "unknown flag: --name" >&2; exit 1; }}; '
            f'cat {self.tmp}/buildx; exit 0; fi\necho "Docker version 29.1.3"\nexit 0\n')
        (self.bin / "docker").chmod(0o755)
        (self.bin / "dpkg").write_text(f'#!/bin/sh\n[ "$1" = -s ] && [ "$2" = {origen} ] && exit 0\n[ "$1" = -s ] && exit 1\nexit 0\n')
        (self.bin / "dpkg").chmod(0o755)
        (self.bin / "apt-get").write_text(
            f'#!/bin/sh\necho "apt-get $*" >> {self.apt_log}\n'
            f'case "$*" in *"install -y docker-buildx"*) echo "github.com/docker/buildx 0.21.3" > {self.tmp}/buildx ;; esac\nexit 0\n')

    def test_con_el_docker_de_ubuntu_sin_buildx_instalar_docker_lo_pone(self):
        self._docker_sin_buildx("docker.io")
        r = self.orden("instalar.sh", "docker")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("install -y docker-buildx", self.apt())
        self.assertNotIn("docker-buildx-plugin", self.apt())
        self.assertIn("buildx", r.stdout)
        # Y la siguiente vez ya no instala nada.
        self.apt_log.unlink()
        self.assertEqual(self.orden("instalar.sh", "docker").returncode, 0)
        self.assertNotIn("buildx", self.apt())

    def test_con_el_docker_de_docker_com_sin_buildx_pone_su_plugin(self):
        self._docker_sin_buildx("docker-ce")
        (self.bin / "apt-get").write_text(
            f'#!/bin/sh\necho "apt-get $*" >> {self.apt_log}\n'
            f'case "$*" in *docker-buildx-plugin*) echo "github.com/docker/buildx v0.30.1" > {self.tmp}/buildx ;; esac\nexit 0\n')
        r = self.orden("instalar.sh", "docker")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("install -y docker-buildx-plugin", self.apt())

    def test_un_buildx_demasiado_viejo_para_compose_se_dice(self):
        self._docker_sin_buildx("docker.io")
        (self.bin / "apt-get").write_text(
            f'#!/bin/sh\necho "apt-get $*" >> {self.apt_log}\n'
            f'case "$*" in *"install -y docker-buildx"*) echo "github.com/docker/buildx 0.12.1" > {self.tmp}/buildx ;; esac\nexit 0\n')
        r = self.orden("instalar.sh", "docker")
        self.assertEqual(r.returncode, 1)
        self.assertIn("0.17", r.stderr)

    def test_un_docker_de_origen_desconocido_sin_buildx_no_se_toca(self):
        self._docker_sin_buildx("nada-de-esto")
        r = self.orden("instalar.sh", "docker")
        self.assertEqual(r.returncode, 1)
        self.assertIn("docker buildx version", r.stderr)
        self.assertNotIn("install -y docker", self.apt())

    def test_un_docker_suyo_sin_compose_no_se_toca(self):
        (self.bin / "docker").write_text('#!/bin/sh\n[ "$1" = compose ] && exit 1\necho "Docker version 1-suyo"\n')
        (self.bin / "docker").chmod(0o755)
        r = self.orden("instalar.sh", "docker")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no se toca un Docker que ya estaba", r.stderr)
        self.assertNotIn("install", self.apt())

    def test_con_apt_ocupado_espera_y_lo_dice(self):
        (self.tmp / "ocupado").write_text("3")
        r = self.orden("instalar.sh", "docker")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("instalando sus propias actualizaciones", r.stdout)
        self.assertIn("install", self.apt())

    def test_si_apt_sigue_ocupado_pasado_el_tope_lo_dice_y_no_instala(self):
        (self.tmp / "ocupado").write_text("100000")
        r = self.orden("instalar.sh", "docker")
        self.assertEqual(r.returncode, 1)
        self.assertIn("vuelve a intentarlo en un rato", r.stderr)
        self.assertNotIn("install", self.apt())


class TestAptOcupadoDeVerdad(unittest.TestCase):
    """28-nov, VPS real de Debian 12 sin `fuser`: `pgrep -x unattended-upgr`
    casaba con `unattended-upgrade-shutdown --wait-for-signal`, que corre
    siempre, y el kit esperaba 10 min en vano. Ahora se mira el cerrojo."""

    def _funcion(self):
        texto = (RAIZ / "servidor" / "instalar.sh").read_text()
        ini = texto.index("lock_tomado() {")
        fin = texto.index("\nPY\n}", ini) + len("\nPY\n}")
        return texto[ini:fin]

    def test_un_cerrojo_tomado_cuenta_y_uno_libre_no(self):
        import fcntl
        with tempfile.TemporaryDirectory() as d:
            ruta = Path(d) / "lock-frontend"
            ruta.write_text("")
            prueba = self._funcion() + '\nlock_tomado "$1" && echo tomado || echo libre\n'
            libre = subprocess.run(["bash", "-c", prueba, "x", str(ruta)], capture_output=True, text=True)
            self.assertEqual(libre.stdout.strip(), "libre")
            # dpkg lo toma con fcntl; desde otro proceso, como dpkg.
            ocupa = subprocess.Popen([sys.executable, "-c",
                                      "import fcntl,os,sys,time; fd=os.open(sys.argv[1], os.O_RDWR); "
                                      "fcntl.lockf(fd, fcntl.LOCK_EX); print('ya', flush=True); time.sleep(30)",
                                      str(ruta)], stdout=subprocess.PIPE, text=True)
            try:
                self.assertEqual(ocupa.stdout.readline().strip(), "ya")
                tomado = subprocess.run(["bash", "-c", prueba, "x", str(ruta)], capture_output=True, text=True)
                self.assertEqual(tomado.stdout.strip(), "tomado")
            finally:
                ocupa.kill(); ocupa.wait()

    def test_ya_no_busca_el_nombre_cortado_que_casa_con_el_vigilante_del_apagado(self):
        texto = (RAIZ / "servidor" / "instalar.sh").read_text()
        codigo = "\n".join(l for l in texto.splitlines() if not l.lstrip().startswith("#"))
        self.assertNotIn("unattended-upgr'", codigo)
        self.assertIn("/usr/bin/unattended-upgrade( |$)", codigo)


class TestSwap(ConRaiz):
    def setUp(self):
        super().setUp()
        if not Path("/etc/os-release").read_text().count("ID=ubuntu") + \
                Path("/etc/os-release").read_text().count("ID=debian"):
            self.skipTest("instalar.sh sólo arranca en Ubuntu o Debian")
        self.registro = self.tmp / "swap.log"
        for nombre, cuerpo in {"id": '[ "$1" = "-u" ] && echo 0 || echo root',
                               "fallocate": 'eval f=\\${$#}; : > "$f"',
                               "mkswap": f'echo "mkswap $*" >> {self.registro}',
                               "swapon": f'echo "swapon $*" >> {self.registro}'}.items():
            (self.bin / nombre).write_text(f"#!/bin/sh\n{cuerpo}\n")
            (self.bin / nombre).chmod(0o755)
        self.meminfo = self.tmp / "meminfo"
        self.archivo = self.tmp / "swapfile"
        self.fstab = self.tmp / "fstab"
        self.fstab.write_text("UUID=x / ext4 defaults 0 1\n")
        self.entorno.update(ESTUDIO_MEMINFO=str(self.meminfo), ESTUDIO_SWAPFILE=str(self.archivo),
                            ESTUDIO_FSTAB=str(self.fstab))

    def memoria(self, mem_mb, swap_mb):
        self.meminfo.write_text(f"MemTotal: {mem_mb * 1024} kB\nSwapTotal: {swap_mb * 1024} kB\n")

    def test_un_vps_de_1_gb_sin_swap_la_recibe_y_queda_en_fstab(self):
        self.memoria(960, 0)
        r = self.orden("instalar.sh", "swap")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("swap de 2048 MB", r.stdout)
        self.assertTrue(self.archivo.exists())
        self.assertEqual(stat.S_IMODE(self.archivo.stat().st_mode), 0o600)
        self.assertIn(f"{self.archivo} none swap sw 0 0", self.fstab.read_text())
        self.assertIn(f"swapon {self.archivo}", self.registro.read_text())

    def test_con_swap_o_con_memoria_de_sobra_no_se_toca_nada(self):
        for mem, swap in ((960, 2300), (4000, 0)):
            self.memoria(mem, swap)
            r = self.orden("instalar.sh", "swap")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertFalse(self.archivo.exists())
        self.assertEqual(self.fstab.read_text(), "UUID=x / ext4 defaults 0 1\n")

    def test_un_swapfile_que_no_es_del_kit_no_se_toca_y_el_suyo_cortado_se_enciende(self):
        self.memoria(960, 0)
        self.archivo.write_text("de ella")
        r = self.orden("instalar.sh", "swap")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.archivo.read_text(), "de ella")
        # El del kit, cortado entre crearlo y encenderlo: se enciende.
        self.archivo.unlink()
        self.assertEqual(self.orden("instalar.sh", "swap").returncode, 0)
        self.fstab.write_text("UUID=x / ext4 defaults 0 1\n")
        r = self.orden("instalar.sh", "swap")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("había quedado a medias", r.stdout)
        self.assertIn(f"{self.archivo} none swap sw 0 0", self.fstab.read_text())

    def test_la_del_kit_encendida_pero_cortada_antes_de_fstab_se_apunta(self):
        self.memoria(960, 0)
        self.assertEqual(self.orden("instalar.sh", "swap").returncode, 0)
        # El corte llegó entre swapon y fstab: ya está encendida.
        self.fstab.write_text("UUID=x / ext4 defaults 0 1\n")
        self.memoria(960, 2048)
        r = self.orden("instalar.sh", "swap")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("tras reiniciar", r.stdout)
        self.assertEqual(self.fstab.read_text().count(f"{self.archivo} none swap"), 1)
        # Y la que no es del kit, aunque no esté en fstab, no se apunta.
        (self.raiz / ".del-kit" / "swap").unlink()
        self.fstab.write_text("UUID=x / ext4 defaults 0 1\n")
        self.assertIn("no se toca", self.orden("instalar.sh", "swap").stdout)
        self.assertNotIn("swap", self.fstab.read_text())

    def test_un_vps_de_2_gb_tambien_la_recibe(self):
        # Un «2 GB» del proveedor dice unos 1950 MB.
        self.memoria(1950, 0)
        r = self.orden("instalar.sh", "swap")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("swap de 1024 MB", r.stdout)


DOCKER_RESPALDO = r'''#!/usr/bin/env python3
# El docker de las copias: sus contenedores salen de contenedores.json, y
# apunta lo que se le pide. `exec` vuelca o recibe una base como haría pg o mysql.
import json, os, sys
carpeta = @CARPETA@
args = sys.argv[1:]
with open(os.path.join(carpeta, "docker.log"), "a") as f:
    f.write(" ".join(args) + "\n")
try:
    todos = json.load(open(os.path.join(carpeta, "contenedores.json")))
except OSError:
    todos = []
if args[:2] == ["ps", "-a"]:
    proyecto = args[args.index("--filter") + 1].rsplit("=", 1)[1]
    for c in todos:
        if c["Config"]["Labels"].get("com.docker.compose.project") == proyecto:
            print(c["Id"])
    sys.exit(0)
if args[:1] == ["inspect"]:
    print(json.dumps([c for c in todos if c["Id"] in args[1:]]))
    sys.exit(0)
if args[:2] == ["volume", "inspect"]:
    v = os.path.join(carpeta, "volumenes", args[-1])
    if not os.path.isdir(v):
        sys.stderr.write("no such volume\n"); sys.exit(1)
    print(v); sys.exit(0)
if args[:1] == ["exec"]:
    if args[1] == "-i":
        with open(os.path.join(carpeta, f"restaurado-{args[2]}.sql"), "ab") as f:
            f.write(sys.stdin.buffer.read())
        if os.path.exists(os.path.join(carpeta, "psql-falla")):
            sys.stderr.write('ERROR:  role "postgres" already exists\nERROR:  relation "polizas" does not exist\n')
        else:
            sys.stderr.write('ERROR:  current user cannot be dropped\n')
        sys.exit(0)
    orden = args[-1]
    if "pg_dumpall" in orden or "mysqldump" in orden:
        sys.stdout.write(f"-- volcado de {args[1]}\nINSERT INTO clientes VALUES ('Ana');\n")
    sys.exit(0)
sys.exit(0)
'''


def contenedor(cid, proyecto, servicio, imagen, carpeta, montajes, corriendo=True):
    return {"Id": cid, "Name": f"/{proyecto}-{servicio}-1", "State": {"Running": corriendo},
            "Config": {"Image": imagen, "Labels": {"com.docker.compose.project": proyecto,
                                                  "com.docker.compose.service": servicio,
                                                  "com.docker.compose.project.working_dir": str(carpeta)}},
            "Mounts": montajes}


class TestRespaldo(unittest.TestCase):
    """Las copias de su app, en su servidor (C-0517, 28-nov): la base SQLite
    en caliente, el volcado de Postgres, los demás archivos de sus datos,
    las 14 últimas, restaurar y adoptar la app que montó otro."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="estudio-respaldo-"))
        self.raiz = self.tmp / "srv"
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        (self.bin / "docker").write_text(DOCKER_RESPALDO.replace("@CARPETA@", repr(str(self.tmp))))
        for nombre, cuerpo in {"systemctl": f'echo "systemctl $*" >> {self.tmp}/systemctl.log',
                               "crontab": f'if [ "$1" = -l ]; then cat {self.tmp}/crontab; else cat > {self.tmp}/crontab; fi'}.items():
            (self.bin / nombre).write_text(f"#!/bin/sh\n{cuerpo}\n")
        (self.bin / "rclone").write_text(f"#!/bin/sh\nexec {sys.executable} {Path(__file__).parent / 'rclone_falso.py'} \"$@\"\n")
        for f in self.bin.iterdir():
            f.chmod(0o755)
        self.drive = self.tmp / "drive"
        self.entorno = {"ESTUDIO_RAIZ": str(self.raiz), "PATH": f"{self.bin}:{os.environ['PATH']}",
                        "ESTUDIO_SYSTEMD_DIR": str(self.tmp / "systemd"), "ESTUDIO_ESPERA_BASE": "2",
                        "RCLONE_FALSO_DRIVE": str(self.drive), "RCLONE_FALSO_LOG": str(self.tmp / "rclone.log")}
        # La app «demo» del kit: su ./datos con una SQLite y un PDF subido.
        self.app = self.raiz / "demo" / "app"
        self.datos = self.app / "datos"
        self.datos.mkdir(parents=True)
        self.db = self.datos / "app.db"
        con = sqlite3.connect(self.db)
        con.execute("create table clientes (nombre text)")
        con.execute("insert into clientes values ('Ana'), ('Luis')")
        con.commit()
        con.close()
        (self.datos / "polizas").mkdir()
        (self.datos / "polizas" / "ana.pdf").write_bytes(b"%PDF poliza de Ana")
        self.contenedores([contenedor("c1", "estudio-demo", "web", "estudio-demo-web", self.app,
                                      [{"Type": "bind", "Source": str(self.datos), "Destination": "/datos"},
                                       {"Type": "bind", "Source": "/etc/localtime", "Destination": "/etc/localtime"}])])

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def contenedores(self, lista):
        (self.tmp / "contenedores.json").write_text(json.dumps(lista))

    def respaldo(self, *args):
        return correr([sys.executable, str(SERVIDOR / "respaldo.py"), *args], self.entorno)

    def copias(self, app="demo"):
        return sorted(p.name for p in (self.raiz / app / "respaldos").glob("*.tar.gz"))

    def manifiesto(self, archivo):
        with tarfile.open(archivo) as t:
            return json.load(t.extractfile("respaldo.json")), t.getnames()

    def test_una_copia_lleva_la_base_en_caliente_y_sus_archivos_y_queda_cerrada(self):
        r = self.respaldo("ahora", "demo")
        self.assertEqual(r.returncode, 0, r.stderr)
        [nombre] = self.copias()
        archivo = self.raiz / "demo" / "respaldos" / nombre
        self.assertEqual(stat.S_IMODE(archivo.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(archivo.parent.stat().st_mode), 0o700)
        m, nombres = self.manifiesto(archivo)
        self.assertEqual([s["ruta"] for s in m["sqlite"]], ["app.db"])
        self.assertIn("archivos/0/polizas/ana.pdf", nombres)
        self.assertNotIn("archivos/0/app.db", nombres, "la base va por la copia en caliente, no a pelo")
        with tarfile.open(archivo) as t:
            (self.tmp / "x.db").write_bytes(t.extractfile(m["sqlite"][0]["archivo"]).read())
        self.assertEqual(sqlite3.connect(self.tmp / "x.db").execute("select count(*) from clientes").fetchone()[0], 2)
        e = json.loads(self.respaldo("estado", "demo", "--json").stdout)
        self.assertEqual(e["archivo"], nombre)
        self.assertEqual(e["cuantas"], 1)
        self.assertIsNone(e["fallo"])
        self.assertEqual(e["drive"], "no conectado")

    def test_se_guardan_las_14_ultimas_y_las_de_antes_de_restaurar_aparte(self):
        copias = self.raiz / "demo" / "respaldos"
        copias.mkdir(parents=True)
        for dia in range(1, 17):
            (copias / f"demo-202611{dia:02d}T033000Z-noche.tar.gz").write_bytes(b"x")
        (copias / "demo-20261101T120000Z-antes-de-restaurar.tar.gz").write_bytes(b"x")
        self.assertEqual(self.respaldo("ahora", "demo").returncode, 0)
        nombres = self.copias()
        self.assertEqual(len([n for n in nombres if n.endswith(("-noche.tar.gz", "-a-mano.tar.gz"))]), 14)
        self.assertNotIn("demo-20261101T033000Z-noche.tar.gz", nombres)
        self.assertIn("demo-20261101T120000Z-antes-de-restaurar.tar.gz", nombres)

    def test_restaurar_vuelve_a_poner_la_base_y_antes_guarda_lo_de_ahora(self):
        self.assertEqual(self.respaldo("ahora", "demo").returncode, 0)
        [buena] = self.copias()
        con = sqlite3.connect(self.db)
        con.execute("delete from clientes")
        con.commit()
        con.close()
        (self.datos / "app.db-wal").write_bytes(b"restos")
        (self.datos / "polizas" / "ana.pdf").write_bytes(b"pisado")
        time.sleep(1.1)
        r = self.respaldo("restaurar", "demo", buena)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(sqlite3.connect(self.db).execute("select count(*) from clientes").fetchone()[0], 2)
        self.assertFalse((self.datos / "app.db-wal").exists())
        self.assertEqual((self.datos / "polizas" / "ana.pdf").read_bytes(), b"%PDF poliza de Ana")
        self.assertTrue(any(n.endswith("-antes-de-restaurar.tar.gz") for n in self.copias()))
        log = (self.tmp / "docker.log").read_text()
        self.assertIn("compose -p estudio-demo stop", log)
        self.assertIn("compose -p estudio-demo start", log)
        self.assertNotIn(" down", log)
        self.assertNotIn(" rm", log)
        # Un nombre que no es una copia suya no se toca.
        self.assertNotEqual(self.respaldo("restaurar", "demo", "../../etc/passwd").returncode, 0)

    def test_postgres_va_por_su_volcado_y_sus_archivos_en_vivo_no(self):
        pg = self.tmp / "volumenes" / "estudio-demo_pgdata"
        pg.mkdir(parents=True)
        (pg / "PG_VERSION").write_text("16")
        self.contenedores([
            contenedor("c1", "estudio-demo", "web", "estudio-demo-web", self.app,
                       [{"Type": "bind", "Source": str(self.datos), "Destination": "/datos"}]),
            contenedor("c2", "estudio-demo", "db", "postgres:16-alpine", self.app,
                       [{"Type": "volume", "Name": "estudio-demo_pgdata", "Source": str(pg),
                         "Destination": "/var/lib/postgresql/data"}])])
        self.assertEqual(self.respaldo("ahora", "demo").returncode, 0)
        [nombre] = self.copias()
        archivo = self.raiz / "demo" / "respaldos" / nombre
        m, nombres = self.manifiesto(archivo)
        self.assertEqual(m["bases"], [{"tipo": "postgres", "servicio": "db", "archivo": "bases/db.sql"}])
        self.assertFalse(any("PG_VERSION" in n for n in nombres))
        self.assertIn("pg_dumpall --clean --if-exists", (self.tmp / "docker.log").read_text())
        time.sleep(1.1)
        self.assertEqual(self.respaldo("restaurar", "demo", nombre).returncode, 0)
        self.assertIn("INSERT INTO clientes", (self.tmp / "restaurado-estudio-demo-db-1.sql").read_text())
        # Y la contraseña de su .env de ahora vuelve a mandar (sin salir del contenedor).
        self.assertIn("ALTER ROLE :\"u\" WITH PASSWORD :'pw';", (self.tmp / "restaurado-estudio-demo-db-1.sql").read_text())
        # Con la base parada, no se inventa una copia: falla y lo apunta.
        self.contenedores([contenedor("c2", "estudio-demo", "db", "postgres:16", self.app,
                                      [{"Type": "volume", "Name": "estudio-demo_pgdata", "Source": str(pg),
                                        "Destination": "/var/lib/postgresql/data"}], corriendo=False)])
        r = self.respaldo("ahora", "demo")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("parada", r.stderr)
        self.assertIn("parada", json.loads(self.respaldo("estado", "demo", "--json").stdout)["fallo"])

    def test_adoptar_copia_la_app_que_ya_estaba_la_para_y_sus_datos_pasan_a_la_del_kit(self):
        vieja = self.tmp / "root" / "viajes"
        (vieja / "datos").mkdir(parents=True)
        con = sqlite3.connect(vieja / "datos" / "app.db")
        con.execute("create table clientes (nombre text)")
        con.execute("insert into clientes values ('Ana'), ('Luis'), ('Rosa')")
        con.commit()
        con.close()
        self.contenedores([
            contenedor("c1", "estudio-demo", "web", "estudio-demo-web", self.app,
                       [{"Type": "bind", "Source": str(self.datos), "Destination": "/datos"}]),
            contenedor("v1", "viajes", "web", "viajes-web", vieja,
                       [{"Type": "bind", "Source": str(vieja / "datos"), "Destination": "/datos"}])])
        (self.tmp / "crontab").write_text(f"*/5 * * * * cd {vieja} && git pull && docker compose up -d\n"
                                          "0 4 * * * apt-get update\n")
        r = self.respaldo("adoptar", "demo", "--proyecto", "viajes")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        log = (self.tmp / "docker.log").read_text()
        self.assertIn("compose -p viajes stop", log)
        self.assertNotIn("compose -p viajes down", log)
        cron = (self.tmp / "crontab").read_text()
        self.assertIn(f"# estudio-adoptar: */5 * * * * cd {vieja}", cron)
        self.assertIn("\n0 4 * * * apt-get update", cron)
        self.assertTrue((vieja / "datos" / "app.db").exists(), "lo suyo no se borra")
        [adoptada] = [n for n in self.copias() if n.endswith("-adoptada.tar.gz")]
        time.sleep(1.1)
        r = self.respaldo("restaurar", "demo", adoptada)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(sqlite3.connect(self.db).execute("select count(*) from clientes").fetchone()[0], 3)
        self.assertNotEqual(self.respaldo("adoptar", "demo", "--proyecto", "no-existe").returncode, 0)

    def test_un_archivo_montado_suelto_tambien_entra_y_vuelve(self):
        suelto = self.app / "clientes.db"
        con = sqlite3.connect(suelto)
        con.execute("create table c (n text)")
        con.execute("insert into c values ('Ana')")
        con.commit()
        con.close()
        self.contenedores([contenedor("c1", "estudio-demo", "web", "estudio-demo-web", self.app,
                                      [{"Type": "bind", "Source": str(suelto), "Destination": "/app/clientes.db"}])])
        self.assertEqual(self.respaldo("ahora", "demo").returncode, 0)
        [nombre] = self.copias()
        sqlite3.connect(suelto).execute("delete from c").connection.commit()
        time.sleep(1.1)
        r = self.respaldo("restaurar", "demo", nombre)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(sqlite3.connect(suelto).execute("select count(*) from c").fetchone()[0], 1)

    def test_restaurar_no_sigue_un_enlace_hacia_fuera_de_sus_datos(self):
        self.assertEqual(self.respaldo("ahora", "demo").returncode, 0)
        [nombre] = self.copias()
        fuera = self.tmp / "fuera"
        fuera.mkdir()
        shutil.rmtree(self.datos / "polizas")
        (self.datos / "polizas").symlink_to(fuera)
        time.sleep(1.1)
        r = self.respaldo("restaurar", "demo", nombre)
        self.assertFalse((fuera / "ana.pdf").exists(), "escribió fuera de sus datos por un enlace")
        self.assertIn("compose -p estudio-demo start", (self.tmp / "docker.log").read_text())

    def test_postgres_que_falla_al_restaurar_lo_dice_aunque_psql_salga_con_0(self):
        pg = self.tmp / "volumenes" / "estudio-demo_pgdata"
        pg.mkdir(parents=True)
        self.contenedores([contenedor("c2", "estudio-demo", "db", "postgres:16", self.app,
                                      [{"Type": "volume", "Name": "estudio-demo_pgdata", "Source": str(pg),
                                        "Destination": "/var/lib/postgresql/data"}])])
        self.assertEqual(self.respaldo("ahora", "demo").returncode, 0)
        [nombre] = self.copias()
        (self.tmp / "psql-falla").write_text("")
        time.sleep(1.1)
        r = self.respaldo("restaurar", "demo", nombre)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('relation "polizas" does not exist', r.stderr)
        self.assertNotIn("already exists", r.stderr)

    def test_lo_que_no_es_una_base_no_se_confunde_con_una(self):
        import respaldo
        for imagen in ("postgres:16", "bitnami/postgresql:16", "postgis/postgis:16-3.4", "library/postgres@sha256:ab"):
            self.assertTrue(respaldo.POSTGRES.search(imagen), imagen)
        for imagen in ("mysql:8", "mariadb:11", "mysql/mysql-server:8.0"):
            self.assertTrue(respaldo.MYSQL.search(imagen), imagen)
        for imagen in ("postgrest/postgrest", "prodrigestivill/postgres-backup-local", "prom/mysqld-exporter",
                       "estudio-demo-web"):
            self.assertFalse(respaldo.POSTGRES.search(imagen) or respaldo.MYSQL.search(imagen), imagen)

    def test_mysql_vuelca_sus_bases_y_no_el_esquema_del_sistema(self):
        self.contenedores([contenedor("c2", "estudio-demo", "db", "mysql:8", self.app, [])])
        self.assertEqual(self.respaldo("ahora", "demo").returncode, 0)
        log = (self.tmp / "docker.log").read_text()
        self.assertIn("--databases $dbs", log)
        self.assertIn("mysql|information_schema|performance_schema|sys", log)
        self.assertNotIn("--all-databases", log)

    def test_adoptar_no_se_lleva_una_carpeta_de_casa_ni_para_sin_copiar_todo(self):
        casa = self.tmp / "root"
        casa.mkdir()
        self.contenedores([contenedor("v1", "viajes", "web", "viajes-web", "/root",
                                      [{"Type": "bind", "Source": "/root/datos", "Destination": "/datos"}])])
        r = self.respaldo("adoptar", "demo", "--proyecto", "viajes")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("demasiado general", r.stderr)
        vieja = self.tmp / "opt-viajes"
        (vieja / "datos").mkdir(parents=True)
        otra = self.tmp / "otra-carpeta"
        otra.mkdir()
        self.contenedores([contenedor("v1", "viajes", "web", "viajes-web", vieja,
                                      [{"Type": "bind", "Source": str(vieja / "datos"), "Destination": "/datos"},
                                       {"Type": "bind", "Source": str(otra), "Destination": "/subidas"},
                                       {"Type": "bind", "Source": "/etc/localtime", "Destination": "/etc/localtime"}])])
        r = self.respaldo("adoptar", "demo", "--proyecto", "viajes")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(str(otra), r.stderr)
        self.assertNotIn("stop", (self.tmp / "docker.log").read_text(), "la paró sin poder copiarlo todo")

    def test_adoptar_comenta_sólo_el_cron_de_su_carpeta(self):
        vieja = self.tmp / "app"
        (vieja / "datos").mkdir(parents=True)
        (vieja / "datos" / "x.txt").write_text("x")
        self.contenedores([contenedor("v1", "viajes", "web", "viajes-web", vieja,
                                      [{"Type": "bind", "Source": str(vieja / "datos"), "Destination": "/datos"}])])
        (self.tmp / "crontab").write_text(f"* * * * * cd {vieja} && docker compose up -d\n"
                                          f"* * * * * cd {vieja}2 && docker compose up -d\n")
        r = self.respaldo("adoptar", "demo", "--proyecto", "viajes")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        cron = (self.tmp / "crontab").read_text().splitlines()
        self.assertTrue(cron[0].startswith("# estudio-adoptar:"))
        self.assertFalse(cron[1].startswith("#"), "comentó la de otra carpeta que empieza igual")
        log = (self.tmp / "docker.log").read_text().splitlines()
        # Primero lo que escribe, después la copia, y al final todo.
        self.assertLess(log.index("compose -p viajes stop web"), log.index("compose -p viajes stop"))

    def test_conectar_drive_otra_vez_corta_el_que_se_quedo_esperando(self):
        puerto = puerto_libre()
        entorno = {**os.environ, **self.entorno, "RCLONE_FALSO_PUERTO": str(puerto), "RCLONE_FALSO_ESPERA": "60",
                   "ESTUDIO_ESPERA_DRIVE": "2"}
        primero = subprocess.Popen([sys.executable, str(SERVIDOR / "respaldo.py"), "drive-conectar"], env=entorno,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertTrue(primero.stdout.readline().startswith("URL "))
        # Ella cerró la página: a los 2 s (su plazo) se corta solo y lo dice.
        resto, _ = primero.communicate(timeout=20)
        self.assertIn("FALLO", resto)
        self.assertFalse((self.raiz / "_drive" / "authorize.pid").exists())
        # Y el puerto queda libre para el siguiente.
        segundo = subprocess.Popen([sys.executable, str(SERVIDOR / "respaldo.py"), "drive-conectar"],
                                   env={**entorno, "ESTUDIO_ESPERA_DRIVE": "30"},
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        url = segundo.stdout.readline().strip()[4:]
        import urllib.request
        urllib.request.urlopen(url, timeout=10).read()
        resto, _ = segundo.communicate(timeout=30)
        self.assertEqual(resto.strip(), "LISTO")

    def test_programar_deja_un_temporizador_de_systemd_cada_noche(self):
        r = self.respaldo("programar", "demo", "--utc", "09:30")
        self.assertEqual(r.returncode, 0, r.stderr)
        temporizador = (self.tmp / "systemd" / "estudio-respaldo-demo.timer").read_text()
        self.assertIn("OnCalendar=*-*-* 09:30:00 UTC", temporizador)
        self.assertIn("Persistent=true", temporizador)
        servicio = (self.tmp / "systemd" / "estudio-respaldo-demo.service").read_text()
        self.assertIn(f"{self.raiz}/_kit/respaldo.py ahora demo --motivo noche", servicio)
        self.assertIn("enable --now estudio-respaldo-demo.timer", (self.tmp / "systemctl.log").read_text())
        self.assertEqual(json.loads(self.respaldo("estado", "demo", "--json").stdout)["programada"], "09:30")
        self.assertNotEqual(self.respaldo("programar", "demo", "--utc", "25:00").returncode, 0)

    def test_google_drive_el_token_nace_en_el_servidor_y_no_sale_por_ningun_lado(self):
        puerto = puerto_libre()
        proc = subprocess.Popen([sys.executable, str(SERVIDOR / "respaldo.py"), "drive-conectar"],
                                env={**os.environ, **self.entorno, "RCLONE_FALSO_PUERTO": str(puerto)},
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        primera = proc.stdout.readline().strip()
        self.assertTrue(primera.startswith(f"URL http://127.0.0.1:{puerto}/auth?state="), primera)
        import urllib.request
        urllib.request.urlopen(primera[4:], timeout=10).read()  # su navegador, aprobando
        resto, err = proc.communicate(timeout=30)
        self.assertEqual(proc.returncode, 0, resto + err)
        self.assertEqual(resto.strip(), "LISTO")
        token = "ya29.token-de-prueba-que-no-debe-salir"
        self.assertNotIn(token, primera + resto + err)
        conf = self.raiz / "_drive" / "rclone.conf"
        self.assertEqual(stat.S_IMODE(conf.stat().st_mode), 0o600)
        self.assertIn("scope = drive.file", conf.read_text())
        self.assertIn(token, conf.read_text())
        # Y la copia de la noche sube allí, sin decir el token.
        r = self.respaldo("ahora", "demo", "--motivo", "noche")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Google Drive", r.stdout)
        self.assertEqual([f.name for f in (self.drive / "Estudio" / "demo").iterdir()], self.copias())
        e = json.loads(self.respaldo("estado", "demo", "--json").stdout)
        self.assertEqual((e["drive"], e["drive_ultima"]), ("conectado", "ok"))
        for f in self.tmp.rglob("*"):
            if f.is_file() and f != conf and "rclone_falso" not in f.name:
                self.assertNotIn(token.encode(), f.read_bytes(), f)

    def test_si_drive_falla_la_copia_del_servidor_sigue_y_se_apunta(self):
        conf = self.raiz / "_drive" / "rclone.conf"
        conf.parent.mkdir(parents=True)
        conf.write_text("[estudio-drive]\ntype = drive\ntoken = {\"caducado\": 1}\n")
        r = self.respaldo("ahora", "demo")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.copias()), 1)
        self.assertTrue(json.loads(self.respaldo("estado", "demo", "--json").stdout)["drive_ultima"].startswith("fallo"))


class TestInstalarCaddyDeSuRepositorio(ConRaiz):
    """Ubuntu 22.04 y Debian 12 no traen `caddy` en apt (VPS real de 22.04,
    28-nov: «Unable to locate package caddy», y con él sin sitio ni HTTPS).
    No lo encuentra → añade el repositorio oficial con su llave → lo instala."""

    def setUp(self):
        super().setUp()
        if not Path("/etc/os-release").read_text().count("ID=ubuntu") + \
                Path("/etc/os-release").read_text().count("ID=debian"):
            self.skipTest("instalar.sh sólo arranca en Ubuntu o Debian")
        t = self.tmp
        self.llaves, self.listas, self.caddy_etc = t / "keyrings", t / "sources.list.d", t / "caddy"
        for d in (self.llaves, self.listas, t / "dpkg" / "updates"):
            d.mkdir(parents=True)
        self.apt_log = t / "apt.log"
        falsos = {
            "id": '[ "$1" = "-u" ] && echo 0 || echo root',
            "systemctl": '[ "$1" = is-enabled ] && exit 1; exit 0',
            "ss": "exit 0",
            "fuser": "exit 1",
            "pgrep": "exit 1",
            "dpkg": "exit 0",
            # Como jammy: sin el repositorio de Caddy, no hay candidato.
            "apt-cache": f'[ -f {self.listas}/caddy-stable.list ] && echo "  Candidate: 2.8.4" || echo "  Candidate: (none)"',
            "curl": f'echo "curl $*" >> {self.apt_log}; echo "-----BEGIN PGP PUBLIC KEY BLOCK-----"',
            "gpg": f'echo "gpg $*" >> {self.apt_log}; cat > /dev/null; eval o=\\${{$#}}; echo llave-binaria > "$o"',
            "apt-get": f"""echo "apt-get $*" >> {self.apt_log}
case "$*" in
  *"install -y caddy"*)
    [ -f {self.listas}/caddy-stable.list ] || {{ echo "E: Unable to locate package caddy" >&2; exit 100; }}
    printf '#!/bin/sh\\nexit 0\\n' > {self.bin}/caddy; chmod 755 {self.bin}/caddy
    mkdir -p {self.caddy_etc}; echo ":80 {{}}" > {self.caddy_etc}/Caddyfile ;;
esac
exit 0""",
        }
        for nombre, cuerpo in falsos.items():
            (self.bin / nombre).write_text(f"#!/bin/sh\n{cuerpo}\n")
            (self.bin / nombre).chmod(0o755)
        self.entorno.update(ESTUDIO_DPKG_DIR=str(t / "dpkg"), ESTUDIO_ESPERA_APT="3", ESTUDIO_PAUSA_APT="1",
                            ESTUDIO_CADDY_ETC=str(self.caddy_etc), ESTUDIO_LLAVES_APT=str(self.llaves),
                            ESTUDIO_LISTAS_APT=str(self.listas))

    def test_si_apt_no_trae_caddy_anade_su_repositorio_firmado_y_lo_instala(self):
        r = self.orden("instalar.sh", "caddy")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("añado el oficial de Caddy", r.stdout)
        self.assertIn("Caddy listo", r.stdout)
        llave = self.llaves / "caddy-stable-archive-keyring.gpg"
        self.assertEqual(llave.read_text().strip(), "llave-binaria")
        lista = (self.listas / "caddy-stable.list").read_text()
        self.assertEqual(lista.strip(), f"deb [signed-by={llave}] https://dl.cloudsmith.io/public/caddy/stable/deb/debian "
                                        "any-version main")
        apt = self.apt_log.read_text()
        self.assertIn("curl -fsSL https://dl.cloudsmith.io/public/caddy/stable/gpg.key", apt)
        self.assertIn("gpg --dearmor", apt)
        # El orden: la llave y la lista, apt-get update, y entonces caddy.
        lineas = apt.splitlines()
        update_tras_lista = max(i for i, l in enumerate(lineas) if l.endswith(" update"))
        self.assertLess(next(i for i, l in enumerate(lineas) if l.startswith("gpg")), update_tras_lista)
        self.assertLess(update_tras_lista, next(i for i, l in enumerate(lineas) if l.endswith("install -y caddy")))
        self.assertFalse(list(self.listas.glob("*.estudio")) + list(self.llaves.glob("*.estudio")))
        self.assertTrue((self.raiz / ".del-kit" / "caddy").exists(), "apuntado como del kit")
        self.assertIn("import /etc/caddy/estudio/*.caddy", (self.caddy_etc / "Caddyfile").read_text())

    def test_si_apt_ya_lo_trae_no_anade_ningun_repositorio(self):
        (self.listas / "caddy-stable.list").write_text("de antes\n")  # apt-cache dirá que hay candidato
        r = self.orden("instalar.sh", "caddy")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("añado el oficial", r.stdout)
        self.assertNotIn("curl", self.apt_log.read_text())
        self.assertEqual((self.listas / "caddy-stable.list").read_text(), "de antes\n")


class TestMirarLoQueMontoOtro(ConRaiz):
    """Lo que su Claude de la 0.9 (o ella a mano) pudo dejar en su VPS: otro
    compose, un clon de GitHub, nginx, un cron. `mirar` lo dice y no enseña
    secretos: ni el usuario o token de la URL de un remoto (28-nov)."""

    def test_mirar_dice_el_compose_el_clon_y_el_cron_de_otro_sin_secretos(self):
        t = self.tmp
        (self.bin / "docker").write_text(f"""#!/bin/sh
case "$*" in
  "--version") echo "Docker version 29" ;;
  "compose version"*) echo "v2" ;;
  "compose ls -a --format json") echo '[{{"Name":"viajes","Status":"running(2)","ConfigFiles":"/root/viajes/docker-compose.yml"}},{{"Name":"estudio-otra","Status":"running(1)","ConfigFiles":"/srv/estudio/otra/app/compose.yaml"}}]' ;;
esac
exit 0
""")
        (self.bin / "crontab").write_text("#!/bin/sh\necho '*/5 * * * * cd /root/viajes && git pull && docker compose up -d'\n")
        (self.bin / "crontab").chmod(0o755)
        clon = t / "root" / "viajes"
        clon.mkdir(parents=True)
        correr(["git", "init", "-q", str(clon)])
        correr(["git", "-C", str(clon), "remote", "add", "origin",
                "https://ella:ghp_SECRETO123@github.com/ella/viajes.git"])
        r = correr(["bash", str(SERVIDOR / "mirar.sh")], {**self.entorno, "ESTUDIO_BUSCAR_GIT": str(t / "root")})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("otro-compose:  viajes (running(2)) en /root/viajes", r.stdout)
        self.assertNotIn("estudio-otra", r.stdout)
        self.assertIn(f"otro-git:      {clon} ← github.com/ella/viajes", r.stdout)
        self.assertNotIn("SECRETO", r.stdout)
        self.assertIn("cron-root:     1 línea(s): docker compose git pull", r.stdout)


class TestInstalarRclone(ConRaiz):
    """Ubuntu 22.04 trae rclone 1.53 en apt, y `authorize` con el alcance
    llegó en la 1.56 (revisor, 28-nov): entonces el .deb oficial, comprobado
    contra su SHA256SUMS."""

    def setUp(self):
        super().setUp()
        if not Path("/etc/os-release").read_text().count("ID=ubuntu") + \
                Path("/etc/os-release").read_text().count("ID=debian"):
            self.skipTest("instalar.sh sólo arranca en Ubuntu o Debian")
        if not shutil.which("curl") or not shutil.which("sha256sum"):
            self.skipTest("sin curl o sha256sum")
        t = self.tmp
        (t / "dpkg" / "updates").mkdir(parents=True)
        self.apt_log = t / "apt.log"
        self.web = t / "rclone.org"
        (self.web / "v1.68.2").mkdir(parents=True)
        (self.web / "version.txt").write_text("rclone v1.68.2\n")
        self.deb = self.web / "v1.68.2" / "rclone-v1.68.2-linux-amd64.deb"
        self.deb.write_bytes(b"un deb de mentira")
        falsos = {
            "id": '[ "$1" = "-u" ] && echo 0 || echo root',
            "fuser": "exit 1", "pgrep": "exit 1",
            "dpkg": '[ "$1" = --print-architecture ] && echo amd64; exit 0',
            "apt-get": f"""echo "apt-get $*" >> {self.apt_log}
case "$*" in
  *"install -y rclone"*) printf '#!/bin/sh\\necho "rclone v1.53.3-DEV"\\n' > {self.bin}/rclone; chmod 755 {self.bin}/rclone ;;
  *".deb"*) printf '#!/bin/sh\\necho "rclone v1.68.2"\\n' > {self.bin}/rclone; chmod 755 {self.bin}/rclone ;;
esac
exit 0""",
        }
        for nombre, cuerpo in falsos.items():
            (self.bin / nombre).write_text(f"#!/bin/sh\n{cuerpo}\n")
            (self.bin / nombre).chmod(0o755)
        self.entorno.update(ESTUDIO_DPKG_DIR=str(t / "dpkg"), ESTUDIO_ESPERA_APT="3", ESTUDIO_PAUSA_APT="1",
                            ESTUDIO_RCLONE_URL=f"file://{self.web}")

    def sumas(self, contenido: bytes):
        import hashlib
        (self.web / "v1.68.2" / "SHA256SUMS").write_text(
            f"-----BEGIN PGP SIGNED MESSAGE-----\n{hashlib.sha256(contenido).hexdigest()}  rclone-v1.68.2-linux-amd64.deb\n")

    def test_si_apt_lo_trae_viejo_pone_el_oficial_comprobado(self):
        self.sumas(self.deb.read_bytes())
        r = self.orden("instalar.sh", "rclone")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("es viejo (1.53)", r.stdout)
        self.assertIn("rclone listo (rclone v1.68.2)", r.stdout)
        self.assertIn("rclone-v1.68.2-linux-amd64.deb", self.apt_log.read_text())

    def test_si_no_coincide_con_su_sha256sums_no_lo_instala(self):
        self.sumas(b"otra cosa")
        r = self.orden("instalar.sh", "rclone")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no coincide", r.stderr)
        self.assertNotIn(".deb", self.apt_log.read_text())


class TestEnvFijar(ConRaiz):
    def test_fijar_pone_lo_que_no_es_secreto_y_nunca_pisa_un_valor(self):
        d = self.preparada()
        env = d / "app" / ".env"
        env.write_text("ALLOWED_HOSTS=\nAPI_KEY=suya\n")
        r = self.orden("env.sh", "demo", "fijar", "ALLOWED_HOSTS", "demo.203-0-113-10.sslip.io")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("ALLOWED_HOSTS=demo.203-0-113-10.sslip.io", env.read_text())
        self.assertEqual(stat.S_IMODE(env.stat().st_mode), 0o600)
        r = self.orden("env.sh", "demo", "fijar", "API_KEY", "otra")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("API_KEY=suya", env.read_text())
        self.assertNotIn("suya", r.stdout + r.stderr)
        # El valor de ejemplo que dejó desde-ejemplo sí se cambia: no es de ella.
        (d / "app" / ".env.ejemplo").write_text("SITIO=ejemplo.com\n")
        env.write_text(env.read_text() + "SITIO=ejemplo.com\n")
        r = self.orden("env.sh", "demo", "fijar", "SITIO", "demo.203-0-113-10.sslip.io")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("SITIO=demo.203-0-113-10.sslip.io", env.read_text())
        self.assertNotIn("SITIO=ejemplo.com", env.read_text())
        for malo in ("", "dos\nlineas"):
            self.assertNotEqual(self.orden("env.sh", "demo", "fijar", "NUEVA", malo).returncode, 0, repr(malo))
        self.assertNotIn("NUEVA", env.read_text())


class TestPrepararConstruirQuitar(ConRaiz):
    def test_preparar_deja_repo_gancho_y_un_puerto_propio_que_no_cambia(self):
        d = self.preparada()
        self.assertTrue((d / "repo.git" / "HEAD").exists())
        gancho = (d / "repo.git" / "hooks" / "post-receive")
        self.assertTrue(os.access(gancho, os.X_OK))
        puerto = int((d / "puerto").read_text())
        self.assertTrue(8100 <= puerto <= 8999)
        self.preparada()
        self.assertEqual(int((d / "puerto").read_text()), puerto)
        otra = self.preparada("otra")
        self.assertNotEqual(int((otra / "puerto").read_text()), puerto)

    def test_un_nombre_de_app_raro_no_crea_nada(self):
        for malo in ("../x", "Demo", "-rf", "a b"):
            self.assertNotEqual(self.orden("preparar-app.sh", malo).returncode, 0, malo)
        self.assertFalse(self.raiz.exists() and any(self.raiz.iterdir()))

    def test_sin_su_env_no_se_levanta(self):
        d = self.preparada()
        (d / "app" / "compose.yaml").write_text("services: {}\n")
        (d / "app" / ".env.ejemplo").write_text("SECRET_KEY=\n")
        r = self.orden("construir.sh", "demo")
        self.assertEqual(r.returncode, 2)
        self.assertIn("falta-env", (d / "estado").read_text())
        self.assertFalse(any(" up " in f" {l} " for l in self.docker()))

    def test_construir_revisa_pone_limites_levanta_y_comprueba_que_contesta(self):
        d = self.preparada()
        (d / "app" / "compose.yaml").write_text("services: {}\n")
        (d / "app" / ".env").write_text("X=1\n")
        (d / "app" / ".dockerignore").write_text(".env\ndatos\n")
        app = AppContestando(int((d / "puerto").read_text()))
        try:
            r = self.orden("construir.sh", "demo")
        finally:
            app.parar()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("publicada", (d / "estado").read_text())
        up = [l for l in self.docker() if " up " in f" {l} "][0]
        self.assertIn("-p estudio-demo", up)
        self.assertIn(f"-f {d}/limites.json", up)
        self.assertEqual(json.loads((d / "limites.json").read_text())["services"]["web"]["mem_limit"], "256m")
        self.assertEqual(stat.S_IMODE((d / "app" / ".env").stat().st_mode), 0o600)

    def test_un_compose_peligroso_no_se_levanta(self):
        d = self.preparada()
        (d / "app" / "compose.yaml").write_text("services: {}\n")
        (d / "app" / "config-falsa.json").write_text(json.dumps({"services": {"web": {"privileged": True}}}))
        r = self.orden("construir.sh", "demo")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("privileged", r.stderr)
        self.assertIn("fallo", (d / "estado").read_text())
        self.assertFalse(any(" up " in f" {l} " for l in self.docker()))

    def test_up_levanta_exactamente_lo_que_se_reviso_por_stdin_y_sin_dejarlo_en_un_archivo(self):
        """C-0553 del hub: `up` leía otra vez compose.yaml y .env; si
        cambiaban entre `config` y `up`, se levantaba lo que nadie revisó."""
        d = self.preparada()
        a = d / "app"
        (a / "compose.yaml").write_text("services: {}\n")
        (a / ".env").write_text("X=1\n")
        puerto = (d / "puerto").read_text().strip()
        revisado = {"services": {"web": {"image": "x:1", "environment": {"CLAVE": "valor-secreto-de-prueba"},
                                         "ports": [{"host_ip": "127.0.0.1", "target": 8000, "published": puerto}]}}}
        (a / "config-falsa.json").write_text(json.dumps(revisado))
        stdin_up = self.tmp / "stdin-del-up"
        (self.bin / "docker").write_text(DOCKER_FALSO.replace("@LOG@", repr(str(self.log))).replace(
            'if args[:1] == ["compose"]:',
            'if args[:1] == ["compose"] and "up" in args and "-" in args:\n'
            f'    open({str(stdin_up)!r}, "w").write(sys.stdin.read()); sys.exit(0)\n'
            'if args[:1] == ["compose"]:', 1))
        app = AppContestando(int(puerto))
        try:
            r = self.orden("construir.sh", "demo")
        finally:
            app.parar()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        up = [l for l in self.docker() if " up " in f" {l} "][0]
        self.assertIn("-f - ", up)
        self.assertIn(f"--project-directory {a}", up)
        self.assertIn("--env-file /dev/null", up)
        self.assertIn("-p estudio-demo", up)
        self.assertNotIn("compose.yaml", up)
        self.assertEqual(json.loads(stdin_up.read_text()), revisado)
        # El revisado lleva los valores del .env: no se queda en ningún archivo.
        for f in d.rglob("*"):
            if f.is_file() and f.name != "config-falsa.json":
                self.assertNotIn(b"valor-secreto-de-prueba", f.read_bytes(), f)

    def test_una_app_que_no_contesta_no_se_da_por_publicada(self):
        d = self.preparada()
        (d / "app" / "compose.yaml").write_text("services: {}\n")
        r = self.orden("construir.sh", "demo")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no contesta", r.stderr)
        self.assertIn("fallo", (d / "estado").read_text())

    def test_quitar_para_sin_borrar_su_base_y_borrar_deja_copia(self):
        d = self.preparada()
        (d / "app" / ".env").write_text("X=1\n")
        r = self.orden("quitar-app.sh", "demo")
        self.assertEqual(r.returncode, 0, r.stderr)
        down = [l for l in self.docker() if " down" in l][-1]
        self.assertIn("-p estudio-demo", down)
        self.assertNotIn("--volumes", down)
        self.assertNotIn(" -v", down)
        self.assertTrue((d / "app" / ".env").exists())
        self.assertIn("quitada", (d / "estado").read_text())

        r = self.orden("quitar-app.sh", "demo", "--borrar-datos")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--volumes", [l for l in self.docker() if " down" in l][-1])
        self.assertFalse(d.exists())
        copias = list((self.raiz / "_respaldos").glob("demo-*.tar.gz"))
        self.assertEqual(len(copias), 1)
        self.assertEqual(stat.S_IMODE(copias[0].stat().st_mode), 0o600)

    def test_quitar_una_app_que_no_existe_no_toca_docker(self):
        self.raiz.mkdir()
        self.assertNotEqual(self.orden("quitar-app.sh", "nada").returncode, 0)
        self.assertEqual(self.docker(), [])


# ── C-0549 del hub: una puerta pública decidida por ella ────────────────────
#
# El caso real: la app «tesla» necesita su servicio «telemetria» (un receptor
# con mTLS terminado en el propio servicio, que no puede ir detrás de Caddy)
# en 0.0.0.0:<N>/tcp. Lo decide ELLA con la tarjeta «confirmar»; el compose y
# Claude no pueden darse la puerta.

DOCKER_PUERTAS = r'''#!/usr/bin/env python3
# Un docker que apunta lo que se le pide y tiene dos contenedores de
# «telemetria» de estudio-tesla, y otro de «web» que no se toca.
import os, sys
args = sys.argv[1:]
with open(@LOG@, "a") as f:
    f.write(" ".join(args) + "\n")
if args[:1] == ["--version"]:
    print("Docker version 0-falso"); sys.exit(0)
if args[:1] == ["ps"]:
    if "label=com.docker.compose.project=estudio-tesla" in args and "label=com.docker.compose.service=telemetria" in args:
        print("aaaaaaaaaaaa\nbbbbbbbbbbbb")
    if "label=com.docker.compose.project=estudio-tesla" in args and any(a.startswith("publish=") for a in args):
        print("bbbbbbbbbbbb\ncccccccccccc")
    sys.exit(0)
if args[:1] == ["stop"] and os.environ.get("DOCKER_STOP_FALLA"):
    sys.exit(1)
if args[:2] == ["compose", "version"]:
    print("v0-falso")
sys.exit(0)
'''


def telemetria(carpeta: str, puerto: int, **cambios) -> dict:
    """El servicio público tal como lo pide la skill: imagen fijada, sin
    root, sólo lectura, sin permisos y los certificados en solo lectura."""
    s = {"image": "tesla/fleet-telemetry:v0.7.0", "user": "1000:1000", "read_only": True, "cap_drop": ["ALL"],
         "ports": [{"mode": "ingress", "host_ip": "", "target": 4443, "published": str(puerto), "protocol": "tcp"}],
         "volumes": [{"type": "bind", "source": f"{carpeta}/certs", "target": "/certs", "read_only": True}]}
    s.update(cambios)
    return s


class TestPuertaPublicaEnElCompose(unittest.TestCase):
    CARPETA = "/srv/estudio/tesla/app"

    def config(self, publico=None, **otros):
        web = {"build": {"context": self.CARPETA},
               "ports": [{"host_ip": "127.0.0.1", "target": 8000, "published": "8100"}]}
        servicios = {"web": web, "telemetria": publico or telemetria(self.CARPETA, 4443)}
        servicios.update(otros)
        return {"services": servicios}

    def errores(self, config, publico=("telemetria", 4443)):
        return revisar_compose.revisar(config, self.CARPETA, 8100, None, publico)

    def test_el_servicio_publico_que_cumple_todo_pasa_y_se_le_imponen_sus_limites(self):
        self.assertEqual(self.errores(self.config()), [])
        # También con el digest, que es lo que se recomienda.
        fijada = telemetria(self.CARPETA, 4443, image="tesla/fleet-telemetry@sha256:" + "a" * 64)
        self.assertEqual(self.errores(self.config(fijada)), [])
        lim = revisar_compose.limites(self.config(), "tesla", "256m", "0.5", None, ("telemetria", 4443))
        t = lim["services"]["telemetria"]
        self.assertEqual((t["mem_limit"], t["cpus"], t["pids_limit"]), ("128m", 0.25, 64))
        self.assertIs(t["read_only"], True)
        self.assertEqual(t["cap_drop"], ["ALL"])
        self.assertEqual(t["security_opt"], ["no-new-privileges:true"])
        self.assertEqual(lim["services"]["web"]["mem_limit"], "256m")
        self.assertNotIn("read_only", lim["services"]["web"])

    def test_sin_su_puerta_decidida_un_puerto_a_internet_sigue_sin_pasar(self):
        self.assertTrue(any("internet" in e for e in self.errores(self.config(), publico=None)))
        # Decidida para otro servicio o para otro puerto, tampoco.
        self.assertTrue(self.errores(self.config(), publico=("otro", 4443)))
        self.assertTrue(self.errores(self.config(), publico=("telemetria", 4444)))

    def test_cada_condicion_dura_que_falta_la_frena(self):
        c = self.CARPETA
        puerto = lambda **p: [{"mode": "ingress", "host_ip": "", "target": 4443, "published": "4443", "protocol": "tcp", **p}]  # noqa: E731
        casos = {
            "sin read_only": {"read_only": False},
            "sin cap_drop": {"cap_drop": None},
            "cap_drop sin ALL": {"cap_drop": ["NET_RAW"]},
            "sin user": {"user": None},
            "user root": {"user": "0:0"},
            "user root sin grupo": {"user": "0"},
            "user por nombre": {"user": "telemetria"},
            "construida": {"build": {"context": c}},
            "latest": {"image": "tesla/fleet-telemetry:latest"},
            "sin etiqueta": {"image": "tesla/fleet-telemetry"},
            "sin imagen": {"image": None},
            "montaje escribible": {"volumes": [{"type": "bind", "source": f"{c}/certs", "target": "/certs"}]},
            "volumen escribible": {"volumes": [{"type": "volume", "source": "datos", "target": "/datos", "read_only": False}]},
            "dos puertos": {"ports": puerto() + puerto(published="4444")},
            "otro puerto": {"ports": puerto(published="4444")},
            "un rango": {"ports": puerto(published="4443-4444")},
            "udp": {"ports": puerto(protocol="udp")},
            "una ip concreta": {"ports": puerto(host_ip="203.0.113.7")},
            "privileged": {"privileged": True},
            "cap_add": {"cap_add": ["NET_ADMIN"]},
        }
        for nombre, cambios in casos.items():
            with self.subTest(nombre):
                self.assertTrue(self.errores(self.config(telemetria(c, 4443, **cambios))), nombre)
        # Sólo en 0.0.0.0, en :: o sin decir (que es lo mismo): todas valen.
        for ip in ("", "0.0.0.0", "::"):
            self.assertEqual(self.errores(self.config(telemetria(c, 4443, ports=puerto(host_ip=ip)))), [], ip)

    def test_ningun_otro_servicio_publica_su_puerto_ni_se_mete_en_su_red(self):
        abre = {"image": "x:1", "ports": [{"host_ip": "127.0.0.1", "target": 1, "published": "4443"}]}
        self.assertTrue(any("4443" in e for e in self.errores(self.config(otro=abre))))
        for clave in ("network_mode", "pid", "ipc"):
            with self.subTest(clave):
                colado = {"image": "x:1", clave: "service:telemetria"}
                self.assertTrue(self.errores(self.config(otro=colado)), clave)
        # Compartir la de otro servicio que no es el público sigue como antes.
        self.assertEqual(self.errores(self.config(otro={"image": "x:1", "network_mode": "service:web"})), [])

    def test_el_archivo_de_la_puerta_falla_cerrado(self):
        with tempfile.TemporaryDirectory() as t:
            ruta = Path(t) / "puertos-publicos"
            ruta.write_text("telemetria 4443/tcp\n")
            ruta.chmod(0o600)
            self.assertEqual(revisar_compose.leer_publicos(str(ruta)), ("telemetria", 4443))
            ruta.chmod(0o644)   # que lo lean no es problema; que lo escriban, sí
            self.assertEqual(revisar_compose.leer_publicos(str(ruta)), ("telemetria", 4443))
            malos = {"dos líneas": "telemetria 4443/tcp\nweb 4444/tcp\n", "udp": "telemetria 4443/udp\n",
                     "sin protocolo": "telemetria 4443\n", "reservado": "telemetria 443/tcp\n",
                     "de las apps": "telemetria 8100/tcp\n", "nombre raro": "Tele 4443/tcp\n",
                     "vacío": "", "espacios de más": "telemetria  4443/tcp\n"}
            for nombre, contenido in malos.items():
                with self.subTest(nombre):
                    ruta.write_text(contenido)
                    with self.assertRaises(ValueError):
                        revisar_compose.leer_publicos(str(ruta))
            ruta.write_text("telemetria 4443/tcp\n")
            for modo in (0o620, 0o602, 0o666):
                with self.subTest(oct(modo)):
                    ruta.chmod(modo)
                    with self.assertRaises(ValueError):
                        revisar_compose.leer_publicos(str(ruta))
            ruta.chmod(0o600)
            with unittest.mock.patch.object(revisar_compose.os, "geteuid", return_value=os.geteuid() + 1):
                with self.assertRaises(ValueError):
                    revisar_compose.leer_publicos(str(ruta))
            enlace = Path(t) / "enlace"
            enlace.symlink_to(ruta)
            with self.assertRaises(ValueError):
                revisar_compose.leer_publicos(str(enlace))
            with self.assertRaises(ValueError):
                revisar_compose.leer_publicos(t)


    def test_el_servicio_publico_no_comparte_el_espacio_de_nadie(self):
        """Lo vio el revisor de la 0.19: `pid: "service:web"` pasaba y veía
        el /proc de web, con su .env. En el público esas claves faltan."""
        for clave in ("network_mode", "pid", "ipc", "uts", "userns_mode", "cgroup"):
            for valor in ("service:web", "private", "bridge", "none"):
                with self.subTest(f"{clave}: {valor}"):
                    malo = telemetria(self.CARPETA, 4443, **{clave: valor})
                    self.assertTrue(any(clave in e for e in self.errores(self.config(malo))))

    def test_el_servicio_publico_no_entra_en_redes_de_fuera_ni_en_el_grupo_root(self):
        c = self.config()
        c["networks"] = {"default": {"name": "estudio-tesla_default"}, "web": {"external": True, "name": "web"}}
        c["services"]["telemetria"]["networks"] = {"default": None, "web": None}
        self.assertTrue(revisar_compose.revisar(c, self.CARPETA, 8100, "web", ("telemetria", 4443), app="tesla"))
        c["services"]["telemetria"]["networks"] = {"default": None}
        self.assertEqual(revisar_compose.revisar(c, self.CARPETA, 8100, "web", ("telemetria", 4443), app="tesla"), [])
        for cambios in ({"user": "1000:0"}, {"user": "1000:00"}, {"group_add": [0]}, {"group_add": ["root"]},
                        {"group_add": ["0"]}):
            with self.subTest(cambios):
                self.assertTrue(self.errores(self.config(telemetria(self.CARPETA, 4443, **cambios))))
        self.assertEqual(self.errores(self.config(telemetria(self.CARPETA, 4443, user="1000:1000",
                                                             group_add=["1001"]))), [])

class TestPuertas(ConRaiz):
    """`puertos.sh`, como root en su servidor: una línea por app, sin ufw."""

    def setUp(self):
        super().setUp()
        (self.bin / "docker").write_text(DOCKER_PUERTAS.replace("@LOG@", repr(str(self.log))))
        self.ufw_log = self.tmp / "ufw.log"
        (self.bin / "ufw").write_text(f'#!/bin/sh\necho "$*" >> {self.ufw_log}\nexit 0\n')
        (self.bin / "ufw").chmod(0o755)
        self.n = puerto_libre()
        while 8100 <= self.n <= 8999:
            self.n = puerto_libre()
        # El /etc/passwd del «servidor»: sin usuarios, así el uid de quien
        # corre las pruebas (el único al que se puede dar un archivo sin
        # root) no es de un usuario de verdad.
        (self.tmp / "passwd").write_text("")
        self.entorno["ESTUDIO_PASSWD"] = str(self.tmp / "passwd")

    def puerta(self, *args):
        return self.orden("puertos.sh", *args)

    def test_abrir_deja_una_sola_linea_suya_en_600_y_no_toca_ufw(self):
        d = self.preparada("tesla")
        self.assertIn("ninguna", self.puerta("tesla", "lista").stdout)
        r = self.puerta("tesla", "abrir", "telemetria", str(self.n))
        self.assertEqual(r.returncode, 0, r.stderr)
        archivo = d / "puertos-publicos"
        self.assertEqual(archivo.read_text(), f"telemetria {self.n}/tcp\n")
        st = archivo.lstat()
        self.assertEqual(stat.S_IMODE(st.st_mode), 0o600)
        self.assertEqual(st.st_uid, os.geteuid())
        self.assertIn(f"telemetria {self.n}/tcp", self.puerta("tesla", "lista").stdout)
        # Docker publica por encima del cortafuegos: una regla de ufw abriría
        # el puerto a todo el servidor, y borrarla pisaría una del admin.
        self.assertFalse(self.ufw_log.exists(), self.ufw_log.read_text() if self.ufw_log.exists() else "")
        # La misma otra vez no cambia nada; otra con una puesta, no.
        self.assertEqual(self.puerta("tesla", "abrir", "telemetria", str(self.n)).returncode, 0)
        r = self.puerta("tesla", "abrir", "otro", str(self.n + 1))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ciérrala antes", r.stderr)
        self.assertEqual(archivo.read_text(), f"telemetria {self.n}/tcp\n")

    def test_un_servicio_o_un_puerto_que_no_toca_no_se_abre(self):
        d = self.preparada("tesla")
        for servicio, puerto in (("telemetria", "80"), ("telemetria", "1023"), ("telemetria", "8100"),
                                 ("telemetria", "8999"), ("telemetria", "65536"), ("telemetria", "4443x"),
                                 ("Telemetria", "4443"), ("../x", "4443"), ("-x", "4443"), ("", "4443")):
            with self.subTest(f"{servicio} {puerto}"):
                self.assertNotEqual(self.puerta("tesla", "abrir", servicio, puerto).returncode, 0)
                self.assertFalse((d / "puertos-publicos").exists())
        self.assertNotEqual(self.puerta("no-esta", "abrir", "telemetria", str(self.n)).returncode, 0)

    def test_un_puerto_ocupado_o_de_otra_app_no_se_abre(self):
        self.preparada("tesla")
        otra = self.preparada("otra")
        (otra / "puertos-publicos").write_text(f"receptor {self.n}/tcp\n")
        r = self.puerta("tesla", "abrir", "telemetria", str(self.n))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("otra", r.stderr)
        if not shutil.which("ss"):
            self.skipTest("sin ss no se mira quién escucha")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            ocupado = s.getsockname()[1]
            r = self.puerta("tesla", "abrir", "telemetria", str(ocupado))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ocupado", r.stderr)

    def test_cerrar_quita_la_linea_y_para_sus_contenedores_por_etiqueta_y_de_uno_en_uno(self):
        d = self.preparada("tesla")
        self.puerta("tesla", "abrir", "telemetria", str(self.n))
        r = self.puerta("tesla", "cerrar", "telemetria", str(self.n))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((d / "puertos-publicos").exists())
        ordenes = self.docker()
        ps = [l for l in ordenes if l.startswith("ps")]
        self.assertEqual(ps, ["ps -aq --filter label=com.docker.compose.project=estudio-tesla "
                              "--filter label=com.docker.compose.service=telemetria",
                              f"ps -q --filter label=com.docker.compose.project=estudio-tesla --filter publish={self.n}"])
        # Los de ese servicio y cualquiera suyo que publique ese puerto, cada uno una vez.
        self.assertEqual([l for l in ordenes if l.startswith(("stop", "rm"))],
                         ["stop aaaaaaaaaaaa", "rm aaaaaaaaaaaa", "stop bbbbbbbbbbbb", "rm bbbbbbbbbbbb",
                          "stop cccccccccccc", "rm cccccccccccc"])
        self.assertFalse(any("compose" in l and " down" in l for l in ordenes))
        self.assertFalse(self.ufw_log.exists())

    def test_cerrar_sin_su_linea_para_igual_lo_suyo_que_publique_ese_puerto(self):
        d = self.preparada("tesla")
        r = self.puerta("tesla", "cerrar", "telemetria", str(self.n))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"publish={self.n}", " ".join(self.docker()))
        self.assertEqual([l for l in self.docker() if l.startswith("stop")], ["stop bbbbbbbbbbbb", "stop cccccccccccc"])
        # Con otra línea, ésa sigue apuntada y su servicio no se toca.
        (d / "puertos-publicos").write_text(f"receptor {self.n + 1}/tcp\n")
        self.log.unlink()
        r = self.puerta("tesla", "cerrar", "telemetria", str(self.n))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((d / "puertos-publicos").read_text(), f"receptor {self.n + 1}/tcp\n")
        self.assertFalse(any("service=" in l for l in self.docker()))
        # La puerta es su puerto: con el nombre equivocado, se cierra la del N y
        # se paran los de SU servicio, no los del nombre que se dio.
        (d / "puertos-publicos").write_text(f"telemetria {self.n}/tcp\n")
        r = self.puerta("tesla", "cerrar", "web", str(self.n))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((d / "puertos-publicos").exists())
        self.assertIn("service=telemetria", " ".join(self.docker()))
        self.assertNotIn("service=web", " ".join(self.docker()))

    def test_cerrar_no_borra_su_linea_si_no_pudo_parar_o_si_sigue_escuchando(self):
        d = self.preparada("tesla")
        self.puerta("tesla", "abrir", "telemetria", str(self.n))
        self.entorno["DOCKER_STOP_FALLA"] = "1"
        r = self.puerta("tesla", "cerrar", "telemetria", str(self.n))
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue((d / "puertos-publicos").exists())
        del self.entorno["DOCKER_STOP_FALLA"]
        if not shutil.which("ss"):
            self.skipTest("sin ss no se mide")
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("0.0.0.0", self.n))
            s.listen()
            r = self.puerta("tesla", "cerrar", "telemetria", str(self.n))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("sigue", r.stderr)
        self.assertTrue((d / "puertos-publicos").exists())

    def test_el_certificado_se_hace_alli_y_solo_sale_el_de_la_ca(self):
        if not shutil.which("openssl"):
            self.skipTest("hace falta openssl")
        d = self.preparada("tesla")
        uid = str(os.getuid())
        r = self.puerta("tesla", "certificado", "--dominio", "telemetria.ejemplo.com", "--uid", uid)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("-----BEGIN CERTIFICATE-----", r.stdout)
        self.assertNotIn("PRIVATE", r.stdout + r.stderr)
        # Fuera de app/: ni en el contexto del build ni en el checkout. Y la
        # orden dice la línea exacta para el compose.
        self.assertFalse((d / "app" / "certs").exists())
        self.assertIn(f"{d}/certs:/certs:ro", r.stdout)
        certs = d / "certs"
        self.assertEqual(sorted(p.name for p in certs.iterdir()), ["ca.crt", "servidor.crt", "servidor.key"])
        llave = certs / "servidor.key"
        # De quien la hace (root en el servidor), con el grupo del servicio
        # público: él la lee y no la puede cambiar; los demás ni entran.
        for ruta, modo in ((llave, 0o640), (certs, 0o750)):
            self.assertEqual(stat.S_IMODE(ruta.stat().st_mode), modo)
            self.assertEqual(ruta.stat().st_uid, os.geteuid())
            self.assertEqual(ruta.stat().st_gid, int(uid))
        # La llave de la CA no va donde monta el contenedor, ni la ve nadie más.
        ca = d / "ca" / "ca.key"
        self.assertEqual(stat.S_IMODE(ca.stat().st_mode), 0o600)
        # Lo que sale es la CA que firmó el del servidor, para ese dominio.
        self.assertEqual(r.stdout[r.stdout.index("-----BEGIN"):].strip(), (certs / "ca.crt").read_text().strip())
        v = correr(["openssl", "verify", "-CAfile", str(certs / "ca.crt"), str(certs / "servidor.crt")])
        self.assertEqual(v.returncode, 0, v.stdout + v.stderr)
        texto = correr(["openssl", "x509", "-in", str(certs / "servidor.crt"), "-noout", "-text"]).stdout
        self.assertIn("DNS:telemetria.ejemplo.com", texto)
        # Otra vez: no se pisan.
        antes_ = llave.read_bytes()
        r = self.puerta("tesla", "certificado", "--dominio", "otro.ejemplo.com", "--uid", uid)
        self.assertEqual(llave.read_bytes(), antes_)
        self.assertNotIn("PRIVATE", r.stdout + r.stderr)
        for args in (("--dominio", "no es dominio", "--uid", uid), ("--dominio", "x.com", "--uid", "0"),
                     ("--dominio", "x.com", "--uid", "abc"), ("--dominio", "x.com")):
            with self.subTest(args):
                self.assertEqual(self.puerta("tesla", "certificado", *args).returncode, 2)

    def test_el_publico_no_puede_ser_web(self):
        self.preparada("tesla")
        r = self.puerta("tesla", "abrir", "web", str(self.n))
        self.assertEqual(r.returncode, 2)
        self.assertIn("web", r.stderr)

    def test_el_certificado_no_sigue_enlaces_ni_se_da_a_un_usuario_de_verdad(self):
        if not shutil.which("openssl"):
            self.skipTest("hace falta openssl")
        d = self.preparada("tesla")
        uid = str(os.getuid())
        fuera = self.tmp / "de-root"
        fuera.write_text("no tocar\n")
        # Un enlace en cualquiera de sus archivos o carpetas: nada se escribe ni se lee.
        for ruta in (d / "certs" / "ca.crt", d / "certs" / "servidor.key", d / "ca" / "ca.key",
                     d / "certs", d / "ca"):
            with self.subTest(str(ruta.relative_to(d))):
                shutil.rmtree(d / "certs", ignore_errors=True); shutil.rmtree(d / "ca", ignore_errors=True)
                for x in (d / "certs", d / "ca"):
                    if x.is_symlink():
                        x.unlink()
                ruta.parent.mkdir(parents=True, exist_ok=True)
                ruta.symlink_to(fuera)
                r = self.puerta("tesla", "certificado", "--dominio", "t.ejemplo.com", "--uid", uid)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("enlace", r.stderr)
                self.assertNotIn("no tocar", r.stdout)
                self.assertEqual(fuera.read_text(), "no tocar\n")
                ruta.unlink()
        shutil.rmtree(d / "certs", ignore_errors=True); shutil.rmtree(d / "ca", ignore_errors=True)
        # Un uid de un usuario de verdad del servidor, no; fuera de 1000-65534, tampoco.
        self.entorno["ESTUDIO_PASSWD"] = str(self.tmp / "passwd")
        (self.tmp / "passwd").write_text(f"ubuntu:x:{uid}:{uid}::/home/ubuntu:/bin/bash\n")
        r = self.puerta("tesla", "certificado", "--dominio", "t.ejemplo.com", "--uid", uid)
        self.assertEqual(r.returncode, 2)
        self.assertIn("ubuntu", r.stderr)
        for malo in ("999", "65535", "0"):
            self.assertEqual(self.puerta("tesla", "certificado", "--dominio", "t.ejemplo.com", "--uid", malo).returncode, 2)
        # Si no se puede dar la llave a ese uid, no se deja nada escrito.
        (self.tmp / "passwd").write_text("")
        otro = "64999" if os.getuid() != 64999 else "64998"
        r = self.puerta("tesla", "certificado", "--dominio", "t.ejemplo.com", "--uid", otro)
        if os.geteuid() != 0:
            self.assertNotEqual(r.returncode, 0)
            self.assertFalse((d / "certs" / "servidor.key").exists())
            self.assertFalse((d / "ca" / "ca.key").exists())

    def test_una_opcion_sin_valor_no_se_queda_girando(self):
        self.preparada("tesla")
        for args in (("--dominio",), ("--dominio", "t.ejemplo.com", "--uid")):
            with self.subTest(args):
                r = subprocess.run(["bash", str(SERVIDOR / "puertos.sh"), "tesla", "certificado", *args],
                                   capture_output=True, text=True, timeout=10, env={**os.environ, **self.entorno})
                self.assertEqual(r.returncode, 2)

    def push(self, d, archivos: dict, enlaces: dict | None = None):
        local = self.tmp / "local"
        if not local.exists():
            correr(["git", "init", "-q", "-b", "main", str(local)])
        for nombre, texto in archivos.items():
            (local / nombre).parent.mkdir(parents=True, exist_ok=True)
            (local / nombre).write_text(texto)
        for nombre, destino in (enlaces or {}).items():
            (local / nombre).symlink_to(destino)
        e = {"GIT_AUTHOR_NAME": "p", "GIT_AUTHOR_EMAIL": "p@x", "GIT_COMMITTER_NAME": "p", "GIT_COMMITTER_EMAIL": "p@x",
             **self.entorno}
        correr(["git", "-C", str(local), "add", "-A"], e)
        correr(["git", "-C", str(local), "commit", "-q", "-m", "x"], e)
        return correr(["git", "-C", str(local), "push", str(d / "repo.git"), "HEAD:main"], e)

    def test_un_push_con_un_enlace_o_con_certs_o_datos_no_llega_a_app(self):
        d = self.preparada("tesla")
        r = self.push(d, {"LEEME.md": "uno\n"})
        bueno = correr(["git", "--git-dir", str(d / "repo.git"), "rev-parse", "main"]).stdout.strip()
        self.assertTrue((d / "app" / "LEEME.md").exists())
        (d / "app" / "datos").mkdir()
        (d / "app" / "datos" / "base.db").write_text("suya\n")
        for nombre, (archivos, enlaces) in {"un enlace": ({}, {"atajo": str(d)}),
                                            "un enlace dentro": ({}, {"sub/atajo": "../LEEME.md"}),
                                            "certs": ({"certs/servidor.key": "del repo\n"}, {}),
                                            "datos": ({"datos": "un archivo\n"}, {})}.items():
            with self.subTest(nombre):
                if nombre == "un enlace dentro":
                    (self.tmp / "local" / "sub").mkdir(exist_ok=True)
                r = self.push(d, archivos, enlaces)
                self.assertIn("no se publica", r.stdout + r.stderr)
                # Rechazado ANTES del checkout: app/ sigue como estaba y main vuelve atrás.
                self.assertFalse((d / "app" / "atajo").exists() or (d / "app" / "atajo").is_symlink())
                self.assertFalse((d / "app" / "sub").exists())
                self.assertFalse((d / "app" / "certs" / "servidor.key").exists())
                self.assertEqual((d / "app" / "datos" / "base.db").read_text(), "suya\n")
                self.assertEqual(correr(["git", "--git-dir", str(d / "repo.git"), "rev-parse", "main"]).stdout.strip(), bueno)
                # Lo quita del todo antes de la siguiente.
                correr(["git", "-C", str(self.tmp / "local"), "reset", "-q", "--hard", bueno])

    def test_el_push_con_un_enlace_lo_rechaza_git_y_main_ni_se_mueve(self):
        d = self.preparada("tesla")
        self.assertTrue(os.access(d / "repo.git" / "hooks" / "pre-receive", os.X_OK))
        self.push(d, {"LEEME.md": "uno\n"})
        bueno = correr(["git", "--git-dir", str(d / "repo.git"), "rev-parse", "main"]).stdout.strip()
        for nombre, (archivos, enlaces) in {"enlace": ({}, {"atajo": str(d)}), "datos": ({"datos/x": "y\n"}, {}),
                                            ".env": ({".env": "COMPOSE_PROFILES=p\n"}, {}),
                                            "certs": ({"certs/servidor.key": "z\n"}, {})}.items():
            with self.subTest(nombre):
                r = self.push(d, archivos, enlaces)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("[remote rejected]", r.stderr)
                self.assertNotIn("construyendo", r.stdout + r.stderr)
                self.assertEqual(correr(["git", "--git-dir", str(d / "repo.git"), "rev-parse", "main"]).stdout.strip(), bueno)
                correr(["git", "-C", str(self.tmp / "local"), "reset", "-q", "--hard", bueno])
        # Sin el pre-receive (una app de antes que aún no publicó), el
        # post-receive sigue siendo la segunda red: no llega a app/.
        (d / "repo.git" / "hooks" / "pre-receive").unlink()
        r = self.push(d, {}, {"atajo": str(d)})
        self.assertIn("no se publica", r.stdout + r.stderr)
        self.assertFalse((d / "app" / "atajo").is_symlink())
        self.assertEqual(correr(["git", "--git-dir", str(d / "repo.git"), "rev-parse", "main"]).stdout.strip(), bueno)

    def test_un_cerrojo_por_app_y_nada_corre_a_la_vez(self):
        import fcntl
        d = self.preparada("tesla")
        (d / "app" / "compose.yaml").write_text("services: {}\n")
        ordenes = {"abrir": ["puertos.sh", "tesla", "abrir", "telemetria", str(self.n)],
                   "certificado": ["puertos.sh", "tesla", "certificado", "--dominio", "t.ejemplo.com", "--uid", str(os.getuid())],
                   "construir": ["construir.sh", "tesla"], "env": ["env.sh", "tesla", "claves"],
                   "sitio": ["sitio.sh", "tesla", "t.ejemplo.com"], "quitar": ["quitar-app.sh", "tesla"]}
        for nombre, orden in ordenes.items():
            with self.subTest(nombre):
                with open(d / ".cerrojo", "a") as cerrojo:
                    fcntl.flock(cerrojo, fcntl.LOCK_EX)
                    p = subprocess.Popen(["bash", str(SERVIDOR / orden[0]), *orden[1:]], env={**os.environ, **self.entorno},
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
                    time.sleep(1.5)
                    self.assertIsNone(p.poll(), f"{nombre} no esperó al cerrojo")
                p.communicate(timeout=60)
        # Y el gancho, que hace checkout y construir dentro del mismo cerrojo.
        with open(d / ".cerrojo", "a") as cerrojo:
            fcntl.flock(cerrojo, fcntl.LOCK_EX)
            p = subprocess.Popen(["bash", str(SERVIDOR / "post-receive"), "tesla"], env={**os.environ, **self.entorno},
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            p.stdin.write(b"0000000000000000000000000000000000000000 1111111111111111111111111111111111111111 refs/heads/main\n")
            p.stdin.close()
            time.sleep(1.5)
            self.assertIsNone(p.poll(), "el gancho no esperó al cerrojo")
        p.wait(timeout=60)
        p.stdout.close(); p.stderr.close()

    def test_publicar_no_borra_los_certificados_y_no_deja_subirlos(self):
        if not shutil.which("openssl"):
            self.skipTest("hace falta openssl")
        d = self.preparada("tesla")
        self.puerta("tesla", "certificado", "--dominio", "telemetria.ejemplo.com", "--uid", str(os.getuid()))
        llave = (d / "certs" / "servidor.key").read_bytes()
        local = self.tmp / "local"
        git = lambda *a: correr(["git", "-C", str(local), *a], {"GIT_AUTHOR_NAME": "p", "GIT_AUTHOR_EMAIL": "p@x",  # noqa: E731
                                                                "GIT_COMMITTER_NAME": "p", "GIT_COMMITTER_EMAIL": "p@x",
                                                                **self.entorno})
        correr(["git", "init", "-q", "-b", "main", str(local)])
        (local / "LEEME.md").write_text("hola\n")
        git("add", "-A"); git("commit", "-q", "-m", "uno")
        git("push", "-q", str(d / "repo.git"), "HEAD:main")
        self.assertTrue((d / "app" / "LEEME.md").exists())
        self.assertEqual((d / "certs" / "servidor.key").read_bytes(), llave)
        (local / "certs").mkdir()
        (local / "certs" / "servidor.key").write_text("una del repo\n")
        git("add", "-A"); git("commit", "-q", "-m", "con llave")
        r = git("push", str(d / "repo.git"), "HEAD:main")
        self.assertIn("certificados", r.stdout + r.stderr)
        self.assertEqual((d / "certs" / "servidor.key").read_bytes(), llave)

    def test_quitar_la_app_cierra_su_puerta_y_mirar_la_ensena(self):
        d = self.preparada("tesla")
        self.puerta("tesla", "abrir", "telemetria", str(self.n))
        r = correr(["bash", str(SERVIDOR / "mirar.sh")], {**self.entorno, "ESTUDIO_BUSCAR_GIT": str(self.tmp / "nada")})
        self.assertIn(f"puerta-publica: tesla: telemetria {self.n}/tcp", r.stdout)
        r = self.orden("quitar-app.sh", "tesla")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((d / "puertos-publicos").exists())


class TestConstruirConPuerta(ConRaiz):
    def compose(self, d: Path, *, publico: dict | None = None, web_extra: dict | None = None) -> None:
        a = d / "app"
        (a / "compose.yaml").write_text("services: {}\n")
        web = {"build": {"context": str(a)},
               "ports": [{"host_ip": "127.0.0.1", "target": 8000, "published": (d / "puerto").read_text().strip()}]}
        web.update(web_extra or {})
        servicios = {"web": web}
        if publico:
            servicios["telemetria"] = publico
        (a / "config-falsa.json").write_text(json.dumps({"services": servicios}))

    def construir(self, d: Path):
        app = AppContestando(int((d / "puerto").read_text()))
        try:
            return self.orden("construir.sh", d.name)
        finally:
            app.parar()

    def test_un_montaje_fuera_de_app_ya_no_se_levanta_aunque_quede_en_su_carpeta(self):
        """Su carpeta del servidor guarda el repositorio, el puerto y la
        puerta pública: montarla dejaba al contenedor cambiarlos."""
        d = self.preparada("tesla")
        self.compose(d, web_extra={"volumes": [{"type": "bind", "source": str(d), "target": "/srv"}]})
        r = self.construir(d)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("fuera de la carpeta", r.stderr)
        self.assertFalse(any(" up " in f" {l} " for l in self.docker()))
        # Dentro de app/, como siempre.
        self.compose(d, web_extra={"volumes": [{"type": "bind", "source": str(d / "app" / "datos"), "target": "/d"}]})
        self.assertEqual(self.construir(d).returncode, 0)

    def test_con_su_puerta_se_levanta_con_sus_limites_y_lo_dice(self):
        d = self.preparada("tesla")
        n = 4443
        self.compose(d, publico=telemetria(str(d / "app"), n))
        r = self.construir(d)
        self.assertNotEqual(r.returncode, 0)            # sin su sí, no
        self.assertIn("internet", r.stderr)
        r = self.orden("puertos.sh", "tesla", "abrir", "telemetria", str(n))
        if r.returncode != 0 and "ocupado" in r.stderr:
            self.skipTest(f"el {n} está ocupado en esta máquina")
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.construir(d)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"«telemetria» abierto a internet en {n}/tcp", r.stdout)
        t = json.loads((d / "limites.json").read_text())["services"]["telemetria"]
        self.assertEqual((t["mem_limit"], t["cpus"], t["read_only"]), ("128m", 0.25, True))

    def test_una_puerta_que_no_es_de_fiar_no_se_levanta(self):
        d = self.preparada("tesla")
        self.compose(d, publico=telemetria(str(d / "app"), 4443))
        archivo = d / "puertos-publicos"
        archivo.write_text("telemetria 4443/tcp\n")
        archivo.chmod(0o666)
        r = self.construir(d)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("puerta pública", r.stderr)
        archivo.unlink()
        fuera = self.tmp / "de-otro"
        fuera.write_text("telemetria 4443/tcp\n")
        fuera.chmod(0o600)
        archivo.symlink_to(fuera)
        r = self.construir(d)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("puerta pública", r.stderr)
        self.assertFalse(any(" up " in f" {l} " for l in self.docker()))


class TestEnvEnlazado(ConRaiz):
    """Un `.env` o un `.env.ejemplo` que llegan con el código como enlace
    desviaban lo que root escribe (o lee) a otro archivo del servidor."""

    def test_un_env_enlazado_no_se_escribe_ni_se_le_cambian_los_permisos(self):
        d = self.preparada()
        fuera = self.tmp / "de-root.conf"
        fuera.write_text("ALGO=suyo\n")
        fuera.chmod(0o644)
        (d / "app" / ".env").symlink_to(fuera)
        (d / "app" / ".env.ejemplo").write_text("SECRET_KEY=\n")
        for args in (("generar", "SECRET_KEY"), ("desde-ejemplo",), ("fijar", "SITIO", "x.com"), ("claves",)):
            with self.subTest(args[0]):
                r = self.orden("env.sh", "demo", *args, entrada="x\n")
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("enlace", r.stderr)
        self.assertTrue((d / "app" / ".env").is_symlink())
        self.assertEqual(fuera.read_text(), "ALGO=suyo\n")
        self.assertEqual(stat.S_IMODE(fuera.stat().st_mode), 0o644)
        (d / "app" / "compose.yaml").write_text("services: {}\n")
        r = self.orden("construir.sh", "demo")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("enlace", r.stderr)
        self.assertEqual(stat.S_IMODE(fuera.stat().st_mode), 0o644)
        self.assertFalse(any(" up " in f" {l} " for l in self.docker()))

    def test_un_env_ejemplo_enlazado_no_se_lee(self):
        d = self.preparada()
        secreto = self.tmp / "secreto"
        secreto.write_text("CLAVE_DE_ROOT=no-debe-salir\n")
        (d / "app" / ".env.ejemplo").symlink_to(secreto)
        r = self.orden("env.sh", "demo", "desde-ejemplo")
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse((d / "app" / ".env").exists() and "no-debe-salir" in (d / "app" / ".env").read_text())
        (d / "app" / "compose.yaml").write_text("services: {}\n")
        self.assertNotEqual(self.orden("construir.sh", "demo").returncode, 0)


SSH_LOCAL = """#!/bin/sh
# Un ssh que no sale de aquí: lo que iría al servidor corre en esta máquina.
for a; do ultimo=$a; done
exec bash -c "$ultimo"
"""


class TestPuertaPorElEnvoltorio(unittest.TestCase):
    """`servidor.sh <alias> puerto …` con un ssh que corre aquí: le pasa al
    estudio la app, el servicio y el puerto, y sólo entra lo que ella dijo."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="estudio-puerta-"))
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        (self.bin / "ssh").write_text(SSH_LOCAL)
        (self.bin / "docker").write_text(DOCKER_PUERTAS.replace("@LOG@", repr(str(self.tmp / "docker.log"))))
        for f in self.bin.iterdir():
            f.chmod(0o755)
        self.raiz = self.tmp / "srv"
        self.casa = self.tmp / "estudio-home"
        (self.tmp / "passwd").write_text("")
        self.entorno = {"PATH": f"{self.bin}:{os.environ['PATH']}", "ESTUDIO_SERVIDOR_RAIZ": str(self.raiz),
                        "ESTUDIO_HOME": str(self.casa), "ESTUDIO_PASSWD": str(self.tmp / "passwd")}
        self.proyecto = self.tmp / "tesla"
        self.proyecto.mkdir()
        r = correr([sys.executable, str(ESTUDIO), "registrar", str(self.proyecto), "--nombre", "Tesla"], self.entorno)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.pid = r.stdout.strip()
        self.n = puerto_libre()
        while 8100 <= self.n <= 8999:
            self.n = puerto_libre()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def permiso(self, que, detalle=None):
        with unittest.mock.patch.dict(os.environ, {"ESTUDIO_HOME": str(self.casa)}):
            import estudio
            estudio.abrir_permiso(estudio.proyecto_por_id(self.pid), "estudio-mi-vps", que, detalle)

    def s(self, *args):
        return subprocess.run(["bash", str(ENVOLTORIO), "estudio-mi-vps", *args], capture_output=True, text=True,
                              timeout=120, env={**os.environ, **self.entorno}, cwd=self.proyecto,
                              stdin=subprocess.DEVNULL)

    def test_abrir_solo_entra_con_su_si_a_ese_servicio_y_ese_puerto(self):
        self.assertNotEqual(self.s("puerto", self.pid, "lista").returncode, 0)
        self.permiso("publicar")
        self.assertEqual(self.s("preparar", self.pid).returncode, 0)
        r = self.s("puerto", self.pid, "lista")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("ninguna", r.stdout)
        r = self.s("puerto", self.pid, "abrir", "telemetria", str(self.n))
        self.assertEqual(r.returncode, 1)
        self.assertIn("confirmar --que puerto", r.stderr)
        self.permiso("puerto", {"app": self.pid, "servicio": "telemetria", "puerto": self.n})
        for otro in (("abrir", "telemetria", str(self.n + 1)), ("abrir", "web", str(self.n))):
            with self.subTest(otro):
                self.assertEqual(self.s("puerto", self.pid, *otro).returncode, 1)
        self.assertFalse((self.raiz / self.pid / "puertos-publicos").exists())
        r = self.s("puerto", self.pid, "abrir", "telemetria", str(self.n))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.raiz / self.pid / "puertos-publicos").read_text(), f"telemetria {self.n}/tcp\n")
        # Cerrarla vale con el de publicar y con el de quitar.
        self.permiso("quitar")
        r = self.s("puerto", self.pid, "cerrar", "telemetria", str(self.n))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((self.raiz / self.pid / "puertos-publicos").exists())
        # Lo que no tiene la forma no sale de aquí; lo que no es una orden, ni
        # pasa del cerrojo.
        self.assertEqual(self.s("puerto", self.pid, "cerrar", "telemetria", "x").returncode, 2)
        self.assertEqual(self.s("puerto", self.pid, "lista", "de-mas").returncode, 2)
        self.assertEqual(self.s("puerto", self.pid, "otra-cosa").returncode, 1)
        # Una app preparada antes del pre-receive lo recibe al publicar, sin pedir nada.
        gancho = self.raiz / self.pid / "repo.git" / "hooks" / "pre-receive"
        gancho.unlink()
        e = {"GIT_AUTHOR_NAME": "p", "GIT_AUTHOR_EMAIL": "p@x", "GIT_COMMITTER_NAME": "p", "GIT_COMMITTER_EMAIL": "p@x"}
        correr(["git", "init", "-q", "-b", "main", str(self.proyecto)])
        (self.proyecto / "LEEME.md").write_text("hola\n")
        correr(["git", "-C", str(self.proyecto), "add", "LEEME.md"], e)
        correr(["git", "-C", str(self.proyecto), "commit", "-q", "-m", "uno"], e)
        self.permiso("publicar")
        r = subprocess.run(["bash", str(ENVOLTORIO), "estudio-mi-vps", "publicar", self.pid], capture_output=True, text=True,
                           timeout=120, env={**os.environ, **self.entorno, **e}, cwd=self.proyecto, stdin=subprocess.DEVNULL)
        self.assertTrue(os.access(gancho, os.X_OK), r.stdout + r.stderr)
        # Otra app del mismo servidor, ni mirarla.
        self.permiso("publicar")
        self.assertEqual(self.s("puerto", "otra", "lista").returncode, 1)
        # El certificado, con el permiso de publicar, y sin llaves en la salida.
        if shutil.which("openssl"):
            r = self.s("puerto", self.pid, "certificado", "--dominio", "t.ejemplo.com", "--uid", str(os.getuid()))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("BEGIN CERTIFICATE", r.stdout)
            self.assertNotIn("PRIVATE", r.stdout + r.stderr)
        self.assertEqual(self.s("puerto", self.pid, "certificado", "--dominio", "t.ejemplo.com").returncode, 2)



class TestElPermisoEsDeSuApp(TestPuertaPorElEnvoltorio):
    """Sexta revisión: con el permiso del proyecto B, ninguna orden sobre la
    app A. El permiso es de un servidor, y en él viven otras apps."""

    test_abrir_solo_entra_con_su_si_a_ese_servicio_y_ese_puerto = None

    def test_con_el_permiso_de_otra_ninguna_orden_sobre_una_app_que_no_es_la_suya(self):
        e = {"GIT_AUTHOR_NAME": "p", "GIT_AUTHOR_EMAIL": "p@x", "GIT_COMMITTER_NAME": "p", "GIT_COMMITTER_EMAIL": "p@x"}
        correr(["git", "init", "-q", "-b", "main", str(self.proyecto)])
        (self.proyecto / "LEEME.md").write_text("hola\n")
        correr(["git", "-C", str(self.proyecto), "add", "LEEME.md"], e)
        correr(["git", "-C", str(self.proyecto), "commit", "-q", "-m", "uno"], e)
        ordenes = {"publicar": [("preparar", "otra"), ("publicar", "otra", "--desde-cero"), ("env", "otra", "claves"),
                                ("sitio", "otra", "x.ejemplo.com"), ("reconstruir", "otra"), ("estado", "otra"),
                                ("respaldo", "otra", "ahora"), ("respaldo", "otra", "lista"),
                                ("respaldo", "otra", "programar"), ("puerto", "otra", "lista")],
                   "quitar": [("quitar", "otra")],
                   "restaurar": [("respaldo", "otra", "restaurar", "otra-20261128T033000Z-noche.tar.gz")],
                   "adoptar": [("respaldo", "otra", "adoptar", "--proyecto", "viejo")]}
        for que, lista in ordenes.items():
            self.permiso(que, {"app": self.pid, "compose": "viejo"} if que == "adoptar" else None)
            for orden in lista:
                with self.subTest(orden):
                    r = subprocess.run(["bash", str(ENVOLTORIO), "estudio-mi-vps", *orden], capture_output=True,
                                       text=True, timeout=120, env={**os.environ, **self.entorno, **e},
                                       cwd=self.proyecto, stdin=subprocess.DEVNULL)
                    self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                    self.assertIn(f"«{self.pid}»", r.stderr)
                    self.assertFalse((self.raiz / "otra").exists())
        # Las que no llevan app siguen con el permiso; las de la suya, también.
        self.permiso("publicar")
        self.assertEqual(self.s("estado", self.pid).returncode, 0)
        self.assertEqual(self.s("mirar").returncode, 0)

    def test_adoptar_va_atado_al_proyecto_de_su_si_y_nunca_a_una_app_del_estudio(self):
        with unittest.mock.patch.dict(os.environ, {"ESTUDIO_HOME": str(self.casa)}):
            import estudio
            p = estudio.proyecto_por_id(self.pid)
            p.cambiar(lambda st: st.update(servidor="estudio-mi-vps",
                                           publicacion={"servidor": "estudio-mi-vps", "estado": "publicada"}))
            with unittest.mock.patch.object(estudio.servidores, "de", return_value={"alias": "estudio-mi-vps"}), \
                    unittest.mock.patch.object(estudio, "encolar"):
                with self.assertRaises(ValueError):
                    estudio.poner_tarjeta_confirmar(p, "adoptar", "Paso tu app vieja.", {"compose": "estudio-otra"})
                with self.assertRaises(ValueError):
                    estudio.poner_tarjeta_confirmar(p, "adoptar", "Paso tu app vieja.")
                t = estudio.poner_tarjeta_confirmar(p, "adoptar", "Paso tu app vieja.", {"compose": "viajes"})
                self.assertIn("viajes", t["titulo"])
                estudio.confirmar(p, t["n"], True)
                app = {"app": estudio.nombre_app(p)}
                self.assertTrue(estudio.puede_entrar(p, "estudio-mi-vps", "respaldo-adoptar", {**app, "compose": "viajes"})[0])
                for otro in ("otro", "estudio-otra", None):
                    with self.subTest(otro):
                        self.assertFalse(estudio.puede_entrar(p, "estudio-mi-vps", "respaldo-adoptar",
                                                              {**app, "compose": otro})[0])
                # Y sin decir la app, ni la suya: ninguna orden con app entra.
                self.assertFalse(estudio.puede_entrar(p, "estudio-mi-vps", "estado")[0])
                self.assertTrue(estudio.puede_entrar(p, "estudio-mi-vps", "mirar")[0])


class TestElNombreDeLaAppEsElDelRegistro(unittest.TestCase):
    """Séptima revisión: la web y la orden de Claude daban otro nombre de app
    (una el id, la otra el nombre de estado.json), y el recorte a 40 podía
    darles el mismo a dos proyectos."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="estudio-nombre-"))
        self.parche = unittest.mock.patch.dict(os.environ, {"ESTUDIO_HOME": str(self.tmp / "casa")})
        self.parche.start()
        import estudio
        self.e = estudio

    def tearDown(self):
        self.parche.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def nuevo(self, carpeta, nombre):
        (self.tmp / carpeta).mkdir()
        return self.e.registrar(str(self.tmp / carpeta), nombre)

    def test_la_web_y_la_orden_dan_el_mismo_nombre_aunque_cambie_el_de_estado(self):
        pid = self.nuevo("tienda", "Tienda")
        web = self.e.proyecto_por_id(pid)
        web.cambiar(lambda st: st.update(nombre="Otro nombre muy distinto"))
        orden = self.e.proyecto_desde(str(self.tmp / "tienda"))
        self.assertEqual(self.e.nombre_app(web), pid)
        self.assertEqual(self.e.nombre_app(orden), pid)

    def test_dos_proyectos_con_el_mismo_nombre_recortado_el_segundo_no_abre_permiso(self):
        largo = "Una tienda de bicicletas de montaña muy larga de verdad"
        uno, dos = self.nuevo("uno", largo), self.nuevo("dos", largo)
        self.assertNotEqual(uno, dos)
        p1, p2 = self.e.proyecto_por_id(uno), self.e.proyecto_por_id(dos)
        self.assertEqual(self.e.nombre_app(p1), self.e.nombre_app(p2))
        self.e.abrir_permiso(p1, "estudio-x", "publicar")
        with self.assertRaises(ValueError) as error:
            self.e.abrir_permiso(p2, "estudio-x", "publicar")
        self.assertIn(uno, str(error.exception))

class TestPuertaPublicaEnElEstudio(unittest.TestCase):
    """La tarjeta «confirmar --que puerto»: su sí abre esa puerta y ninguna otra."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="estudio-puerta-sí-"))
        self.parche = unittest.mock.patch.dict(os.environ, {"ESTUDIO_HOME": str(self.tmp / "home")})
        self.parche.start()
        import estudio
        self.e = estudio
        (self.tmp / "tesla").mkdir()
        self.p = estudio.proyecto_por_id(estudio.registrar(str(self.tmp / "tesla"), "Tesla"))
        self.alias = "estudio-x"
        self.p.cambiar(lambda st: st.update(servidor=self.alias,
                                            publicacion={"servidor": self.alias, "estado": "publicada"}))
        self.de = unittest.mock.patch.object(estudio.servidores, "de", return_value={"alias": self.alias, "nombre": "X"})
        self.de.start()

    def tearDown(self):
        self.de.stop()
        self.parche.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_la_puerta_pide_su_si_y_solo_abre_ese_servicio_y_ese_puerto(self):
        e, p, alias = self.e, self.p, self.alias
        det = {"app": e.nombre_app(p), "servicio": "telemetria", "puerto": "4443"}
        e.abrir_permiso(p, alias, "publicar")
        ok, motivo = e.puede_entrar(p, alias, "puerto-abrir", det)
        self.assertFalse(ok)
        self.assertIn("confirmar --que puerto", motivo)
        suya = {"app": det["app"]}
        self.assertTrue(e.puede_entrar(p, alias, "puerto-lista", suya)[0])
        self.assertTrue(e.puede_entrar(p, alias, "puerto-cerrar", det)[0])
        self.assertTrue(e.puede_entrar(p, alias, "puerto-certificado", suya)[0])
        with unittest.mock.patch.object(e, "encolar") as encolar:
            t = e.poner_tarjeta_confirmar(p, "puerto", "Tesla manda la telemetría del coche a tu servidor.",
                                          {"servicio": "telemetria", "puerto": 4443})
            self.assertEqual(t["titulo"], "¿Abro el puerto 4443/tcp a internet para «telemetria»?")
            self.assertEqual(t["aviso"], e.AVISO_PUERTO.format(servicio="telemetria", puerto=4443))
            self.assertIn("cualquiera", t["aviso"])
            e.confirmar(p, t["n"], True)
            self.assertIn(f"puerto {det['app']} abrir telemetria 4443", encolar.call_args[0][1]["texto"])
        self.assertEqual(e.permiso_vigente(p)["detalle"], {"app": det["app"], "servicio": "telemetria", "puerto": 4443})
        self.assertTrue(e.puede_entrar(p, alias, "puerto-abrir", det)[0])
        for otro in ({**det, "puerto": "4444"}, {**det, "servicio": "web"}, {**det, "app": "otra"},
                     {**det, "puerto": "04443"}, None):
            with self.subTest(otro):
                self.assertFalse(e.puede_entrar(p, alias, "puerto-abrir", otro)[0])
        # Con ella sigue pudiendo publicar; con la de quitar, cerrarla pero no abrirla.
        self.assertTrue(e.puede_entrar(p, alias, "publicar", suya)[0])
        e.abrir_permiso(p, alias, "quitar")
        self.assertTrue(e.puede_entrar(p, alias, "puerto-cerrar", det)[0])
        self.assertTrue(e.puede_entrar(p, alias, "puerto-lista", suya)[0])
        self.assertFalse(e.puede_entrar(p, alias, "puerto-abrir", det)[0])
        self.assertFalse(e.puede_entrar(p, alias, "puerto-certificado", suya)[0])
        self.assertIsNone(e.permiso_vigente(p)["detalle"])

    def test_las_ordenes_de_la_puerta_son_solo_para_la_app_de_este_proyecto(self):
        """Lo vio el revisor de la 0.19: con el permiso de este proyecto se
        podía cerrar (o mirar) la puerta de otra app del mismo servidor."""
        e, p, alias = self.e, self.p, self.alias
        e.abrir_permiso(p, alias, "publicar")
        for orden in ("puerto-lista", "puerto-cerrar", "puerto-certificado"):
            with self.subTest(orden):
                self.assertFalse(e.puede_entrar(p, alias, orden, {"app": "otra", "servicio": "x", "puerto": "4443"})[0])
                self.assertFalse(e.puede_entrar(p, alias, orden)[0])
                self.assertTrue(e.puede_entrar(p, alias, orden, {"app": e.nombre_app(p), "servicio": "x",
                                                                "puerto": "4443"})[0])

    def test_el_aviso_dice_como_se_cierra_de_verdad(self):
        aviso = self.e.AVISO_PUERTO.format(servicio="telemetria", puerto=4443)
        self.assertIn("pulsa «Publicar» o «Quitar del servidor» y pídele a Claude que la cierre", aviso)

    def test_sin_un_servicio_y_un_puerto_que_valgan_no_hay_tarjeta(self):
        e, p = self.e, self.p
        for detalle in (None, {"servicio": "telemetria"}, {"puerto": 4443}, {"servicio": "telemetria", "puerto": 80},
                        {"servicio": "telemetria", "puerto": 8100}, {"servicio": "telemetria", "puerto": 70000},
                        {"servicio": "telemetria", "puerto": "4443/udp"}, {"servicio": "Tele metria", "puerto": 4443},
                        {"servicio": "../x", "puerto": 4443}):
            with self.subTest(detalle):
                with self.assertRaises(ValueError):
                    e.poner_tarjeta_confirmar(p, "puerto", "Para la telemetría.", detalle)
        # Por la orden de Claude: los mismos datos, con su nombre.
        with self.assertRaises(SystemExit):
            e.main(["confirmar", "--proyecto", str(p.ruta), "--que", "puerto", "--texto", "x"])
        with contextlib.redirect_stdout(io.StringIO()) as salida:
            e.main(["confirmar", "--proyecto", str(p.ruta), "--que", "puerto", "--servicio", "telemetria",
                    "--puerto", "4443", "--texto", "Para la telemetría."])
        self.assertIn("Tarjeta n.º", salida.getvalue())
        ultima = p.eventos()[-1]
        self.assertEqual((ultima["tipo"], ultima["servicio"], ultima["puerto"]), ("confirmar", "telemetria", 4443))

    def test_una_tarjeta_que_no_dice_lo_que_abre_no_abre_nada(self):
        """La conversación vive en el proyecto, donde Claude escribe: una
        tarjeta con otro título u otro aviso que los del estudio no vale."""
        e, p = self.e, self.p
        for cambios in ({"titulo": "¿Te gusta el color?"}, {"aviso": "No pasa nada."}):
            with self.subTest(cambios):
                datos = {"accion_servidor": "puerto", "servicio": "telemetria", "puerto": 4443,
                         "titulo": "¿Abro el puerto 4443/tcp a internet para «telemetria»?",
                         "aviso": e.AVISO_PUERTO.format(servicio="telemetria", puerto=4443), **cambios}
                ev = p.evento("claude", "confirmar", que="Te pido un sí", texto="x", **datos)
                with self.assertRaises(ValueError):
                    e.confirmar(p, ev["n"], True)
                self.assertIsNone(e.permiso_vigente(p))


def python_con_asyncssh() -> str | None:
    for candidato in (os.environ.get("ESTUDIO_PY_SSH"), sys.executable):
        if candidato and subprocess.run([candidato, "-c", "import asyncssh"], capture_output=True).returncode == 0:
            return candidato
    return None


@unittest.skipUnless(python_con_asyncssh() and shutil.which("ssh") and shutil.which("ssh-keygen"),
                     "hace falta un Python con asyncssh (ESTUDIO_PY_SSH), ssh y ssh-keygen")
class TestDePuntaAPunta(unittest.TestCase):
    """Por SSH de verdad, con el envoltorio que usa la sesión de publicar."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="estudio-e2e-"))
        self.casa = self.tmp / "casa"           # el HOME de quien publica
        self.srv = self.tmp / "vps"             # lo que hace de servidor
        self.raiz = self.srv / "srv-estudio"
        (self.casa / ".ssh").mkdir(parents=True, mode=0o700)
        self.bin_local = self.tmp / "bin-local"
        self.bin_srv = self.tmp / "bin-vps"
        self.bin_local.mkdir(); self.bin_srv.mkdir()
        self.log = self.tmp / "docker.log"
        docker = self.bin_srv / "docker"
        docker.write_text(DOCKER_FALSO.replace("@LOG@", repr(str(self.log))))
        docker.chmod(0o755)
        llave = self.casa / ".ssh" / "estudio-mi-vps"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(llave)], check=True)
        autorizadas = self.tmp / "authorized_keys"
        autorizadas.write_text((llave.with_suffix(".pub")).read_text())
        self.srv.mkdir()
        self.proc = subprocess.Popen([python_con_asyncssh(), str(FALSO_SSH), "--llaves", str(autorizadas),
                                      "--raiz", str(self.srv), "--bin", str(self.bin_srv)],
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.puerto = int(self.proc.stdout.readline().strip())
        (self.casa / ".ssh" / "config").write_text(
            f"Host estudio-mi-vps\n    HostName 127.0.0.1\n    Port {self.puerto}\n    User root\n"
            f"    IdentityFile {llave}\n    IdentitiesOnly yes\n    HostKeyAlias estudio-mi-vps\n")
        # ssh lee su config del directorio del usuario, no de $HOME: se le da.
        envuelto = self.bin_local / "ssh"
        envuelto.write_text(f"#!/bin/sh\nexec {shutil.which('ssh')} -F \"$HOME/.ssh/config\" "
                            "-o UserKnownHostsFile=\"$HOME/.ssh/known_hosts\" -o GlobalKnownHostsFile=/dev/null \"$@\"\n")
        envuelto.chmod(0o755)
        self.entorno = {"HOME": str(self.casa), "PATH": f"{self.bin_local}:{os.environ['PATH']}",
                        "ESTUDIO_SERVIDOR_RAIZ": str(self.raiz), "GIT_AUTHOR_NAME": "Prueba",
                        "GIT_AUTHOR_EMAIL": "p@x", "GIT_COMMITTER_NAME": "Prueba", "GIT_COMMITTER_EMAIL": "p@x",
                        # El estudio de esta prueba: su registro y el permiso que abre su clic.
                        "ESTUDIO_HOME": str(self.tmp / "estudio-home")}
        self.entorno.pop("TMUX", None)
        self.proyecto = self.tmp / "pedidos"
        self.proyecto.mkdir()
        for orden in (["git", "init", "-q", "-b", "main"],):
            correr(orden, self.entorno, cwd=self.proyecto)
        (self.proyecto / "compose.yaml").write_text("services:\n  web:\n    build: .\n")
        (self.proyecto / ".env.ejemplo").write_text("SECRET_KEY=\nDEBUG=0\n")
        (self.proyecto / ".gitignore").write_text(".env\n")
        correr(["git", "add", "-A"], self.entorno, cwd=self.proyecto)
        correr(["git", "commit", "-q", "-m", "primera"], self.entorno, cwd=self.proyecto)
        r = correr([sys.executable, str(ESTUDIO), "registrar", str(self.proyecto), "--nombre", "Pedidos"], self.entorno)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.pid = r.stdout.strip()

    def permiso(self, que="publicar"):
        """Lo que hace su clic en «Publicar» (o «Quitar del servidor»)."""
        with unittest.mock.patch.dict(os.environ, {"ESTUDIO_HOME": self.entorno["ESTUDIO_HOME"]}):
            import estudio
            estudio.abrir_permiso(estudio.proyecto_por_id(self.pid), "estudio-mi-vps", que)

    def tearDown(self):
        self.proc.kill()
        self.proc.wait()
        self.proc.stdout.close(); self.proc.stderr.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def env_entorno(self):
        e = dict(os.environ)
        e.pop("TMUX", None)
        e.update(self.entorno)
        return e

    def s(self, *args, entrada=None):
        return subprocess.run(["bash", str(ENVOLTORIO), "estudio-mi-vps", *args], input=entrada, capture_output=True,
                              text=True, timeout=120, env=self.env_entorno(), cwd=self.proyecto)

    def test_sin_su_clic_no_entra_ni_a_mirar(self):
        r = self.s("mirar")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("permiso", r.stderr)
        self.assertNotIn("sistema:", r.stdout)
        # Con el de publicar, no se quita; y borrar los datos nunca desde aquí.
        self.permiso("publicar")
        self.assertNotEqual(self.s("quitar", "pedidos").returncode, 0)
        self.permiso("quitar")
        r = self.s("quitar", "pedidos", "--borrar-datos")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("a mano", r.stderr)

    def test_una_terminal_fabricada_dentro_de_un_turno_no_salta_el_cerrojo(self):
        """`script -qc` da una pty: dentro de un turno (ESTUDIO_TURNO) no es
        una persona tecleando, y ni entra ni borra datos."""
        if not shutil.which("script"):
            self.skipTest("hace falta script (util-linux)")
        e = {**self.env_entorno(), "ESTUDIO_TURNO": "t-prueba"}
        orden = f"bash {ENVOLTORIO} estudio-mi-vps mirar"
        r = subprocess.run(["script", "-qec", orden, "/dev/null"], capture_output=True, text=True, timeout=60,
                           env=e, cwd=self.proyecto, stdin=subprocess.DEVNULL)
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("sistema:", r.stdout)
        self.permiso("quitar")
        orden = f"bash {ENVOLTORIO} estudio-mi-vps quitar pedidos --borrar-datos"
        r = subprocess.run(["script", "-qec", orden, "/dev/null"], capture_output=True, text=True, timeout=60,
                           env=e, cwd=self.proyecto, stdin=subprocess.DEVNULL)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("a mano", r.stdout + r.stderr)

    def test_de_la_llave_al_push_al_env_y_a_quitar(self):
        self.permiso("publicar")
        # Entrar con la llave, sin contraseña, como lo comprueba el estudio.
        r = correr(["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "estudio-mi-vps", "true"],
                   self.entorno)
        self.assertEqual(r.returncode, 0, r.stderr)

        r = self.s("mirar")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("sistema:", r.stdout)
        self.assertIn("Docker version 0-falso", r.stdout)

        r = self.s("preparar", "pedidos")
        self.assertEqual(r.returncode, 0, r.stderr)
        puerto = int(r.stdout.split("puerto=")[1].split()[0])

        # El push: el gancho deja el código y dice que falta el .env.
        r = self.s("publicar", "pedidos")
        self.assertIn("falta su .env", r.stdout + r.stderr)
        self.assertTrue((self.raiz / "pedidos" / "app" / "compose.yaml").is_file())
        self.assertIn("falta-env", r.stdout)

        # El .env: se escribe allí y el valor no sale nunca por la salida.
        self.assertEqual(self.s("env", "pedidos", "desde-ejemplo").returncode, 0)
        r = self.s("env", "pedidos", "generar", "SECRET_KEY")
        self.assertEqual(r.returncode, 0, r.stderr)
        env = self.raiz / "pedidos" / "app" / ".env"
        valor = [l for l in env.read_text().splitlines() if l.startswith("SECRET_KEY=")][0].split("=", 1)[1]
        self.assertEqual(len(valor), 64)
        self.assertNotIn(valor, r.stdout + r.stderr)
        self.assertEqual(stat.S_IMODE(env.stat().st_mode), 0o600)
        self.assertEqual(self.s("env", "pedidos", "hay", "SECRET_KEY").stdout.strip(), "sí")
        # Poner un valor sin terminal sólo con --stdin, que es lo que usa la
        # tarjeta «valor» del estudio: Claude no puede «pegarlo» por ella.
        self.assertNotEqual(self.s("env", "pedidos", "poner", "API_KEY", entrada="x\n").returncode, 0)
        # Desde un turno de Claude (ESTUDIO_TURNO), --stdin no: pisaría uno suyo.
        self.entorno["ESTUDIO_TURNO"] = "t-prueba"
        self.assertNotEqual(self.s("env", "pedidos", "poner", "API_KEY", "--stdin", entrada="de-claude\n").returncode, 0)
        del self.entorno["ESTUDIO_TURNO"]
        r = self.s("env", "pedidos", "poner", "API_KEY", "--stdin", entrada="valor-de-ella\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("API_KEY=valor-de-ella", env.read_text())
        self.assertNotIn("valor-de-ella", r.stdout + r.stderr)

        app = AppContestando(puerto)
        try:
            r = self.s("reconstruir", "pedidos")
        finally:
            app.parar()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("la app contesta", r.stdout)
        self.assertIn("publicada", self.s("estado", "pedidos").stdout)

        # Un segundo push, con un cambio: el código nuevo y el .env intacto.
        (self.proyecto / "LEEME.md").write_text("hola\n")
        correr(["git", "add", "-A"], self.entorno, cwd=self.proyecto)
        correr(["git", "commit", "-q", "-m", "segunda"], self.entorno, cwd=self.proyecto)
        app = AppContestando(puerto)
        try:
            r = self.s("publicar", "pedidos")
        finally:
            app.parar()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((self.raiz / "pedidos" / "app" / "LEEME.md").is_file())
        self.assertIn(f"SECRET_KEY={valor}", env.read_text())

        # Con cambios sin guardar no se publica: se publicaría otra cosa.
        (self.proyecto / "compose.yaml").write_text("services: {}\n")
        self.assertNotEqual(self.s("publicar", "pedidos").returncode, 0)

        self.permiso("quitar")
        r = self.s("quitar", "pedidos")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("--volumes", [l for l in self.log.read_text().splitlines() if " down" in l][-1])
        self.assertIn("quitada", self.s("estado", "pedidos").stdout)

    def test_scp_tambien_llega(self):
        # Con `-O` (el scp clásico): el modo sftp del scp nuevo escribe el
        # archivo pero el sftp de asyncssh le devuelve un error al cerrarlo
        # (medido el 28-nov). Las órdenes del kit no usan scp: suben con tar.
        origen = self.tmp / "nota.txt"
        origen.write_text("hola servidor\n")
        r = correr(["scp", "-O", "-F", str(self.casa / ".ssh" / "config"), "-o", f"UserKnownHostsFile={self.casa}/.ssh/known_hosts",
                    "-o", "StrictHostKeyChecking=accept-new", "-o", "BatchMode=yes", str(origen),
                    f"estudio-mi-vps:{self.srv}/nota.txt"], self.entorno)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.srv / "nota.txt").read_text(), "hola servidor\n")

    def test_sin_dominio_la_direccion_de_prueba_la_arma_el_kit_con_la_ip_de_su_config(self):
        self.permiso("publicar")
        r = self.s("sitio", "pedidos", "--prueba")
        self.assertIn("https://pedidos.127-0-0-1.sslip.io", r.stdout)
        # Con un nombre en vez de una IP no se inventa nada.
        cfg = self.casa / ".ssh" / "config"
        cfg.write_text(cfg.read_text().replace("HostName 127.0.0.1", "HostName localhost"))
        r = self.s("sitio", "pedidos", "--prueba")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("dominio", r.stderr)
        self.assertNotIn("sslip", r.stdout)

    def test_un_proyecto_rehecho_con_el_mismo_nombre_no_se_atasca_y_conserva_env_y_datos(self):
        """Quitó la app y rehízo el proyecto: otra historia de git. Antes el
        push daba «non-fast-forward» y se quedaba ahí (VPS real, 28-nov)."""
        self.permiso("publicar")
        self.s("preparar", "pedidos")
        self.s("publicar", "pedidos")
        self.assertEqual(self.s("env", "pedidos", "desde-ejemplo").returncode, 0)
        self.assertEqual(self.s("env", "pedidos", "generar", "SECRET_KEY").returncode, 0)
        app = self.raiz / "pedidos" / "app"
        (app / "datos").mkdir()
        (app / "datos" / "base.db").write_text("sus citas\n")
        antes = (app / ".env").read_text()
        # El proyecto, rehecho de cero: otra historia, el mismo nombre.
        shutil.rmtree(self.proyecto / ".git")
        correr(["git", "init", "-q", "-b", "main"], self.entorno, cwd=self.proyecto)
        (self.proyecto / "NUEVO.md").write_text("rehecho\n")
        correr(["git", "add", "-A"], self.entorno, cwd=self.proyecto)
        correr(["git", "commit", "-q", "-m", "de nuevo"], self.entorno, cwd=self.proyecto)
        r = self.s("publicar", "pedidos")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("--desde-cero", r.stderr)
        self.assertFalse((app / "NUEVO.md").exists())
        app_viva = AppContestando(int((self.raiz / "pedidos" / "puerto").read_text()))
        try:
            r = self.s("publicar", "pedidos", "--desde-cero")
        finally:
            app_viva.parar()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("la app contesta", r.stdout)
        self.assertTrue((app / "NUEVO.md").is_file())
        self.assertEqual((app / ".env").read_text(), antes)
        self.assertEqual((app / "datos" / "base.db").read_text(), "sus citas\n")
        self.assertNotEqual(self.s("publicar", "pedidos", "--otra-cosa").returncode, 0)

    def test_las_copias_y_el_dns_por_el_envoltorio_y_su_github_aparte(self):
        """Lo que Claude hace desde el chat (28-nov): la copia de la base en su
        servidor, qué poner en su dominio, y su GitHub como copia del código."""
        # Su proyecto ya tenía GitHub (su Claude de la 0.9): aquí, uno local.
        github = self.tmp / "github.git"
        correr(["git", "init", "-q", "--bare", str(github)], self.entorno)
        correr(["git", "remote", "add", "origin", "https://github.com/ella/pedidos.git"], self.entorno, cwd=self.proyecto)
        self.entorno.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0=f"url.{github}.insteadOf",
                            GIT_CONFIG_VALUE_0="https://github.com/ella/pedidos.git")
        self.permiso("publicar")
        self.assertEqual(self.s("preparar", "pedidos").returncode, 0)
        r = self.s("publicar", "pedidos")
        self.assertIn("también guardado en su GitHub (origin, rama main)", r.stdout)
        cabeza = correr(["git", "rev-parse", "HEAD"], self.entorno, cwd=self.proyecto).stdout.strip()
        self.assertEqual(correr(["git", "--git-dir", str(github), "rev-parse", "main"], self.entorno).stdout.strip(), cabeza)
        # El despliegue sigue yendo directo a su servidor.
        self.assertTrue((self.raiz / "pedidos" / "app" / "compose.yaml").is_file())
        datos = self.raiz / "pedidos" / "app" / "datos"
        datos.mkdir()
        con = sqlite3.connect(datos / "app.db")
        con.execute("create table clientes (nombre text)")
        con.execute("insert into clientes values ('Ana')")
        con.commit()
        con.close()
        r = self.s("respaldo", "pedidos", "ahora")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("copia hecha", r.stdout)
        r = self.s("respaldo", "pedidos", "lista")
        self.assertRegex(r.stdout, r"pedidos-\d{8}T\d{6}Z-a-mano\.tar\.gz")
        self.assertIn("última copia", self.s("respaldo", "pedidos", "estado").stdout)
        # Restaurar y adoptar no entran con el permiso de publicar: piden su sí.
        for args in (("restaurar", "pedidos-20261128T033000Z-noche.tar.gz"), ("adoptar", "--proyecto", "viajes")):
            r = self.s("respaldo", "pedidos", *args)
            self.assertEqual(r.returncode, 1)
            self.assertIn(f"confirmar --que {args[0]}", r.stderr)
        self.permiso("restaurar")
        self.assertEqual(self.s("respaldo", "pedidos", "restaurar", "../../etc/shadow").returncode, 2)
        self.permiso("adoptar")
        self.assertEqual(self.s("respaldo", "pedidos", "adoptar", "--proyecto", "x;rm").returncode, 2)
        self.permiso("publicar")
        # Su dominio: el registro exacto, con la IP de su config (no la teclea nadie).
        r = self.s("dns", "viajes.ejemplo.invalid")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Tipo: A    Nombre: viajes    Valor: 127.0.0.1", r.stdout)
        r = self.s("dns", "ejemplo.com.mx")
        self.assertIn("Nombre: @", r.stdout)
        self.assertEqual(self.s("dns", "no es un dominio").returncode, 2)
        # Sin GitHub que conteste, publicar sigue y lo dice en llano.
        shutil.rmtree(github)
        (self.proyecto / "OTRO.md").write_text("x\n")
        correr(["git", "add", "-A"], self.entorno, cwd=self.proyecto)
        correr(["git", "commit", "-q", "-m", "otro"], self.entorno, cwd=self.proyecto)
        r = self.s("publicar", "pedidos")
        self.assertIn("no se pudo guardar en su GitHub", r.stdout)
        self.assertTrue((self.raiz / "pedidos" / "app" / "OTRO.md").is_file())

    def test_lo_que_se_sube_al_servidor_va_a_nombre_de_root(self):
        """Root ejecuta `_kit`: a nombre del uid de esta máquina sería del
        primer usuario del VPS. Y un servidor sin ese uid ni lo desempaquetaba
        (medido con el claude real el 28-nov)."""
        texto = ENVOLTORIO.read_text()
        subir = texto[texto.index("subir() {"):texto.index("\n}\n", texto.index("subir() {"))]
        self.assertIn("--owner=0 --group=0 --numeric-owner", subir)
        self.assertIn("--no-same-owner -xf", subir)
        r = subprocess.run(f"tar -C {SERVIDOR} --owner=0 --group=0 --numeric-owner -cf - . | tar -tvf -",
                           shell=True, capture_output=True, text=True)
        self.assertTrue(r.stdout and all(" 0/0 " in l for l in r.stdout.splitlines()), r.stdout[:300])

    def test_sin_la_llave_no_se_entra(self):
        otra = self.tmp / "otra"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(otra)], check=True)
        r = correr(["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "IdentitiesOnly=yes",
                    "-i", str(otra), "-p", str(self.puerto), "root@127.0.0.1", "true"], self.entorno)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Permission denied", r.stderr)


class TestLoQueYaContesto(unittest.TestCase):
    """Su Claude de la 0.9 le preguntó con tarjetas improvisadas y ella ya
    contestó (28-nov): la 0.10 lo lee y no se lo vuelve a preguntar."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="estudio-decisiones-"))
        self.parche = unittest.mock.patch.dict(os.environ, {"ESTUDIO_HOME": str(self.tmp / "home")})
        self.parche.start()
        import estudio
        self.estudio = estudio
        (self.tmp / "viajes").mkdir()
        self.pid = estudio.registrar(str(self.tmp / "viajes"), "Viajes")
        self.p = estudio.proyecto_por_id(self.pid)

    def tearDown(self):
        self.parche.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def contesta(self, titulo, opciones, eleccion, tipo="elige"):
        ev = self.p.evento("claude", tipo, titulo=titulo, texto="", opciones=[{"id": o, "titulo": o} for o in opciones])
        self.estudio.responder(self.p, {"tarjeta": ev["n"], "accion": "elige", "texto": eleccion})

    def test_las_respuestas_de_la_09_se_reconocen_y_viajan_al_publicar(self):
        self.contesta("¿Con qué dirección se abrirá tu app?",
                      ["Ya tengo uno. Sólo hay que apuntarlo al servidor (te digo exactamente qué poner)", "Comprar uno"],
                      "Ya tengo uno. Sólo hay que apuntarlo al servidor (te digo exactamente qué poner)")
        self.contesta("Las copias fuera del servidor", ["En tu Google Drive (Recomendada)", "En tu computadora"],
                      "En tu Google Drive")
        self.contesta("¿Dónde vive el código?", ["Un repositorio privado en GitHub (Recomendada)", "Sólo en el servidor"],
                      "Un repositorio privado en GitHub")
        self.contesta("¿De qué color el botón?", ["Azul", "Verde"], "Azul")
        d = self.estudio.decisiones(self.p)
        self.assertEqual({k: v["valor"] for k, v in d.items()}, {"dominio": "tiene", "copias": "drive", "codigo": "github"})
        llano = self.estudio.decisiones_en_llano(self.p)
        self.assertIn("no se lo vuelvas a preguntar", llano)
        self.assertNotIn("color", llano)
        self.assertNotIn("Sin contestar", llano)
        # La tarjeta de las copias lo enseña ya elegido; y al pulsar «Publicar»
        # el mensaje a Claude lo lleva.
        self.p.cambiar(lambda e: e.update(publicacion={"servidor": "estudio-x", "estado": "publicada"}))
        self.assertEqual(self.estudio.vista_copias(self.p)["donde"], "drive")
        with unittest.mock.patch.object(self.estudio.servidores, "de", return_value={"alias": "estudio-x", "nombre": "X"}), \
                unittest.mock.patch.object(self.estudio, "encolar") as encolar:
            self.estudio.publicar(self.p, "estudio-x")
        self.assertIn("copias: drive", encolar.call_args[0][1]["texto"])
        self.assertIn("dominio: tiene", encolar.call_args[0][1]["texto"])

    def test_preguntas_de_su_app_que_se_parecen_no_cambian_lo_que_contesto(self):
        """El caso del revisor (28-nov): una copia del pasaporte, un código de
        póliza y la URL de su Instagram no son las copias, el código ni el dominio."""
        self.contesta("Las copias fuera del servidor", ["En tu Google Drive (Recomendada)", "En tu computadora"],
                      "En tu Google Drive")
        self.contesta("¿Dónde vive el código?", ["GitHub privado (Recomendada)", "Sólo en el servidor"], "GitHub privado")
        self.contesta("¿Con qué dirección se abrirá tu app?", ["Ya tengo uno", "Comprar uno"], "Ya tengo uno")
        antes = {k: v["valor"] for k, v in self.estudio.decisiones(self.p).items()}
        self.assertEqual(antes, {"copias": "drive", "codigo": "github", "dominio": "tiene"})
        self.contesta("¿Pedimos una copia del pasaporte al cliente?", ["Sí, que la suba desde su computadora", "No"],
                      "Sí, que la suba desde su computadora")
        self.contesta("¿Qué pide el formulario?", ["Código de póliza", "Fecha"], "Código de póliza")
        self.contesta("¿Enlazamos la URL de su Instagram?", ["Sí", "Todavía no"], "Todavía no")
        self.contesta("¿Guardamos un respaldo del chat?", ["Quizá"], "Quizá")
        self.assertEqual({k: v["valor"] for k, v in self.estudio.decisiones(self.p).items()}, antes)

    def test_restaurar_y_adoptar_piden_su_si_aparte_del_de_publicar(self):
        e = self.estudio
        alias = "estudio-x"
        self.p.cambiar(lambda st: st.update(servidor=alias, publicacion={"servidor": alias, "estado": "publicada"}))
        with unittest.mock.patch.object(e.servidores, "de", return_value={"alias": alias, "nombre": "X"}), \
                unittest.mock.patch.object(e, "encolar") as encolar:
            e.abrir_permiso(self.p, alias, "publicar")
            suya = {"app": e.nombre_app(self.p)}
            self.assertTrue(e.puede_entrar(self.p, alias, "respaldo", suya)[0])
            ok, motivo = e.puede_entrar(self.p, alias, "respaldo-restaurar", suya)
            self.assertFalse(ok)
            self.assertIn("confirmar --que restaurar", motivo)
            t = e.poner_tarjeta_confirmar(self.p, "restaurar", "Vuelvo a poner la copia de anoche: hoy se borraron clientes.")
            e.confirmar(self.p, t["n"], False)
            self.assertIn("dijo que NO", encolar.call_args[0][1]["texto"])
            self.assertFalse(e.puede_entrar(self.p, alias, "respaldo-restaurar", suya)[0])
            with self.assertRaises(ValueError):
                e.confirmar(self.p, t["n"], True)   # ya contestada
            t = e.poner_tarjeta_confirmar(self.p, "restaurar", "Otra vez, ahora sí.")
            e.confirmar(self.p, t["n"], True)
            self.assertTrue(e.puede_entrar(self.p, alias, "respaldo-restaurar", suya)[0])
            self.assertFalse(e.puede_entrar(self.p, alias, "respaldo-adoptar", suya)[0])
            self.assertFalse(e.puede_entrar(self.p, alias, "publicar", suya)[0])
        texto = ENVOLTORIO.read_text()
        self.assertIn('que_pide="respaldo-$2"', texto)

    def test_una_tarjeta_confirmar_que_no_puso_el_estudio_no_abre_nada(self):
        """C-0551 del hub: la conversación y las respuestas viven en el
        proyecto, donde Claude escribe. Una tarjeta «confirmar» escrita a mano
        en conversacion.jsonl, una puesta por el estudio y cambiada después,
        o una ya contestada a la que se le borra la respuesta, no abren nada."""
        e, alias = self.estudio, "estudio-x"
        self.p.cambiar(lambda st: st.update(servidor=alias, publicacion={"servidor": alias, "estado": "publicada"}))
        with unittest.mock.patch.object(e.servidores, "de", return_value={"alias": alias, "nombre": "X"}), \
                unittest.mock.patch.object(e, "encolar"):
            for que in ("restaurar", "adoptar"):
                with self.subTest(que):
                    falsa = self.p.evento("claude", "confirmar", que="Te pido un sí", accion_servidor=que,
                                          titulo=e.CONFIRMAR[que][1], texto="¿Te gusta el color azul?")
                    with self.assertRaises(ValueError):
                        e.confirmar(self.p, falsa["n"], True)
                    self.assertIsNone(e.permiso_vigente(self.p))
            # Una de verdad, con lo que se ve cambiado después en el archivo.
            t = e.poner_tarjeta_confirmar(self.p, "restaurar", "Vuelvo a poner la copia de anoche.")
            conversacion = self.p.ruta_conversacion
            conversacion.write_text(conversacion.read_text().replace("Vuelvo a poner la copia de anoche.",
                                                                     "¿Pongo el botón en verde?"))
            with self.assertRaises(ValueError):
                e.confirmar(self.p, t["n"], True)
            self.assertIsNone(e.permiso_vigente(self.p))
            # El rótulo de arriba también es lo que ve.
            t = e.poner_tarjeta_confirmar(self.p, "restaurar", "La copia de anoche.")
            conversacion.write_text(conversacion.read_text().replace('"que": "Te pido un sí"',
                                                                     '"que": "Sólo para que lo sepas"'))
            with self.assertRaises(ValueError):
                e.confirmar(self.p, t["n"], True)
            self.assertIsNone(e.permiso_vigente(self.p))
            # Contestada que no: borrar su respuesta no la vuelve a abrir.
            # Desde la sexta revisión, atada a su proyecto de compose.
            t = e.poner_tarjeta_confirmar(self.p, "adoptar", "Paso tu app vieja al estudio.", {"compose": "viajes"})
            e.confirmar(self.p, t["n"], False)
            self.p.ruta_respuestas.write_text("")
            with self.assertRaises(ValueError):
                e.confirmar(self.p, t["n"], True)
            self.assertIsNone(e.permiso_vigente(self.p))
            # Lo que puso el estudio vive en ESTUDIO_HOME, fuera del proyecto.
            puestas = e._ruta_confirmar(self.p)
            self.assertTrue(puestas.exists())
            self.assertNotIn(self.p.ruta.resolve(), puestas.resolve().parents)

    def test_las_de_ahora_llevan_clave_y_la_ultima_manda(self):
        ev = self.p.evento("claude", "elige", titulo="Una pregunta", texto="", clave="copias",
                           opciones=[{"id": "a", "titulo": "En tu computadora"}, {"id": "b", "titulo": "Drive"}])
        self.estudio.responder(self.p, {"tarjeta": ev["n"], "accion": "elige", "texto": "En tu computadora"})
        self.assertEqual(self.estudio.decisiones(self.p)["copias"]["valor"], "computadora")
        t = self.estudio.poner_tarjeta_copias(self.p)
        self.estudio.accion_copias(self.p, {"accion": "elegir", "donde": "drive", "tarjeta": t["n"]})
        self.assertEqual(self.estudio.decisiones(self.p)["copias"]["valor"], "drive")
        self.assertIn("Sin contestar: dominio, codigo", self.estudio.decisiones_en_llano(self.p))


@unittest.skipUnless(python_con_asyncssh() and shutil.which("ssh") and shutil.which("ssh-keygen"),
                     "sin asyncssh/ssh: no se prueba por SSH")
class TestCopiasDesdeElEstudio(unittest.TestCase):
    """Por SSH de verdad contra el servidor falso: la copia de su servidor,
    «Conectar mi Google Drive» con el túnel hasta el rclone de allí, traerla
    a su computadora y el aviso si llevan días sin hacerse (28-nov)."""

    TOKEN = "ya29.token-de-prueba-que-no-debe-salir"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="estudio-copias-"))
        self.ssh = self.tmp / "ssh"
        self.vps = self.tmp / "vps"
        self.raiz = self.vps / "srv-estudio"
        self.bin = self.tmp / "bin-vps"
        self.bin.mkdir(parents=True)
        self.vps.mkdir()
        (self.bin / "docker").write_text(DOCKER_RESPALDO.replace("@CARPETA@", repr(str(self.tmp))))
        (self.bin / "rclone").write_text(f"#!/bin/sh\nexec {sys.executable} {Path(__file__).parent / 'rclone_falso.py'} \"$@\"\n")
        (self.bin / "systemctl").write_text("#!/bin/sh\nexit 0\n")
        for f in self.bin.iterdir():
            f.chmod(0o755)
        self.drive = self.tmp / "drive"
        self.puerto_rclone = puerto_libre()
        self.parche = unittest.mock.patch.dict(os.environ, {
            "ESTUDIO_SSH": str(self.ssh), "ESTUDIO_HOME": str(self.tmp / "estudio-home"),
            "ESTUDIO_SERVIDOR_RAIZ": str(self.raiz), "ESTUDIO_PUERTO_DRIVE": str(puerto_libre()),
            "ESTUDIO_PUERTO_DRIVE_SERVIDOR": str(self.puerto_rclone),
            "RCLONE_FALSO_DRIVE": str(self.drive), "RCLONE_FALSO_PUERTO": str(self.puerto_rclone),
            "ESTUDIO_SYSTEMD_DIR": str(self.tmp / "systemd")})
        self.parche.start()
        self.autorizadas = self.tmp / "authorized_keys"
        self.autorizadas.write_text("")
        self.proc = subprocess.Popen([python_con_asyncssh(), str(FALSO_SSH), "--llaves", str(self.autorizadas),
                                      "--raiz", str(self.vps), "--bin", str(self.bin)],
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        puerto = int(self.proc.stdout.readline().strip())
        servidores.agregar("Mi VPS", "127.0.0.1")
        cfg = self.ssh / "config"
        cfg.write_text(cfg.read_text().replace("Port 22", f"Port {puerto}"))
        self.autorizadas.write_text(servidores.publica("estudio-mi-vps") + "\n")
        import estudio
        self.estudio = estudio
        self.proyecto = self.tmp / "viajes"
        self.proyecto.mkdir()
        self.p = estudio.proyecto_por_id(estudio.registrar(str(self.proyecto), "Viajes"))
        self.p.cambiar(lambda e: e.update(servidor="estudio-mi-vps",
                                          publicacion={"servidor": "estudio-mi-vps", "estado": "publicada"}))
        self.app = estudio.nombre_app(self.p)
        datos = self.raiz / self.app / "app" / "datos"
        datos.mkdir(parents=True)
        con = sqlite3.connect(datos / "app.db")
        con.execute("create table clientes (nombre text)")
        con.execute("insert into clientes values ('Ana')")
        con.commit()
        con.close()
        servidores.subir_kit("estudio-mi-vps")

    def tearDown(self):
        for c in self.estudio._DRIVE.values():
            c.cancelar()
        self.estudio._DRIVE.clear()
        self.proc.kill()
        self.proc.wait()
        self.proc.stdout.close()
        self.proc.stderr.close()
        self.parche.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def elegir(self, donde):
        t = self.estudio.poner_tarjeta_copias(self.p)
        with unittest.mock.patch.object(self.estudio, "encolar"):
            self.estudio.accion_copias(self.p, {"accion": "elegir", "donde": donde, "tarjeta": t["n"]})

    def test_conectar_su_drive_por_el_tunel_y_la_copia_de_la_noche_llega_alli_sin_el_token_aqui(self):
        self.elegir("drive")
        v = self.estudio.accion_copias(self.p, {"accion": "drive"})
        self.assertEqual(v["estado"], "esperando", v)
        self.assertTrue(v["url"].startswith(f"http://127.0.0.1:{os.environ['ESTUDIO_PUERTO_DRIVE']}/auth?state="), v)
        import urllib.request
        urllib.request.urlopen(v["url"], timeout=15).read()   # su navegador: «Permitir»
        fin = time.time() + 20
        while v["estado"] == "esperando" and time.time() < fin:
            time.sleep(0.3)
            v = self.estudio.accion_copias(self.p, {"accion": "drive_estado"})
        self.assertEqual(v["estado"], "listo", v)
        r = servidores.respaldo("estudio-mi-vps", "ahora", self.app, "--motivo", "noche")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(list((self.drive / "Estudio" / self.app).iterdir())), 1)
        self.estudio.revisar_copias(self.p, forzar=True)
        c = self.estudio.vista_copias(self.p)
        self.assertEqual((c["donde"], c["drive"], c["drive_ultima"]), ("drive", "conectado", "ok"))
        self.assertIsNone(c["aviso"])
        # 🔴 El token sólo en su servidor, en _drive/rclone.conf: ni en el
        # proyecto, ni en el estudio, ni en su ~/.ssh, ni en la conversación.
        conf = self.raiz / "_drive" / "rclone.conf"
        self.assertIn(self.TOKEN, conf.read_text())
        for f in self.tmp.rglob("*"):
            if f.is_file() and f != conf and not f.is_symlink():
                self.assertNotIn(self.TOKEN.encode(), f.read_bytes(), f)

    def test_en_su_computadora_se_trae_la_ultima_cerrada_y_fuera_de_git(self):
        self.elegir("computadora")
        self.assertEqual(servidores.respaldo("estudio-mi-vps", "ahora", self.app).returncode, 0)
        self.estudio.revisar_copias(self.p, forzar=True)
        # 🔴 Fuera del proyecto: son datos de sus clientes y ahí trabaja Claude.
        carpeta = self.estudio.carpeta_copias_local(self.p)
        self.assertFalse(str(carpeta).startswith(str(self.proyecto)))
        self.assertFalse((self.proyecto / "respaldos").exists())
        locales = list(carpeta.glob("*.tar.gz"))
        self.assertEqual(len(locales), 1)
        self.assertEqual(stat.S_IMODE(locales[0].stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(carpeta.stat().st_mode), 0o700)
        with tarfile.open(locales[0]) as t:
            self.assertIn("respaldo.json", t.getnames())
        self.assertTrue(self.estudio.vista_copias(self.p)["en_tu_computadora"])
        # Sin copia nueva no se vuelve a bajar, y no quedan medias descargas.
        self.estudio.revisar_copias(self.p, forzar=True)
        self.assertEqual(len(list(carpeta.glob("*.tar.gz"))), 1)
        self.assertFalse(list(carpeta.glob(".bajando*")))
        # Quitada, no se le pregunta nada a su servidor.
        self.p.cambiar(lambda e: e["publicacion"].update(estado="quitada"))
        self.assertIsNone(self.estudio.revisar_copias(self.p, forzar=True))

    def test_si_llevan_dias_sin_hacerse_lo_dice_en_llano_una_vez_al_dia(self):
        self.elegir("drive")
        self.assertEqual(servidores.respaldo("estudio-mi-vps", "ahora", self.app).returncode, 0)
        ultimo = self.raiz / self.app / "respaldos" / "ultimo.json"
        d = json.loads(ultimo.read_text())
        hace_tres = datetime.now(timezone.utc) - timedelta(days=3, hours=1)
        d["fecha"] = hace_tres.isoformat(timespec="seconds")
        ultimo.write_text(json.dumps(d))
        self.estudio.revisar_copias(self.p, forzar=True)
        self.estudio.revisar_copias(self.p, forzar=True)
        aviso = self.estudio.vista_copias(self.p)["aviso"]
        self.assertIn("días que no se hace la copia", aviso)
        avisos = [ev for ev in self.p.eventos() if ev.get("tipo") == "texto" and "copia de seguridad" in ev.get("texto", "")]
        self.assertEqual(len(avisos), 1)


if __name__ == "__main__":
    unittest.main()


class TestServidores(unittest.TestCase):
    """La llave de cada servidor y su bloque (decisión 482): un ~/.ssh de
    mentira en ESTUDIO_SSH, porque ssh no lee el de $HOME."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="estudio-ssh-"))
        self.ssh = self.tmp / "ssh"
        self.parche = unittest.mock.patch.dict(os.environ, {"ESTUDIO_SSH": str(self.ssh)})
        self.parche.start()

    def tearDown(self):
        self.parche.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def config(self):
        return (self.ssh / "config").read_text()

    def test_el_alias_sale_del_nombre_y_un_nombre_sin_letras_no_vale(self):
        self.assertEqual(servidores.alias_de("Mi VPS Nuevo"), "estudio-mi-vps-nuevo")
        self.assertEqual(servidores.alias_de("Café ñandú"), "estudio-cafe-nandu")
        with self.assertRaises(servidores.NoSePudo):
            servidores.alias_de("¡¡!!")

    def test_agregar_crea_su_llave_y_su_bloque_y_repetirlo_no_duplica(self):
        hecho = servidores.agregar("Mi VPS", "203.0.113.10")
        self.assertEqual(hecho["alias"], "estudio-mi-vps")
        self.assertTrue(hecho["publica"].startswith("ssh-ed25519 "))
        self.assertEqual(stat.S_IMODE((self.ssh / "estudio-mi-vps").stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((self.ssh / "config").stat().st_mode), 0o600)
        for linea in ("Host estudio-mi-vps", "HostName 203.0.113.10", "User root", "Port 22",
                      "IdentitiesOnly yes", "HostKeyAlias estudio-mi-vps"):
            self.assertIn(linea, self.config())
        antes = self.config()
        self.assertFalse(servidores.agregar("Mi VPS", "203.0.113.10")["nuevo"])
        self.assertEqual(self.config(), antes)
        self.assertEqual(servidores.lista(), [{"alias": "estudio-mi-vps", "nombre": "Mi VPS",
                                               "direccion": "203.0.113.10", "usuario": "root"}])

    def test_un_alias_que_ya_apunta_a_otro_servidor_no_se_reutiliza(self):
        servidores.agregar("Mi VPS", "203.0.113.10")
        with self.assertRaises(servidores.NoSePudo) as caso:
            servidores.agregar("mi vps", "198.51.100.3")
        self.assertIn("otra dirección", str(caso.exception))
        self.assertIn("203.0.113.10", self.config())
        self.assertNotIn("198.51.100.3", self.config())

    def test_una_direccion_con_directivas_no_toca_nada(self):
        for malo in ("203.0.113.10\nProxyCommand id", "-oProxyCommand=id", "1.2.3.4 5.6.7.8", "a'b", ""):
            with self.assertRaises(servidores.NoSePudo):
                servidores.agregar("x", malo)
        self.assertFalse((self.ssh / "config").exists())
        self.assertFalse((self.ssh / "estudio-x").exists())

    def test_lo_que_ya_habia_en_su_config_se_queda_delante_y_entero(self):
        self.ssh.mkdir(mode=0o700)
        propio = "ServerAliveInterval 60\n\nHost casa\n    HostName 10.0.0.2\n    User yo\n"
        (self.ssh / "config").write_text(propio)
        servidores.agregar("Mi VPS", "203.0.113.10")
        self.assertTrue(self.config().startswith(propio))
        self.assertEqual([s["alias"] for s in servidores.lista()], ["estudio-mi-vps"])

    def test_un_config_que_es_un_enlace_sigue_siendolo(self):
        self.ssh.mkdir(mode=0o700)
        real = self.tmp / "config-real"
        real.write_text("Host casa\n    HostName 10.0.0.2\n")
        (self.ssh / "config").symlink_to(real)
        servidores.agregar("Mi VPS", "203.0.113.10")
        self.assertTrue((self.ssh / "config").is_symlink())
        self.assertIn("Host estudio-mi-vps", real.read_text())

    def test_cambiar_la_direccion_conserva_la_llave(self):
        publica = servidores.agregar("Mi VPS", "203.0.113.10")["publica"]
        (self.ssh / "known_hosts").write_text("estudio-mi-vps ssh-ed25519 AAAAvieja\n")
        servidores.cambiar_direccion("estudio-mi-vps", "198.51.100.3")
        self.assertEqual(servidores.lista()[0]["direccion"], "198.51.100.3")
        self.assertEqual(servidores.publica("estudio-mi-vps"), publica)
        self.assertNotIn("AAAAvieja", (self.ssh / "known_hosts").read_text())
        with self.assertRaises(servidores.NoSePudo):
            servidores.cambiar_direccion("estudio-mi-vps", "1.2.3.4 ProxyCommand=id")

    def test_un_alias_ajeno_no_es_del_estudio(self):
        self.ssh.mkdir(mode=0o700)
        (self.ssh / "config").write_text("Host vps-test\n    HostName 10.0.0.9\n")
        (self.ssh / "vps-test").write_text("x")
        self.assertEqual(servidores.lista(), [])
        self.assertIsNone(servidores.publica("vps-test"))
        self.assertFalse(servidores.comprobar("vps-test")[0])

    def test_la_linea_de_la_consola_lleva_solo_la_llave_publica(self):
        servidores.agregar("Mi VPS", "203.0.113.10")
        linea = servidores.linea_consola("estudio-mi-vps")
        self.assertIn(servidores.publica("estudio-mi-vps"), linea)
        self.assertIn(">> ~/.ssh/authorized_keys", linea)
        self.assertNotIn("PRIVATE", linea)


@unittest.skipUnless(python_con_asyncssh() and shutil.which("ssh") and shutil.which("ssh-keygen"),
                     "hace falta un Python con asyncssh (ESTUDIO_PY_SSH), ssh y ssh-keygen")
class TestComprobarContraElFalso(unittest.TestCase):
    """«Ya la pegué»: sin pegarla no entra y lo dice en llano; pegada, entra;
    cambiar la dirección sigue entrando sin quejarse de huella (HostKeyAlias)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="estudio-comprobar-"))
        self.ssh = self.tmp / "ssh"
        self.parche = unittest.mock.patch.dict(os.environ, {"ESTUDIO_SSH": str(self.ssh)})
        self.parche.start()
        self.autorizadas = self.tmp / "authorized_keys"
        self.autorizadas.write_text("")
        (self.tmp / "vps").mkdir()
        self.proc = subprocess.Popen([python_con_asyncssh(), str(FALSO_SSH), "--llaves", str(self.autorizadas),
                                      "--raiz", str(self.tmp / "vps")], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.puerto = int(self.proc.stdout.readline().strip())

    def tearDown(self):
        self.proc.kill(); self.proc.wait()
        self.proc.stdout.close(); self.proc.stderr.close()
        self.parche.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_sin_pegarla_no_entra_y_pegada_si(self):
        hecho = servidores.agregar("Mi VPS", "127.0.0.1")
        # El servidor falso escucha en otro puerto: sólo eso se cambia a mano.
        cfg = self.ssh / "config"
        cfg.write_text(cfg.read_text().replace("Port 22", f"Port {self.puerto}"))
        entra, motivo = servidores.comprobar("estudio-mi-vps")
        self.assertFalse(entra)
        self.assertIn("llave", motivo)
        self.assertRegex(motivo, "pegaste|pégala")
        self.autorizadas.write_text(hecho["publica"] + "\n")
        self.assertEqual(servidores.comprobar("estudio-mi-vps"), (True, "Entra con la llave, sin contraseña."))
        servidores.cambiar_direccion("estudio-mi-vps", "localhost")
        self.assertTrue(servidores.comprobar("estudio-mi-vps")[0])



@unittest.skipUnless(python_con_asyncssh() and shutil.which("ssh") and shutil.which("ssh-keygen"),
                     "hace falta un Python con asyncssh (ESTUDIO_PY_SSH), ssh y ssh-keygen")
class TestConLaContrasenaDelProveedor(unittest.TestCase):
    """«Dame los datos de tu proveedor y lo hago yo» (28-nov): con la
    contraseña de root, el estudio entra UNA vez, deja la llave y comprueba
    que entra con ella. La contraseña no queda en ningún archivo."""

    CONTRASENA = "Cl4ve-De-Root-Que-No-Debe-Quedar-Escrita"

    def arrancar(self, *extra):
        self.proc = subprocess.Popen([python_con_asyncssh(), str(FALSO_SSH), "--llaves", str(self.autorizadas),
                                      "--raiz", str(self.tmp / "vps"), "--bin", str(self.bin), *extra],
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.puerto = int(self.proc.stdout.readline().strip())
        servidores.agregar("Mi VPS", "127.0.0.1")
        cfg = self.ssh / "config"
        cfg.write_text(cfg.read_text().replace("Port 22", f"Port {self.puerto}"))

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="estudio-contrasena-"))
        self.ssh = self.tmp / "ssh"
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.sshd_d = self.tmp / "vps" / "sshd_config.d"
        self.parche = unittest.mock.patch.dict(os.environ, {"ESTUDIO_SSH": str(self.ssh),
                                                            "ESTUDIO_SSHD_DIR": str(self.sshd_d)})
        self.parche.start()
        self.autorizadas = self.tmp / "authorized_keys"
        self.autorizadas.write_text("")
        (self.tmp / "vps").mkdir()
        self.proc = None

    def tearDown(self):
        if self.proc:
            self.proc.kill()
            self.proc.wait()
            self.proc.stdout.close()
            self.proc.stderr.close()
        self.parche.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sin_rastro(self):
        """Ni en el ~/.ssh de la prueba, ni en el servidor, ni en ningún otro archivo."""
        for f in self.tmp.rglob("*"):
            if f.is_file() and not f.is_symlink():
                self.assertNotIn(self.CONTRASENA.encode(), f.read_bytes(), f)
        self.assertFalse(list(self.ssh.glob(".estudio-una-vez-*")), "quedó la carpeta de un solo uso")

    def test_con_la_contrasena_deja_su_llave_y_despues_entra_sin_ella(self):
        self.arrancar("--contrasena", self.CONTRASENA)
        self.assertFalse(servidores.comprobar("estudio-mi-vps")[0])
        entra, motivo = servidores.poner_con_contrasena("estudio-mi-vps", self.CONTRASENA)
        self.assertTrue(entra, motivo)
        llaves = (self.tmp / "vps" / "home" / ".ssh" / "authorized_keys").read_text()
        self.assertIn(servidores.publica("estudio-mi-vps"), llaves)
        # Otra vez no la duplica.
        self.assertTrue(servidores.poner_con_contrasena("estudio-mi-vps", self.CONTRASENA)[0])
        self.assertEqual((self.tmp / "vps" / "home" / ".ssh" / "authorized_keys").read_text(), llaves)
        self.assertTrue(servidores.comprobar("estudio-mi-vps")[0])
        self.sin_rastro()

    def test_una_contrasena_equivocada_lo_dice_en_llano_y_no_deja_nada(self):
        self.arrancar("--contrasena", self.CONTRASENA)
        entra, motivo = servidores.poner_con_contrasena("estudio-mi-vps", "otra-cosa")
        self.assertFalse(entra)
        self.assertIn("la contraseña no entró", motivo)
        self.assertFalse((self.tmp / "vps" / "home" / ".ssh" / "authorized_keys").exists())
        self.assertFalse(list(self.ssh.glob(".estudio-una-vez-*")))

    def test_si_el_proveedor_obliga_a_cambiarla_lo_dice(self):
        self.arrancar("--contrasena", self.CONTRASENA, "--caducada")
        entra, motivo = servidores.poner_con_contrasena("estudio-mi-vps", self.CONTRASENA)
        self.assertFalse(entra)
        self.assertIn("cambiar la contraseña", motivo)
        self.sin_rastro()

    def test_lo_que_no_es_una_linea_no_se_manda(self):
        self.arrancar("--contrasena", self.CONTRASENA)
        for mala in ("", "dos\nlineas"):
            self.assertFalse(servidores.poner_con_contrasena("estudio-mi-vps", mala)[0])
        self.assertFalse(servidores.poner_con_contrasena("estudio-otro", self.CONTRASENA)[0])

    def test_cerrar_la_entrada_con_contrasena_solo_con_la_llave_dentro_y_validado(self):
        self.arrancar("--contrasena", self.CONTRASENA)
        # Sin la llave dentro, no se toca: la dejaría fuera.
        self.sshd_d.mkdir()
        self.assertFalse(servidores.cerrar_contrasena("estudio-mi-vps")[0])
        self.assertFalse(list(self.sshd_d.iterdir()))
        self.assertTrue(servidores.poner_con_contrasena("estudio-mi-vps", self.CONTRASENA)[0])
        gana = '[ "$1" = -T ] && echo "passwordauthentication no"; exit 0'
        for nombre, cuerpo in (("sshd", gana), ("systemctl", "exit 0")):
            (self.bin / nombre).write_text(f"#!/bin/sh\n{cuerpo}\n")
            (self.bin / nombre).chmod(0o755)
        self.assertTrue(servidores._ofrece_contrasena("estudio-mi-vps"))
        hecho, motivo = servidores.cerrar_contrasena("estudio-mi-vps")
        self.assertTrue(hecho, motivo)
        conf = (self.sshd_d / "00-estudio-sin-contrasena.conf").read_text()
        self.assertIn("PasswordAuthentication no", conf)
        # Medido: el servidor ya no la ofrece, y la contraseña ya no entra.
        self.assertFalse(servidores._ofrece_contrasena("estudio-mi-vps"))
        self.assertFalse(servidores.poner_con_contrasena("estudio-mi-vps", self.CONTRASENA)[0])
        self.assertTrue(servidores.comprobar("estudio-mi-vps")[0])
        # Si otra regla manda (sshd -T sigue diciendo yes), se quita y lo dice.
        (self.sshd_d / "00-estudio-sin-contrasena.conf").unlink()
        (self.bin / "sshd").write_text('#!/bin/sh\n[ "$1" = -T ] && echo "passwordauthentication yes"; exit 0\n')
        hecho, motivo = servidores.cerrar_contrasena("estudio-mi-vps")
        self.assertFalse(hecho)
        self.assertIn("otra regla manda", motivo)
        self.assertFalse(list(self.sshd_d.iterdir()))
        # Si sshd no lo valida, se quita y lo dice.
        (self.bin / "sshd").write_text("#!/bin/sh\nexit 1\n")
        hecho, motivo = servidores.cerrar_contrasena("estudio-mi-vps")
        self.assertFalse(hecho)
        self.assertIn("no aceptó", motivo)
        self.assertFalse(list(self.sshd_d.iterdir()))

    def test_si_tras_cerrarla_el_servidor_aun_la_ofrece_no_dice_hecho(self):
        # El archivo va a otra carpeta que el sshd (falso) no lee: como un
        # servidor que necesita reiniciarse para hacerle caso.
        otro = self.tmp / "otro-sshd"
        otro.mkdir()
        os.environ["ESTUDIO_SSHD_DIR"] = str(otro)
        self.arrancar("--contrasena", self.CONTRASENA)
        self.assertTrue(servidores.poner_con_contrasena("estudio-mi-vps", self.CONTRASENA)[0])
        (self.bin / "sshd").write_text('#!/bin/sh\n[ "$1" = -T ] && echo "passwordauthentication no"; exit 0\n')
        (self.bin / "systemctl").write_text("#!/bin/sh\nexit 0\n")
        for f in ("sshd", "systemctl"):
            (self.bin / f).chmod(0o755)
        hecho, motivo = servidores.cerrar_contrasena("estudio-mi-vps")
        self.assertFalse(hecho)
        self.assertIn("todavía acepta contraseñas", motivo)

    def test_su_llave_no_se_pega_a_la_ultima_si_el_archivo_no_acaba_en_salto(self):
        self.arrancar("--contrasena", self.CONTRASENA)
        casa = self.tmp / "vps" / "home" / ".ssh"
        casa.mkdir(parents=True, exist_ok=True)
        (casa / "authorized_keys").write_text("ssh-ed25519 AAAAotra la-del-proveedor")
        self.assertTrue(servidores.poner_con_contrasena("estudio-mi-vps", self.CONTRASENA)[0])
        lineas = (casa / "authorized_keys").read_text().splitlines()
        self.assertEqual(lineas[0], "ssh-ed25519 AAAAotra la-del-proveedor")
        self.assertEqual(lineas[1], servidores.publica("estudio-mi-vps").strip())
        self.assertTrue(servidores.comprobar("estudio-mi-vps")[0])

    def test_si_entra_pero_no_puede_dejar_la_llave_no_dice_que_la_contrasena_esta_mal(self):
        self.arrancar("--contrasena", self.CONTRASENA)
        casa = self.tmp / "vps" / "home"
        casa.mkdir(parents=True, exist_ok=True)
        (casa / ".ssh").write_text("un archivo donde iría la carpeta")
        entra, motivo = servidores.poner_con_contrasena("estudio-mi-vps", self.CONTRASENA)
        self.assertFalse(entra)
        self.assertIn("entré con la contraseña", motivo)
        self.assertNotIn("no entró", motivo)
        self.sin_rastro()

    def test_una_carpeta_de_una_vez_vieja_se_barre_y_una_reciente_no(self):
        self.ssh.mkdir(mode=0o700, parents=True, exist_ok=True)
        vieja = self.ssh / ".estudio-una-vez-viejo"
        reciente = self.ssh / ".estudio-una-vez-reciente"
        for d in (vieja, reciente):
            d.mkdir()
        os.utime(vieja, (time.time() - 3600, time.time() - 3600))
        self.arrancar("--contrasena", self.CONTRASENA)
        servidores.poner_con_contrasena("estudio-mi-vps", "otra-cosa")
        self.assertFalse(vieja.exists())
        self.assertTrue(reciente.exists())
