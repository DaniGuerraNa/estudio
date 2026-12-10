"""Los colores del hub en el estudio, en un navegador de verdad (decisión 498 del hub).

No va en la suite normal porque necesita Playwright. Se corre con cualquier
Python que lo tenga:

    python tests/navegador_colores.py [carpeta-de-capturas]

A 390 y 1280 px, la portada y un proyecto (con una página en el marco): sin la
carpeta de colores del hub (su copia de Pizarra), con Pizarra y con Brasa
elegidos en el hub, y con lo elegido en el aparato (Brasa y «Claro»). Mira el
fondo calculado de la interfaz y de la página del marco, que lo elegido se
recuerde y llegue a la otra pestaña, y que no haya errores de consola ni
desbordamiento horizontal. Sale con 1 si algo falla.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

RAIZ = Path(__file__).resolve().parent.parent
ESTUDIO = RAIZ / "herramientas" / "estudio.py"
FALSO = Path(__file__).resolve().parent / "claude_falso.py"
# Lo que deja el hub (`hub.colores.exportar`), copiado tal cual.
JUEGOS_DEL_HUB = Path(__file__).resolve().parent / "colores_del_hub.css"
LIENZO = {"pizarra": "#11161d", "brasa": "#141318", "claro": "#f5f3ee"}


def libre() -> int:
    import socket
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        return so.getsockname()[1]


def rgb(hexa: str) -> str:
    return "rgb({}, {}, {})".format(*(int(hexa[i:i + 2], 16) for i in (1, 3, 5)))


def main():
    capturas = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix="estudio-colores-"))
    capturas.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="estudio-colores-"))
    hub = tmp / "hub" / "colores"
    puerto = libre()
    env = dict(os.environ, ESTUDIO_HOME=str(tmp / "home"), ESTUDIO_CLAUDE=str(FALSO), FALSO_LOG=str(tmp / "falso.jsonl"),
               ESTUDIO_USO=str(tmp / "uso.json"), ESTUDIO_HUB_HOME=str(tmp / "hub"), ESTUDIO_SIN_VIGIA="1")
    r = subprocess.run([sys.executable, str(ESTUDIO), "nuevo", str(tmp / "app"), "--nombre", "App de prueba"],
                       env=env, capture_output=True, text=True, check=True)
    pid = r.stdout.strip()
    paginas = tmp / "app" / "estudio" / "paginas"
    paginas.mkdir(parents=True, exist_ok=True)
    (paginas / "definicion.html").write_text(
        '<!doctype html><html><head><title>x</title></head><body><h2>Definición</h2>'
        '<span class="pildora toca">Te toca</span> <span class="pildora ok">Hecho</span></body></html>')
    subprocess.run([sys.executable, str(ESTUDIO), "pagina", "--proyecto", str(tmp / "app"), "--id", "definicion",
                    "--titulo", "Definición"], env=env, capture_output=True, text=True)
    srv = subprocess.Popen([sys.executable, str(ESTUDIO), "servir", "--puerto", str(puerto)], env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{puerto}"
    for _ in range(100):
        try:
            urllib.request.urlopen(base + "/api/salud", timeout=1)
            break
        except OSError:
            time.sleep(0.1)
    fallos = []

    def comprobar(cierto, que):
        print(("✓ " if cierto else "✗ ") + que)
        if not cierto:
            fallos.append(que)

    def poner_hub(elegido):
        shutil.rmtree(hub, ignore_errors=True)
        if elegido:
            hub.mkdir(parents=True)
            shutil.copy(JUEGOS_DEL_HUB, hub / "juegos.css")
            (hub / "elegido.json").write_text(json.dumps({"juego": elegido}))

    try:
        with sync_playwright() as pw:
            nav = pw.chromium.launch()
            for ancho in (390, 1280):
                for elegido in (None, "pizarra", "brasa"):
                    poner_hub(elegido)
                    esperado = elegido or "pizarra"
                    ctx = nav.new_context(viewport={"width": ancho, "height": 860})
                    pg = ctx.new_page()
                    errores = []
                    pg.on("pageerror", lambda e: errores.append(str(e)))
                    pg.on("console", lambda m: m.type == "error" and errores.append(m.text))
                    for nombre, ruta in (("portada", "/"), ("proyecto", f"/p/{pid}/")):
                        pg.goto(base + ruta)
                        pg.wait_for_timeout(400)
                        fondo = pg.evaluate("getComputedStyle(document.body).backgroundColor")
                        comprobar(fondo == rgb(LIENZO[esperado]), f"{ancho} {elegido or 'sin hub'} {nombre}: fondo {fondo}")
                        ancho_doc = pg.evaluate("document.documentElement.scrollWidth")
                        comprobar(ancho_doc <= ancho, f"{ancho} {elegido or 'sin hub'} {nombre}: sin desbordar ({ancho_doc})")
                        pg.screenshot(path=str(capturas / f"{ancho}-{elegido or 'sin-hub'}-{nombre}.png"))
                    comprobar(not errores, f"{ancho} {elegido or 'sin hub'}: sin errores {errores}")
                    ctx.close()

                # Lo elegido en el aparato: Brasa con el hub en Pizarra, y Claro.
                poner_hub("pizarra")
                ctx = nav.new_context(viewport={"width": ancho, "height": 860})
                pg = ctx.new_page()
                errores = []
                pg.on("pageerror", lambda e: errores.append(str(e)))
                pg.on("console", lambda m: m.type == "error" and errores.append(m.text))
                # En el teléfono el selector sólo está en la portada; en la PC, en las dos.
                donde = "/" if ancho < 560 else f"/p/{pid}/"
                pg.goto(base + donde)
                otra = ctx.new_page()
                otra.goto(base + (f"/p/{pid}/" if donde == "/" else "/"))
                for propio in ("brasa", "claro"):
                    pg.goto(base + donde)
                    pg.select_option("select[data-colores-elegir]", propio)
                    pg.wait_for_timeout(300)
                    comprobar(pg.evaluate("document.documentElement.dataset.colores") == propio,
                              f"{ancho} propio {propio}: se aplica")
                    fondo = pg.evaluate("getComputedStyle(document.body).backgroundColor")
                    comprobar(fondo == rgb(LIENZO[propio]), f"{ancho} propio {propio}: fondo {fondo}")
                    otra.wait_for_timeout(300)
                    comprobar(otra.evaluate("document.documentElement.dataset.colores") == propio,
                              f"{ancho} propio {propio}: la otra pestaña se entera")
                    pg.screenshot(path=str(capturas / f"{ancho}-propio-{propio}-{'portada' if donde == '/' else 'proyecto'}.png"))
                    # La página del marco (origen opaco) los recibe por su dirección.
                    pg.goto(base + f"/p/{pid}/")
                    comprobar(pg.evaluate("document.documentElement.dataset.colores") == propio,
                              f"{ancho} propio {propio}: se recuerda")
                    ancho_doc = pg.evaluate("document.documentElement.scrollWidth")
                    comprobar(ancho_doc <= ancho, f"{ancho} propio {propio} proyecto: sin desbordar ({ancho_doc})")
                    pg.evaluate("document.querySelector('[data-ir=\"definicion\"]') && document.querySelector('[data-ir=\"definicion\"]').click()")
                    pg.wait_for_timeout(800)
                    marco = next((f for f in pg.frames if "/paginas/" in f.url), None)
                    if marco is None:
                        comprobar(False, f"{ancho} propio {propio}: no se abrió la página del marco")
                    else:
                        comprobar(f"colores={propio}" in marco.url, f"{ancho} propio {propio}: el marco lo pide ({marco.url})")
                        fondo = marco.evaluate("getComputedStyle(document.body).backgroundColor")
                        comprobar(fondo == rgb(LIENZO[propio]), f"{ancho} propio {propio}: fondo del marco {fondo}")
                        pg.screenshot(path=str(capturas / f"{ancho}-propio-{propio}-pagina.png"))
                pg.goto(base + donde)
                pg.select_option("select[data-colores-elegir]", "hub")
                comprobar(pg.evaluate("document.documentElement.dataset.colores") == "pizarra"
                          and pg.evaluate("localStorage.getItem('estudio-colores')") is None,
                          f"{ancho}: «Los del hub» vuelve a seguir al hub")
                comprobar(not errores, f"{ancho} propio: sin errores {errores}")
                ctx.close()
            nav.close()
    finally:
        srv.kill()
        srv.wait()
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"capturas en {capturas}")
    sys.exit(1 if fallos else 0)


if __name__ == "__main__":
    main()
