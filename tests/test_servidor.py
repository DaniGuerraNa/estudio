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

import http.server
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SERVIDOR = RAIZ / "servidor"
ENVOLTORIO = RAIZ / "herramientas" / "servidor.sh"
FALSO_SSH = Path(__file__).resolve().parent / "servidor_ssh_falso.py"
sys.path.insert(0, str(SERVIDOR))
import revisar_compose  # noqa: E402

DOCKER_FALSO = r'''#!/usr/bin/env python3
# Un docker que no hace nada: apunta lo que se le pide y da un compose resuelto.
import json, os, sys
args = sys.argv[1:]
with open(@LOG@, "a") as f:
    f.write(" ".join(args) + "\n")
if args[:1] == ["--version"]:
    print("Docker version 0-falso"); sys.exit(0)
if args[:1] == ["ps"]:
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
            "networks": {"default": {"name": "x_default"}}}))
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
        lim = revisar_compose.limites(c, "demo", "256m", "0.5", red="web")
        self.assertEqual(lim["services"]["web"]["networks"]["web"], {"aliases": ["estudio-demo"]})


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
                        "GIT_AUTHOR_EMAIL": "p@x", "GIT_COMMITTER_NAME": "Prueba", "GIT_COMMITTER_EMAIL": "p@x"}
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

    def test_de_la_llave_al_push_al_env_y_a_quitar(self):
        # Entrar con la llave, sin contraseña, como lo comprueba el hub.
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
        # Poner un valor sin terminal ni tmux no se hace a ciegas.
        self.assertNotEqual(self.s("env", "pedidos", "poner", "API_KEY", entrada="x\n").returncode, 0)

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

    def test_sin_la_llave_no_se_entra(self):
        otra = self.tmp / "otra"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(otra)], check=True)
        r = correr(["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "IdentitiesOnly=yes",
                    "-i", str(otra), "-p", str(self.puerto), "root@127.0.0.1", "true"], self.entorno)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Permission denied", r.stderr)


if __name__ == "__main__":
    unittest.main()
