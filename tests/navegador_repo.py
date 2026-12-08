"""El botón «Subir cambios al repo» (0.17) en un navegador de verdad.

No va en la suite normal porque necesita Playwright:

    python tests/navegador_repo.py [carpeta-de-capturas]

A 1280 y 390 px: conectar el proyecto (una dirección con contraseña se
rechaza), guardar lo que falta con el mensaje propuesto, su sí y «Subido»;
luego otra persona sube antes (se para y no fuerza, y «Que Claude me guíe» lo
deja en el chat) y una rama protegida como la contesta GitHub. Con el
`claude` falso, un ESTUDIO_HOME temporal, git sin la configuración de quien
lo corre y un remoto bare en el disco: nunca GitHub. Falla si hay un error de
consola (salvo el 400 esperado), de página o un desbordamiento horizontal.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

WT = Path(__file__).resolve().parent.parent
SALIDA = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="estudio-capturas-repo-"))
SALIDA.mkdir(parents=True, exist_ok=True)
ESTUDIO = WT / "herramientas" / "estudio.py"
FALSO = WT / "tests" / "claude_falso.py"


def libre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


tmp = Path(tempfile.mkdtemp(prefix="estudio-nav-repo-"))
(tmp / "gitconfig").write_text("[user]\n\tname = Ana\n\temail = ana@ejemplo.org\n")
puerto = libre()
env = dict(os.environ, ESTUDIO_HOME=str(tmp / "home"), ESTUDIO_CLAUDE=str(FALSO), FALSO_LOG=str(tmp / "falso.jsonl"),
           GIT_CONFIG_GLOBAL=str(tmp / "gitconfig"), GIT_CONFIG_NOSYSTEM="1", ESTUDIO_GH=str(tmp / "no-hay-gh"))


def orden(*a):
    r = subprocess.run([sys.executable, str(ESTUDIO), *a], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def git(ruta, *a):
    r = subprocess.run(["git", *a], cwd=ruta, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout


errores = []
srv = subprocess.Popen([sys.executable, str(ESTUDIO), "servir", "--puerto", str(puerto)], env=env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(100):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{puerto}/api/salud", timeout=1)
            break
        except OSError:
            time.sleep(0.1)
    with sync_playwright() as pw:
        nav = pw.chromium.launch()
        for ancho, alto in ((1280, 900), (390, 844)):
            ruta = tmp / f"app-{ancho}"
            pid = orden("nuevo", str(ruta), "--nombre", f"Pedidos {ancho}")
            (ruta / "estudio" / "paginas").mkdir(parents=True, exist_ok=True)
            (ruta / "estudio" / "paginas" / "maqueta.html").write_text("<h2>Maqueta</h2><div class='responder'></div>")
            orden("pagina", "--proyecto", str(ruta), "--id", "maqueta", "--titulo", "Maqueta", "--icono", "📱", "--grupo", "Iteración 1")
            orden("iteracion", "--proyecto", str(ruta), "--titulo", "1 · El cliente hace un pedido", "--etapa", "construir")
            remoto = tmp / f"remoto-{ancho}.git"
            subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remoto)], check=True)
            (ruta / "pedidos.html").write_text("<h1>Pedidos</h1>\n")
            (ruta / "estilos.css").write_text("h1{}\n")

            ctx = nav.new_context(viewport={"width": ancho, "height": alto})
            pg = ctx.new_page()
            # El 400 de la dirección con contraseña es el rechazo que se prueba.
            pg.on("console", lambda m: errores.append(f"{ancho} consola: {m.text}")
                  if m.type == "error" and "400" not in m.text else None)
            pg.on("pageerror", lambda e: errores.append(f"{ancho} página: {e}"))
            pg.goto(f"http://127.0.0.1:{puerto}/p/{pid}/")
            pg.wait_for_selector("#bloque-repo:not([hidden])")
            bloque = pg.locator("#bloque-repo")
            bloque.scroll_into_view_if_needed()
            pg.wait_for_timeout(400)
            bloque.screenshot(path=str(SALIDA / f"{ancho}-1-bloque.png"))
            pg.screenshot(path=str(SALIDA / f"{ancho}-0-pagina.png"))

            # Sin conectar: le guía y conecta con la dirección.
            pg.click("#repo-subir")
            pg.wait_for_selector("#repo-url")
            bloque.screenshot(path=str(SALIDA / f"{ancho}-2-conectar.png"))
            pg.fill("#repo-url", "https://ana:ghp_x@github.com/ana/pedidos")
            pg.click("#repo-panel >> text=Conectar")
            pg.wait_for_timeout(600)
            fugaz = pg.locator("#fugaz").inner_text()
            assert "contraseña" in fugaz, fugaz
            pg.fill("#repo-url", f"file://{remoto}")
            pg.click("#repo-panel >> text=Conectar")
            pg.wait_for_selector("#repo-mensaje")
            pg.wait_for_timeout(300)
            bloque.screenshot(path=str(SALIDA / f"{ancho}-3-sin-guardar.png"))

            # Guarda con el mensaje propuesto, y pide su sí.
            assert pg.input_value("#repo-mensaje").startswith("1 · El cliente hace un pedido: cambios en"), pg.input_value("#repo-mensaje")
            pg.click("#repo-panel >> text=Guardar con este mensaje")
            pg.wait_for_selector("#repo-panel >> text=Sí, subir")
            pg.wait_for_timeout(300)
            bloque.screenshot(path=str(SALIDA / f"{ancho}-4-confirmar.png"))
            pg.click("#repo-panel >> text=Sí, subir")
            pg.wait_for_selector("#repo-panel >> text=✓ Subido")
            bloque.screenshot(path=str(SALIDA / f"{ancho}-5-subido.png"))
            assert "pedidos.html" in git(remoto, "ls-tree", "-r", "--name-only", "main")

            # Otra persona sube antes: se para, lo explica y no fuerza.
            otro = tmp / f"otro-{ancho}"
            subprocess.run(["git", "clone", "-q", str(remoto), str(otro)], check=True, env=env)
            (otro / "suyo.txt").write_text("x\n")
            git(otro, "add", "-A"); git(otro, "commit", "-qm", "Lo de otra persona"); git(otro, "push", "-q", "origin", "main")
            suyo = git(remoto, "rev-parse", "main")
            (ruta / "pedidos.html").write_text("<h1>Pedidos 2</h1>\n")
            git(ruta, "add", "-A"); git(ruta, "commit", "-qm", "Iteración 2")
            pg.click("#repo-subir")
            pg.wait_for_selector("#repo-panel >> text=El repositorio tiene cambios que aquí no están")
            pg.wait_for_timeout(300)
            bloque.screenshot(path=str(SALIDA / f"{ancho}-6-adelantado.png"))
            assert git(remoto, "rev-parse", "main") == suyo
            # «Que Claude me guíe» lo deja en el chat.
            pg.click("#repo-panel >> text=Que Claude me guíe")
            pg.wait_for_timeout(1500)
            pg.screenshot(path=str(SALIDA / f"{ancho}-7-chat.png"))

            # Rama protegida, como contesta GitHub.
            git(otro, "pull", "-q", "--no-rebase")  # sin efecto en ruta; se fuerza el caso con un gancho
            git(ruta, "pull", "-q", "--no-rebase", "--no-edit")
            gancho = remoto / "hooks" / "pre-receive"
            gancho.write_text("#!/bin/sh\necho 'error: GH006: Protected branch update failed for refs/heads/main.' >&2\nexit 1\n")
            gancho.chmod(0o755)
            pg.click("#repo-subir")
            pg.wait_for_selector("#repo-panel >> text=Sí, subir")
            pg.click("#repo-panel >> text=Sí, subir")
            pg.wait_for_selector("#repo-panel >> text=Esa rama está protegida")
            pg.wait_for_timeout(300)
            bloque.screenshot(path=str(SALIDA / f"{ancho}-8-protegida.png"))
            gancho.unlink()

            ancho_doc = pg.evaluate("document.documentElement.scrollWidth")
            if ancho_doc > ancho + 1:
                errores.append(f"{ancho}: desborda a {ancho_doc}px")
            ctx.close()
        nav.close()
    llamadas = [json.loads(x) for x in (tmp / "falso.jsonl").read_text().splitlines()] if (tmp / "falso.jsonl").exists() else []
    print("llamadas a claude falso:", len(llamadas))
    if llamadas:
        print("último mensaje:", llamadas[-1].get("stdin", "")[:400])
finally:
    srv.kill()
    shutil.rmtree(tmp, ignore_errors=True)
print("capturas en", SALIDA)
print("errores:", errores or "ninguno")
sys.exit(1 if errores else 0)
