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
import unittest.mock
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
        propio = {**self.config(), "secrets": {"s": {"file": f"{dentro}/clave"}},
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
        lim = revisar_compose.limites(c, "demo", "256m", "0.5", red="web")
        self.assertEqual(lim["services"]["web"]["networks"]["web"], {"aliases": ["estudio-demo"]})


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
