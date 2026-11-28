"""El estudio en un navegador de verdad, con el `claude` falso.

No va en la suite normal porque necesita Playwright. Se corre con cualquier
Python que lo tenga:

    python tests/navegador.py [carpeta-de-capturas]

Recorre, a 1440, 1280 y 390 px: el inicio (las dos preguntas sin modelo),
mandar un mensaje, una tarjeta «Revisar →» que lleva a la página y hace latir
lo cambiado, contestar dentro de la página y la mudanza del chat. Falla si hay
un error de consola, de página o un desbordamiento horizontal.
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
PUERTO = 8896  # el de pruebas: nunca el del servicio de verdad
# Un hub que no existe: el enlace se comprueba sin llamar a ningún hub de verdad.
HUB = "http://127.0.0.1:8897"

MAQUETA = """<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Maqueta</title></head><body>
<div class="titular"><div class="icono-grande">📱</div><div><h2>Maqueta para probar</h2><p class="sub">Tócala como si fuera la app.</p></div></div>
<div class="maqueta"><div>
  <div class="pasos-tel"><button data-ir-app="catalogo" class="sel">1 · Catálogo</button><button data-ir-app="carrito">2 · Carrito</button></div>
  <div class="telefono"><div class="pantalla-tel" data-comentable="teléfono">
    <div class="app activa" data-app="catalogo"><h4>¿Qué te llevas?</h4><div class="campo"><small>Producto</small><b>Pan de masa madre</b></div><button class="tap" data-ir-app="carrito">Ver carrito</button></div>
    <div class="app" data-app="carrito"><button class="atras" data-ir-app="catalogo">← Seguir comprando</button><h4>Tu carrito</h4><div class="fila-app"><b>2 ×</b><span class="nuevo">📦 entrega mañana</span></div></div>
  </div></div>
</div><div>
  <div class="tarjeta"><h3>Con qué se construye</h3>
    <div class="opciones" data-elige="Tecnología">
      <div class="opcion recomendada" data-opcion="Opción A"><h3>A</h3><div class="medidor"><span>Fácil de cuidar</span><span class="barra bien" data-valor="5"></span></div><button class="cta elegir">Elegir A</button></div>
      <div class="opcion" data-opcion="Opción B"><h3>B</h3><div class="medidor"><span>Fácil de cuidar</span><span class="barra medio" data-valor="3"></span></div><button class="boton elegir">Elegir B</button></div>
    </div></div>
  <div class="tarjeta"><div class="linea-tiempo" data-elige="Cancelación" data-max="48" data-valor="12" data-unidad="h antes" data-icono="📦" data-frase="Puede cancelar gratis hasta {v} de la entrega."></div></div>
  <div class="responder"><h3>✋ ¿Construyo esto?</h3><div class="fila">
    <button class="cta" data-accion="aprueba" data-texto="La maqueta está bien, constrúyela">✓ Sí, constrúyelo</button>
    <button class="boton" data-falta>✎ Falta algo</button></div></div>
</div></div></body></html>"""


def main():
    capturas = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix="estudio-capturas-"))
    capturas.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="estudio-nav-"))
    env = dict(os.environ, ESTUDIO_HOME=str(tmp / "home"), ESTUDIO_CLAUDE=str(FALSO), FALSO_LOG=str(tmp / "falso.jsonl"),
               ESTUDIO_USO=str(tmp / "no-hay.json"), ESTUDIO_HUB=HUB)
    orden = lambda *a: subprocess.run([sys.executable, str(ESTUDIO), *a], env=env, capture_output=True, text=True, check=True).stdout.strip()
    servidor = subprocess.Popen([sys.executable, str(ESTUDIO), "servir", "--puerto", str(PUERTO)], env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    errores, fallos = [], []
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{PUERTO}/api/salud", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        with sync_playwright() as pw:
            nav = pw.chromium.launch()
            for ancho, alto in ((1440, 900), (1280, 800), (390, 844)):
                pid = orden("nuevo", str(tmp / f"app-{ancho}"), "--nombre", f"Pedidos {ancho}")
                ruta = tmp / f"app-{ancho}"
                ctx = nav.new_context(viewport={"width": ancho, "height": alto})
                pg = ctx.new_page()
                pg.on("console", lambda m, a=ancho: m.type == "error" and errores.append(f"{a}: consola: {m.text}"))
                pg.on("pageerror", lambda e, a=ancho: errores.append(f"{a}: página: {e}"))
                pg.goto(f"http://127.0.0.1:{PUERTO}/p/{pid}/")
                pg.wait_for_selector(".eleccion .ops button")
                comprobar(fallos, ancho, pg.evaluate("document.body.classList.contains('inicio')"), "empieza en el inicio")
                comprobar(fallos, ancho, pg.locator("nav.lado button.candado").count() == 4, "lo demás, con candado")
                desborde(fallos, ancho, pg, "inicio")
                time.sleep(0.5); pg.screenshot(path=str(capturas / f"{ancho}-1-inicio.png"))
                pg.get_by_role("button", name="Web y teléfono").click()
                pg.wait_for_selector(".chips-ops button")
                pg.locator(".chips-ops button", has_text="Clientes o público").click()
                pg.locator(".chips-ops button", has_text="Sólo tú").click()
                pg.locator(".eleccion .listo").last.click()
                pg.wait_for_selector("text=cuéntame tu idea")
                comprobar(fallos, ancho, "teléfono y computadora" in pg.locator("nav.lado").inner_text(), "la maqueta cambia de nombre")
                comprobar(fallos, ancho, not (tmp / "falso.jsonl").exists() or ancho != 1440, "el inicio no llamó a claude")
                # Mandar un mensaje: barra «trabajando», respuesta y «Te toca».
                pg.fill("#caja", "Quiero una app para tomar pedidos")
                pg.click("#mandar")
                pg.wait_for_selector(".msg.claude .burbuja:has-text('Listo:')")
                pg.wait_for_function("document.body.classList.contains('te-toca')")
                comprobar(fallos, ancho, pg.locator(".trabajando.acabado").count() >= 1, "la caja trabajando queda hecha")
                time.sleep(0.5); pg.screenshot(path=str(capturas / f"{ancho}-2-conversacion.png"))
                # Claude deja una página y una tarjeta que lleva a ella.
                (ruta / "estudio/paginas/maqueta.html").write_text(MAQUETA, encoding="utf-8")
                orden("pagina", "--proyecto", str(ruta), "--id", "maqueta", "--titulo", "Maqueta para probar", "--icono", "📱", "--grupo", "Iteración 1")
                orden("iteracion", "--proyecto", str(ruta), "--titulo", "1 · Hacer un pedido", "--etapa", "maqueta")
                orden("tarjeta", "--proyecto", str(ruta), "--tipo", "revisa", "--titulo", "Carrito cambiado",
                      "--texto", "Ahora dice cuándo llega.", "--pagina", "maqueta", "--foco", ".app.activa .nuevo, .nuevo")
                pg.wait_for_selector(".revisa .ir-a")
                pg.wait_for_function("!document.body.classList.contains('inicio')")
                comprobar(fallos, ancho, "1 cosa te espera" in pg.inner_text("#cuenta-toca"), "la pastilla cuenta lo que espera")
                desborde(fallos, ancho, pg, "conversación")
                pg.locator(".revisa .ir-a").last.click()
                marco = pg.frame_locator("#marco")
                marco.locator(".nuevo.resalta").wait_for(timeout=5000)
                comprobar(fallos, ancho, pg.evaluate("document.getElementById('charla-dentro').parentElement.id") == "charla", "el chat se muda")
                comprobar(fallos, ancho, marco.locator(".barra i.on").count() == 8, "los medidores se dibujan")
                if ancho <= 900:
                    comprobar(fallos, ancho, pg.is_visible("#abrir-charla"), "en el teléfono, botón flotante")
                    comprobar(fallos, ancho, not pg.evaluate("document.getElementById('charla').classList.contains('abierta')"), "la hoja se cierra al ir")
                else:
                    comprobar(fallos, ancho, pg.is_visible("aside.charla"), "el chat a la derecha")
                desborde(fallos, ancho, pg, "página")
                ancho_marco = pg.frames[1].evaluate("document.documentElement.scrollWidth - innerWidth")
                comprobar(fallos, ancho, ancho_marco <= 1, f"la página no desborda ({ancho_marco} px)")
                time.sleep(0.5); pg.screenshot(path=str(capturas / f"{ancho}-3-pagina.png"))
                # Contestar en la página: vuelve como mensaje y resuelve la tarjeta.
                marco.locator(".opcion[data-opcion='Opción A'] .elegir").click()
                marco.locator("[data-accion='aprueba']").click()
                pg.wait_for_function("document.getElementById('cuenta-toca').textContent.includes('Nada')", timeout=8000)
                if ancho <= 900:
                    pg.click("#abrir-charla")
                    pg.wait_for_selector("#charla.abierta")
                    time.sleep(0.5); pg.screenshot(path=str(capturas / f"{ancho}-4-hoja.png"))
                    pg.click("#cerrar-charla")
                pg.click("nav.lado button[data-ir='conversacion']")
                comprobar(fallos, ancho, pg.evaluate("document.getElementById('charla-dentro').parentElement.id") == "hueco-charla", "el chat vuelve al centro")
                pg.wait_for_selector(".revisa.vista")
                respuestas = [json.loads(x) for x in (ruta / "estudio/respuestas.jsonl").read_text().splitlines()]
                comprobar(fallos, ancho, {"elige", "aprueba"} <= {r["accion"] for r in respuestas if r.get("pagina") == "maqueta"}, "las respuestas de la página quedan en el archivo")
                time.sleep(0.5); pg.screenshot(path=str(capturas / f"{ancho}-5-vuelta.png"))
                # Publicar (C-0517): enlaces al hub, y «Agregar mi servidor» lleva lo escrito.
                pub = pg.locator("#bloque-publicar")
                pub.wait_for(state="visible", timeout=5000)
                enlace = pub.locator("#pub-acciones a", has_text="Publicar").first.get_attribute("href")
                comprobar(fallos, ancho, enlace == f"{HUB}/estudio?publicar={pid}", f"«Publicar» va al hub ({enlace})")
                pg.evaluate("window.open = (u) => { window.__abierta = u; return null; }")
                pub.locator("summary").click()
                pub.locator("input[name=nombre]").fill("Mi servidor")
                pub.locator("input[name=direccion]").fill("203.0.113.10")
                pub.locator("button.cta").click()
                abierta = pg.evaluate("window.__abierta") or ""
                comprobar(fallos, ancho, abierta.startswith(f"{HUB}/estudio?publicar={pid}&nombre=Mi%20servidor&direccion=203.0.113.10"),
                          f"«Agregar mi servidor» lleva lo escrito al hub ({abierta})")
                desborde(fallos, ancho, pg, "publicar")
                pub.scroll_into_view_if_needed()
                time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-5c-agregar-servidor.png"))
                orden("publicacion", "--proyecto", str(ruta), "--servidor", "estudio-mi-servidor", "--estado", "publicada",
                      "--url", "https://pedidos.ejemplo.org")
                pg.wait_for_selector("#pub-acciones a:has-text('Abrir la app publicada')")
                comprobar(fallos, ancho, "Publicada en «estudio-mi-servidor»" in pub.inner_text(), "dice dónde quedó")
                comprobar(fallos, ancho, pub.locator("#pub-acciones a", has_text="Quitar del servidor").count() == 1, "ofrece quitarla")
                desborde(fallos, ancho, pg, "publicada")
                pub.scroll_into_view_if_needed()
                time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-5d-publicada.png"))
                # Mientras trabaja: qué hace, con las palabras de Claude, y lo ya
                # hecho debajo (27-nov: «ejecutando una orden» parecía atascado).
                pg.fill("#caja", "haz PASOS")
                pg.click("#mandar")
                pg.wait_for_selector(".trabajando:not(.acabado) > span:has-text('Levantar la app de prueba')", timeout=15000)
                comprobar(fallos, ancho, "Instalar las dependencias" in pg.locator(".trabajando:not(.acabado) .pasos").inner_text(),
                          "los pasos hechos se ven debajo")
                comprobar(fallos, ancho, "levantar la app de prueba" in pg.locator("#estado-texto").inner_text(), "la cabecera dice qué hace")
                desborde(fallos, ancho, pg, "los pasos")
                time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-5b-pasos.png"))
                pg.wait_for_selector("body.te-toca", timeout=20000)
                # Una orden sin permiso: se enseña con «Permitir», que la concede
                # y hace que Claude lo intente otra vez (27-nov).
                pg.fill("#caja", "haz PIDE")
                pg.click("#mandar")
                boton = pg.locator(".aviso-chat:has(.orden-permiso:has-text('make build')) button.ir-a")
                boton.wait_for(timeout=10000)
                desborde(fallos, ancho, pg, "el aviso de permiso")
                time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-6-permiso.png"))
                boton.click()
                pg.wait_for_selector(".msg .burbuja:has-text('Te di permiso')", timeout=10000)
                pg.wait_for_function("!document.querySelector(\".aviso-chat:has(.orden-permiso) button.ir-a\") || document.querySelector(\".aviso-chat:has(.orden-permiso) button.ir-a\").hidden", timeout=10000)
                ctx.close()
            # «Proyecto nuevo» por el formulario de verdad: con `Referrer-Policy:
            # no-referrer` Chrome mandaba `Origin: null` y salía «Origen no
            # admitido» (27-nov). Los demás pasos crean el proyecto por la CLI.
            ctx = nav.new_context(viewport={"width": 1280, "height": 800})
            pg = ctx.new_page()
            pg.goto(f"http://127.0.0.1:{PUERTO}/")
            form = pg.locator("form[action='/proyectos/nuevo']")
            for campo in form.locator("input[name]").all():
                if (campo.get_attribute("type") or "text") == "text":
                    nombre = campo.get_attribute("name") or ""
                    campo.fill(str(tmp / "por-formulario") if ("ruta" in nombre or "carpeta" in nombre) else "Por formulario")
            form.locator("button, input[type=submit]").first.click()
            pg.wait_for_load_state()
            comprobar(fallos, 1280, "Origen no admitido" not in pg.content() and "/p/" in pg.url,
                      f"«Proyecto nuevo» desde el formulario (acabó en {pg.url})")
            nav.close()
    finally:
        servidor.terminate()
        servidor.wait(timeout=10)
        shutil.rmtree(tmp, ignore_errors=True)
    for e in errores:
        print("✗", e)
    for f in fallos:
        print("✗", f)
    print(f"capturas en {capturas}")
    if errores or fallos:
        sys.exit(1)
    print("✓ navegador: 1440, 1280 y 390 px sin errores")


def comprobar(fallos, ancho, cierto, que):
    if not cierto:
        fallos.append(f"{ancho}: {que}")


def desborde(fallos, ancho, pg, donde):
    sobra = pg.evaluate("document.documentElement.scrollWidth - innerWidth")
    comprobar(fallos, ancho, sobra <= 1, f"sin desborde en {donde} ({sobra} px)")


if __name__ == "__main__":
    main()
