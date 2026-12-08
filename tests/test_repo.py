"""Subir los cambios a su repositorio (0.17): el botón es suyo, no de Claude.

Con git de verdad y un repositorio «bare» en el disco como remoto: nunca un
push a GitHub. Los fallos se provocan como pasan de verdad —otro clon que
sube antes, un gancho que contesta lo que contesta GitHub con una rama
protegida, un servidor http que pide usuario, un ssh que no acepta la llave—
y se mira qué le dice el estudio a quien no programa.
"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "herramientas"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import estudio  # noqa: E402
import repo  # noqa: E402
from test_estudio import ConServidor, esperar  # noqa: E402

YO = {"GIT_AUTHOR_NAME": "Ana", "GIT_AUTHOR_EMAIL": "ana@ejemplo.org",
      "GIT_COMMITTER_NAME": "Ana", "GIT_COMMITTER_EMAIL": "ana@ejemplo.org"}


def ejecutable(ruta: Path, texto: str) -> Path:
    ruta.write_text(texto)
    ruta.chmod(ruta.stat().st_mode | stat.S_IEXEC)
    return ruta


class ConRepos(unittest.TestCase):
    """Un proyecto con un commit y un remoto bare vacío, sin la configuración
    de git de quien corre las pruebas (sus credenciales no entran)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="estudio-repo-"))
        global_ = self.tmp / "gitconfig"
        global_.write_text("[user]\n\tname = Ana\n\temail = ana@ejemplo.org\n[init]\n\tdefaultBranch = main\n")
        self.entorno = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(global_), "GIT_CONFIG_NOSYSTEM": "1",
                                                    "ESTUDIO_GH": str(self.tmp / "no-hay-gh")})
        self.entorno.start()
        repo._RESUMENES.clear()
        self.remoto = self.tmp / "remoto.git"
        self.g("init", "-q", "--bare", "-b", "main", str(self.remoto), cwd=self.tmp)
        self.app = self.tmp / "app"
        self.app.mkdir()
        self.g("init", "-q", "-b", "main")
        (self.app / ".gitignore").write_text(estudio.GITIGNORE)
        (self.app / "index.html").write_text("<h1>Pedidos</h1>\n")
        self.g("add", "-A")
        self.g("commit", "-q", "-m", "Iteración 1: el cliente hace un pedido")

    def tearDown(self):
        self.entorno.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def g(self, *args, cwd=None):
        r = subprocess.run(["git", *args], cwd=cwd or self.app, capture_output=True, text=True, env={**os.environ, **YO})
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def conectar(self):
        self.g("remote", "add", "origin", f"file://{self.remoto}")

    def cambio(self, nombre="app.py", texto="print('hola')\n", mensaje="Un cambio"):
        (self.app / nombre).write_text(texto)
        self.g("add", "-A")
        self.g("commit", "-q", "-m", mensaje)

    def en_remoto(self, rama="main"):
        r = subprocess.run(["git", "--git-dir", str(self.remoto), "rev-parse", "--verify", "--quiet", rama],
                           capture_output=True, text=True)
        return r.stdout.strip() or None


class TestMirarYSubir(ConRepos):
    def test_antes_de_subir_dice_cuantos_cambios_a_donde_y_lo_que_falta_por_guardar(self):
        self.conectar()
        self.cambio(mensaje="Iteración 2: el panel de pedidos")
        (self.app / "nuevo.css").write_text("h1{}\n")
        v = repo.mirar(self.app)
        self.assertEqual(v["remoto"]["donde"], "la carpeta remoto")
        self.assertEqual(v["remoto"]["rama"], "main")
        self.assertTrue(v["rama_nueva"])
        self.assertEqual(v["por_subir"], 2)
        self.assertEqual(v["commits"], ["Iteración 2: el panel de pedidos", "Iteración 1: el cliente hace un pedido"])
        self.assertEqual((v["sin_guardar"], v["archivos"]), (1, ["nuevo.css"]))
        self.assertIsNone(v["fallo"])
        self.assertEqual(v["secretos"], [])

    def test_sube_lo_guardado_y_la_rama_queda_siguiendo_al_remoto(self):
        self.conectar()
        r = repo.subir(self.app)
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["subidos"], r["rama"]), (1, "main"))
        self.assertEqual(self.en_remoto(), self.g("rev-parse", "HEAD"))
        self.assertEqual(self.g("config", "--get", "branch.main.remote"), "origin")
        # La segunda vez cuenta contra lo que ya está allí.
        self.cambio()
        self.assertEqual(repo.mirar(self.app)["por_subir"], 1)
        self.assertEqual(repo.subir(self.app)["subidos"], 1)
        self.assertEqual(repo.mirar(self.app)["por_subir"], 0)
        self.assertEqual(repo.subir(self.app)["subidos"], 0)

    def test_guardar_hace_un_commit_con_su_mensaje_y_luego_se_sube(self):
        self.conectar()
        (self.app / "pedido.py").write_text("PEDIDOS = []\n")
        r = repo.guardar(self.app, "  Guardar   los pedidos  ", YO)
        self.assertEqual(r, {"ok": True, "guardados": 1})
        self.assertEqual(self.g("log", "-1", "--format=%s"), "Guardar los pedidos")
        self.assertEqual(repo.mirar(self.app)["sin_guardar"], 0)
        with self.assertRaisesRegex(ValueError, "Escribe"):
            (self.app / "otro.py").write_text("x = 1\n")
            repo.guardar(self.app, "   ", YO)

    def test_el_mensaje_propuesto_se_entiende(self):
        self.assertEqual(repo.mensaje_propuesto(["a/index.html", "b/app.py"]), "Cambios en index.html, app.py")
        self.assertEqual(repo.mensaje_propuesto(["1", "2", "3", "4", "5"], "1 · Pedidos"),
                         "1 · Pedidos: cambios en 1, 2, 3 y 2 más")


class TestConectar(ConRepos):
    def test_sin_remoto_no_sube_y_conectar_lo_pone_como_origin(self):
        v = repo.mirar(self.app)
        self.assertIsNone(v["remoto"])
        with self.assertRaisesRegex(ValueError, "no está conectado"):
            repo.subir(self.app)
        r = repo.conectar(self.app, f"file://{self.remoto}")
        self.assertEqual(r["donde"], "la carpeta remoto")
        self.assertEqual(self.g("remote", "get-url", "origin"), f"file://{self.remoto}")
        with self.assertRaisesRegex(ValueError, "ya está conectado"):
            repo.conectar(self.app, f"file://{self.remoto}")

    def test_la_direccion_de_la_pagina_de_github_tambien_vale(self):
        self.assertEqual(repo.normalizar_url("https://github.com/ana/pedidos"), "https://github.com/ana/pedidos.git")
        self.assertEqual(repo.normalizar_url("https://github.com/ana/pedidos/tree/main/"), "https://github.com/ana/pedidos.git")
        self.assertEqual(repo.nombre_del_repo("git@github.com:ana/pedidos.git"), "GitHub · ana/pedidos")

    def test_no_conecta_una_direccion_con_contrasena_ni_algo_que_git_leeria_como_opcion(self):
        malas = ["https://ana:ghp_secreto@github.com/ana/pedidos.git", "--upload-pack=touch /tmp/x",
                 "-oProxyCommand=id", "https://github.com/ana/pedidos.git; rm -rf ~", "ext::sh -c id",
                 "https://github.com/a b", ""]
        for mala in malas:
            with self.assertRaises(ValueError, msg=mala):
                repo.conectar(self.app, mala)
        self.assertEqual(self.g("remote"), "")

    def test_nunca_se_ensena_una_contrasena_que_ya_estuviera_en_la_direccion(self):
        self.assertEqual(repo.url_visible("https://ana:ghp_x@github.com/ana/p.git"), "https://github.com/ana/p.git")


class TestFallos(ConRepos):
    def test_si_el_repositorio_tiene_cambios_que_aqui_no_estan_se_para_y_no_fuerza(self):
        self.conectar()
        repo.subir(self.app)
        otro = self.tmp / "otro"
        self.g("clone", "-q", f"file://{self.remoto}", str(otro), cwd=self.tmp)
        (otro / "suyo.txt").write_text("de otra persona\n")
        self.g("add", "-A", cwd=otro)
        self.g("commit", "-q", "-m", "Lo de otra persona", cwd=otro)
        self.g("push", "-q", "origin", "main", cwd=otro)
        suyo = self.en_remoto()
        self.cambio()
        # Antes de intentarlo ya lo sabe (pregunta al remoto al mirar).
        v = repo.mirar(self.app)
        self.assertEqual(v["por_bajar"], 1)
        self.assertEqual(v["fallo"]["tipo"], "remoto-adelantado")
        # Y si se intenta igual, no se pisa nada.
        r = repo.subir(self.app)
        self.assertFalse(r["ok"])
        self.assertEqual(r["fallo"]["tipo"], "remoto-adelantado")
        self.assertIn("No se sube encima a la fuerza", r["fallo"]["texto"])
        self.assertIn("rejected", r["fallo"]["detalle"])
        self.assertEqual(self.en_remoto(), suyo)

    def test_rama_protegida_con_lo_que_contesta_github(self):
        self.conectar()
        ejecutable(self.remoto / "hooks" / "pre-receive", "#!/bin/sh\n"
                   "echo 'error: GH006: Protected branch update failed for refs/heads/main.' >&2\n"
                   "echo 'error: Changes must be made through a pull request.' >&2\nexit 1\n")
        r = repo.subir(self.app)
        self.assertFalse(r["ok"])
        self.assertEqual(r["fallo"]["tipo"], "rama-protegida")
        self.assertIn("pull request", r["fallo"]["texto"])
        self.assertIsNone(self.en_remoto())

    def test_sin_usuario_por_https_lo_dice_en_llano_sin_quedarse_esperando(self):
        class PideUsuario(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="git"')
                self.send_header("Content-Length", "0")
                self.end_headers()
            do_POST = do_GET

            def log_message(self, *a):
                pass
        srv = ThreadingHTTPServer(("127.0.0.1", 0), PideUsuario)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            self.g("remote", "add", "origin", f"http://127.0.0.1:{srv.server_address[1]}/ana/pedidos.git")
            antes = time.time()
            v = repo.mirar(self.app)
            self.assertLess(time.time() - antes, 30)
            self.assertEqual(v["fallo"]["tipo"], "sin-credenciales")
            self.assertIn("tu usuario guardado", v["fallo"]["texto"])
            r = repo.subir(self.app)
            self.assertEqual(r["fallo"]["tipo"], "sin-credenciales")
            self.assertFalse(r["fallo"]["conectar_github"])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_una_llave_que_el_servidor_no_acepta_por_ssh(self):
        ssh = ejecutable(self.tmp / "ssh", "#!/bin/sh\necho 'git@ejemplo.org: Permission denied (publickey).' >&2\n"
                                           "exit 255\n")
        self.g("remote", "add", "origin", "git@ejemplo.org:ana/pedidos.git")
        with mock.patch.dict(os.environ, {"GIT_SSH_COMMAND": str(ssh)}):
            r = repo.subir(self.app)
        self.assertEqual(r["fallo"]["tipo"], "sin-credenciales")
        self.assertIn("llave", r["fallo"]["texto"])

    def test_no_guarda_ni_sube_lo_que_parece_una_contrasena(self):
        self.conectar()
        (self.app / ".gitignore").write_text("")
        (self.app / ".env").write_text("CLAVE=secreta\n")
        with self.assertRaisesRegex(ValueError, r"\.env parece una contraseña"):
            repo.guardar(self.app, "Todo", YO)
        self.assertEqual(self.g("log", "--format=%s"), "Iteración 1: el cliente hace un pedido")
        # Si se coló en un commit sin subir, tampoco sale.
        self.g("add", "-A")
        self.g("commit", "-q", "-m", "Se coló")
        self.assertEqual(repo.mirar(self.app)["secretos"], [".env"])
        r = repo.subir(self.app)
        self.assertEqual(r["fallo"]["tipo"], "secreto")
        self.assertIsNone(self.en_remoto())
        # .env.ejemplo es la plantilla, y ésa sí va.
        self.assertFalse(repo.parece_secreto(".env.ejemplo"))
        self.assertTrue(repo.parece_secreto("config/llave.pem"))

    def test_nunca_se_sube_a_la_fuerza(self):
        import inspect
        fuente = inspect.getsource(repo)
        for forzar in ("--force", "-f\"", "'-f'", "+HEAD", "+refs"):
            self.assertNotIn(forzar, fuente.replace("Nunca `--force`", "").replace("nada de `--force`", ""))

    def test_lo_que_dice_git_se_explica_para_quien_no_programa(self):
        casos = {
            "To https://github.com/a/b.git\n ! [rejected]        main -> main (fetch first)": "remoto-adelantado",
            " ! [rejected]        main -> main (non-fast-forward)": "remoto-adelantado",
            "remote: error: GH006: Protected branch update failed for refs/heads/main.": "rama-protegida",
            "remote: GitLab: You are not allowed to push code to protected branches on this project.": "rama-protegida",
            "fatal: could not read Username for 'https://github.com': terminal prompts disabled": "sin-credenciales",
            "remote: Invalid username or password.\nfatal: Authentication failed for 'https://github.com/a/b.git/'": "sin-credenciales",
            "remote: Permission to ana/b.git denied to luis.\nfatal: unable to access '…': The requested URL returned error: 403": "sin-permiso",
            "remote: Repository not found.\nfatal: repository 'https://github.com/a/b.git/' not found": "no-encontrado",
            "fatal: unable to access 'https://github.com/a/b.git/': Could not resolve host: github.com": "sin-conexion",
            "remote: error: GH001: Large files detected. You may want to try Git Large File Storage": "archivo-grande",
            "algo que nadie ha visto": "otro",
        }
        for salida, tipo in casos.items():
            f = repo.explicar(salida, "https://github.com/a/b.git")
            self.assertEqual(f["tipo"], tipo, salida)
            self.assertTrue(f["titulo"] and f["texto"] and f["pasos"], salida)
            self.assertNotIn("fetch", f["texto"] + " ".join(f["pasos"]))


class TestGitHub(ConRepos):
    def gh_falso(self):
        """Un `gh` que se porta como el 2.45 medido el 8-dic: sin terminal,
        el código y el enlace por stderr, y espera a que lo autoricen."""
        marca = self.tmp / "autorizado"
        return ejecutable(self.tmp / "gh", f"""#!/bin/sh
if [ "$1 $2" = "auth status" ]; then [ -f {marca} ] && exit 0; echo 'You are not logged into any GitHub hosts.' >&2; exit 1; fi
if [ "$1 $2" = "auth login" ]; then
  echo '! First copy your one-time code: AB12-CD34' >&2
  echo 'Open this URL to continue in your web browser: https://github.com/login/device' >&2
  while [ ! -f {marca} ]; do sleep 0.1; done; exit 0
fi
exit 2
"""), marca

    def test_sin_gh_no_promete_un_boton_que_no_funcionaria(self):
        f = repo.fallo("fatal: could not read Username for 'https://github.com': terminal prompts disabled",
                       "https://github.com/ana/pedidos.git")
        self.assertEqual(f["gh"], "no-instalado")
        self.assertFalse(f["conectar_github"])
        self.assertIn("«gh»", " ".join(f["pasos"]))
        self.assertNotIn("botón de abajo", " ".join(f["pasos"]))

    def test_con_gh_ofrece_conectar_con_un_codigo_y_la_sesion_la_guarda_gh(self):
        gh, marca = self.gh_falso()
        with mock.patch.dict(os.environ, {"ESTUDIO_GH": str(gh)}):
            f = repo.fallo("fatal: could not read Username for 'https://github.com': terminal prompts disabled",
                           "https://github.com/ana/pedidos.git")
            self.assertTrue(f["conectar_github"])
            entrar = repo.EntrarEnGitHub()
            try:
                v = entrar.empezar()
                self.assertEqual((v["codigo"], v["url"]), ("AB12-CD34", "https://github.com/login/device"))
                self.assertTrue(v["esperando"])
                self.assertFalse(v["conectado"])
                marca.touch()
                esperar(lambda: entrar.vista()["conectado"])
            finally:
                entrar.parar()
            # Con sesión, git le pide la contraseña a gh sólo en esa orden.
            [c] = repo.config_credenciales("https://github.com/ana/pedidos.git")
            self.assertEqual(c, f"credential.https://github.com.helper=!{gh} auth git-credential")
            self.assertEqual(repo.config_credenciales(f"file://{self.remoto}"), [])

    def test_la_ruta_de_gh_va_entrecomillada_en_el_ayudante(self):
        rara = self.tmp / "con espacio; y punto"
        rara.mkdir()
        gh = ejecutable(rara / "gh", "#!/bin/sh\nexit 0\n")
        with mock.patch.dict(os.environ, {"ESTUDIO_GH": str(gh)}):
            [c] = repo.config_credenciales("https://github.com/ana/pedidos.git")
        self.assertIn(f"!'{gh}' auth git-credential", c)


class TestBotonEnElEstudio(ConServidor):
    """Por HTTP, contra el estudio de verdad: el botón es suyo."""

    def setUp(self):
        self.base_git = Path(tempfile.mkdtemp(prefix="estudio-git-"))
        (self.base_git / "gitconfig").write_text("[user]\n\tname = Ana\n\temail = ana@ejemplo.org\n")
        self.EXTRA = {"GIT_CONFIG_GLOBAL": str(self.base_git / "gitconfig"), "GIT_CONFIG_NOSYSTEM": "1",
                      "ESTUDIO_GH": str(self.base_git / "no-hay-gh")}
        with mock.patch.dict(os.environ, self.EXTRA):
            super().setUp()
        self.remoto = self.base_git / "remoto.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.remoto)], check=True)

    def tearDown(self):
        super().tearDown()
        shutil.rmtree(self.base_git, ignore_errors=True)

    def repo(self, accion, cabeceras=None, **datos):
        codigo, cuerpo = self.srv.post(self.api("repo"), {"accion": accion, **datos}, cabeceras)
        return codigo, json.loads(cuerpo or b"{}")

    def test_el_boton_solo_vale_desde_la_pagina_del_estudio(self):
        """Sin `Origin` podría ser una orden de Claude fingiendo el clic."""
        for cabeceras in ({"Origin": "http://malo.ejemplo"}, {"Origin": "null"}, {"Origin": ""}):
            codigo, _ = self.repo("subir", cabeceras)
            self.assertEqual(codigo, 403, cabeceras)
        codigo, _ = self.srv.peticion("POST", self.api("repo"), {"accion": "conectar", "url": f"file://{self.remoto}"})
        self.assertEqual(codigo, 403)
        r = subprocess.run(["git", "-C", str(self.tmp / "app"), "remote"], capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "")

    def test_conectar_guardar_y_subir_de_punta_a_punta(self):
        codigo, v = self.repo("mirar")
        self.assertEqual(codigo, 200, v)
        self.assertIsNone(v["remoto"])
        codigo, r = self.repo("conectar", url=f"file://{self.remoto}")
        self.assertEqual(codigo, 200, r)
        (self.tmp / "app" / "pedidos.html").write_text("<h1>Pedidos</h1>\n")
        codigo, v = self.repo("mirar")
        self.assertEqual(v["sin_guardar"], 1)
        self.assertEqual(v["propuesta"], "Cambios en pedidos.html")
        codigo, r = self.repo("guardar", mensaje=v["propuesta"])
        self.assertEqual((codigo, r), (200, {"ok": True, "guardados": 1}))
        codigo, v = self.repo("mirar")
        self.assertEqual(v["por_subir"], 2)  # el del proyecto nuevo y éste
        codigo, r = self.repo("subir")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["subidos"], 2)
        avisos = [e["texto"] for e in self.eventos() if e["tipo"] == "aviso"]
        self.assertIn("⬆️ Subiste 2 cambios a la carpeta remoto (rama main).", avisos)
        self.assertEqual(self.estado()["repo"]["por_subir"], 0)
        # Nada de esto gasta modelo.
        self.assertEqual(self.srv.llamadas(), [])
        # Lo del estudio que es conversación no viaja al repositorio.
        r = subprocess.run(["git", "--git-dir", str(self.remoto), "ls-tree", "-r", "--name-only", "main"],
                           capture_output=True, text=True)
        self.assertNotIn("estudio/conversacion.jsonl", r.stdout)
        self.assertIn("pedidos.html", r.stdout)

    def test_no_guarda_mientras_claude_trabaja(self):
        (self.tmp / "app" / "a.txt").write_text("x\n")
        self.proyecto.cambiar(lambda e: e.update(turno={"pid": 0, "desde": estudio.ahora()}))
        codigo, r = self.repo("guardar", mensaje="Algo")
        self.assertEqual(codigo, 400)
        self.assertIn("Claude está trabajando", r["error"])


class TestClaudeSabeDelBoton(unittest.TestCase):
    def test_sus_instrucciones_le_dicen_que_use_el_boton_y_no_que_no_puede(self):
        texto = estudio.reglas_del_estudio(estudio.Proyecto(Path(tempfile.gettempdir()) / "x"))
        self.assertIn("«⬆️ Subir cambios al repo»", texto)
        self.assertIn("no le digas que no puedes", texto)
        skill = (RAIZ / "skills" / "estudio" / "SKILL.md").read_text()
        self.assertIn("Subir cambios al repo", skill)

    def test_el_aviso_de_un_git_push_negado_le_senala_su_boton(self):
        for orden in ("git push origin main", "git push", "cd app && git push -u origin main", "git -C . push"):
            aviso = estudio.aviso_de_permiso({"tool_name": "Bash", "tool_input": {"command": orden}})
            self.assertIn("Subir cambios al repo", aviso, orden)
            self.assertIsNone(estudio.permiso_de({"tool_name": "Bash", "tool_input": {"command": orden}}))

    def test_claude_sigue_sin_poder_hacer_push(self):
        a = estudio.ajustes_turno()
        self.assertIn("Bash(git push:*)", a["permissions"]["deny"])
        self.assertFalse(any("push" in x for x in a["permissions"]["allow"]))
        self.assertFalse(estudio.concedible("git push origin main"))
        # Lo nuevo que puede hacer es local o de sólo leer.
        for regla in ("Bash(git fetch:*)", "Bash(git pull --no-rebase:*)", "Bash(git merge:*)", "Bash(git switch -c:*)"):
            self.assertIn(regla, estudio.PERMITIDOS)


if __name__ == "__main__":
    unittest.main()
