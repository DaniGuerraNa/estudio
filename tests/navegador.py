"""El estudio en un navegador de verdad, con el `claude` falso.

No va en la suite normal porque necesita Playwright. Se corre con cualquier
Python que lo tenga:

    python tests/navegador.py [carpeta-de-capturas]

Recorre, a 1440, 1280 y 390 px: el inicio (las dos preguntas sin modelo),
mandar un mensaje, pegar y soltar imágenes (un SVG entra como archivo, y
uno de más de 100 MB pregunta antes) y ver sus
miniaturas en el historial, una tarjeta «Revisar →» que lleva a la página y hace latir
lo cambiado, contestar dentro de la página, la mudanza del chat y publicar
dentro del chat (la tarjeta del servidor, su llave con «Copiar», comprobar,
«Publicar en …», el dato suyo y «Lista en …»). Falla si hay un error de
consola, de página o un desbordamiento horizontal.

Con `ESTUDIO_PY_SSH=<python con asyncssh>`, la tarjeta del servidor entra de
verdad en el servidor SSH falso; sin él, se recorre hasta «no entra».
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
FALSO_SSH = Path(__file__).resolve().parent / "servidor_ssh_falso.py"


CONTRASENA = "La-De-Root-Del-Proveedor-7731"


def libre() -> int:
    import socket
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        return so.getsockname()[1]


class SshFalso:
    """El servidor SSH de mentira, para que «Ya la pegué» entre de verdad."""

    def __init__(self, python: str, tmp: Path, puerto_rclone: int):
        self.ssh = tmp / "ssh"
        self.llaves = tmp / "authorized_keys"
        self.llaves.write_text("")
        (tmp / "vps").mkdir()
        # En el «servidor», un rclone de mentira: «Conectar mi Google Drive».
        binario = tmp / "bin-vps"
        binario.mkdir()
        (binario / "rclone").write_text(f"#!/bin/sh\nexec {sys.executable} {Path(__file__).parent / 'rclone_falso.py'} \"$@\"\n")
        (binario / "rclone").chmod(0o755)
        entorno = dict(os.environ, RCLONE_FALSO_PUERTO=str(puerto_rclone), RCLONE_FALSO_DRIVE=str(tmp / "drive"))
        # Como un VPS recién creado: root entra también con la contraseña del proveedor.
        self.proc = subprocess.Popen([python, str(FALSO_SSH), "--llaves", str(self.llaves), "--raiz", str(tmp / "vps"),
                                      "--contrasena", CONTRASENA, "--bin", str(binario)], env=entorno,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.puerto = int(self.proc.stdout.readline().strip())

    def apuntar(self, alias: str):
        # Sólo el puerto, que en un VPS de verdad es el 22.
        cfg = self.ssh / "config"
        texto = cfg.read_text()
        ini = texto.index(f"Host {alias}\n")
        fin = texto.find("\nHost ", ini + 1)
        fin = len(texto) if fin < 0 else fin
        cfg.write_text(texto[:ini] + texto[ini:fin].replace("Port 22", f"Port {self.puerto}") + texto[fin:])

    def autorizar(self, llave: str):
        with open(self.llaves, "a") as f:
            f.write(llave + "\n")

    def parar(self):
        self.proc.kill()
        self.proc.wait()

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
    (tmp / "ssh").mkdir(mode=0o700)
    puerto_rclone = libre()
    env = dict(os.environ, ESTUDIO_HOME=str(tmp / "home"), ESTUDIO_CLAUDE=str(FALSO), FALSO_LOG=str(tmp / "falso.jsonl"),
               ESTUDIO_USO=str(tmp / "no-hay.json"), ESTUDIO_SSH=str(tmp / "ssh"),
               ESTUDIO_SERVIDOR_RAIZ=str(tmp / "vps" / "srv-estudio"), ESTUDIO_PUERTO_DRIVE=str(libre()),
               ESTUDIO_PUERTO_DRIVE_SERVIDOR=str(puerto_rclone))
    ssh_falso = SshFalso(os.environ["ESTUDIO_PY_SSH"], tmp, puerto_rclone) if os.environ.get("ESTUDIO_PY_SSH") else None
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
                ctx = nav.new_context(viewport={"width": ancho, "height": alto},
                                      permissions=["clipboard-read", "clipboard-write"])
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
                imagenes(fallos, ancho, pg, tmp, ruta, capturas)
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
                pg.wait_for_selector("body.te-toca", timeout=20000)
                # Publicar (C-0517): todo en el chat. «Publicar» sin servidor
                # pone la tarjeta; agregarlo da su llave con «Copiar»; «Ya la
                # pegué» comprueba; y «Publicar en …» abre el permiso.
                pub = pg.locator("#bloque-publicar")
                pub.wait_for(state="visible", timeout=5000)
                pub.locator("#pub-acciones button", has_text="Publicar").first.click()
                tarjeta = pg.locator(".tarjeta-servidor").last
                tarjeta.wait_for(timeout=5000)
                tarjeta.locator("button").first.wait_for(timeout=5000)
                desborde(fallos, ancho, pg, "la tarjeta del servidor")
                tarjeta.scroll_into_view_if_needed()
                time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-7a-tarjeta-servidor.png"))
                if ancho == 1440:
                    # El primero: aún no hay ningún servidor en esta computadora.
                    comprobar(fallos, ancho, "¿Ya tienes uno?" in tarjeta.inner_text(), "la tarjeta pregunta si tiene servidor")
                    tarjeta.locator("button", has_text="Sí, ya tengo uno").click()
                else:
                    # Los siguientes ya ven los de antes, y agregan otro.
                    comprobar(fallos, ancho, "Elige en cuál" in tarjeta.inner_text(), "con servidores, los lista")
                    tarjeta.locator("button", has_text="Agregar otro servidor").click()
                nombre_srv = f"Mi servidor {ancho}"
                tarjeta.locator("input[name=nombre]").fill(nombre_srv)
                tarjeta.locator("input[name=direccion]").fill("127.0.0.1")
                tarjeta.locator("button.cta", has_text="Crear su llave").click()
                # Dos caminos, y ella elige (28-nov).
                tarjeta.locator(".opcion-srv").first.wait_for(timeout=8000)
                comprobar(fallos, ancho, tarjeta.locator(".opcion-srv").count() == 2, "ofrece «Lo hago yo» y «Hazlo tú»")
                desborde(fallos, ancho, pg, "los dos caminos")
                tarjeta.scroll_into_view_if_needed()
                time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-7a2-como.png"))
                alias = "estudio-" + nombre_srv.lower().replace(" ", "-")
                if ancho == 390 and ssh_falso:
                    # «Hazlo tú»: la contraseña de root del proveedor, una vez.
                    ssh_falso.apuntar(alias)
                    tarjeta.locator(".opcion-srv", has_text="Hazlo tú").click()
                    tarjeta.locator("input.secreto[name=contrasena]").wait_for(timeout=5000)
                    comprobar(fallos, ancho, tarjeta.locator("input[type=password]").count() == 0, "la contraseña de root, en un campo que el navegador no guarda")
                    tarjeta.locator("input[name=contrasena]").fill("no-es-esta")
                    tarjeta.locator("button.cta", has_text="Entrar y dejar la llave").click()
                    tarjeta.locator(".mal").wait_for(timeout=40000)
                    comprobar(fallos, ancho, "la contraseña no entró" in tarjeta.inner_text(), "una contraseña mala lo dice en llano")
                    comprobar(fallos, ancho, tarjeta.locator("input[name=contrasena]").input_value() == "", "el campo no se queda con ella")
                    desborde(fallos, ancho, pg, "la contraseña")
                    tarjeta.scroll_into_view_if_needed()
                    time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-7b-contrasena-mal.png"))
                    tarjeta.locator("input[name=contrasena]").fill(CONTRASENA)
                    tarjeta.locator("button.cta", has_text="Entrar y dejar la llave").click()
                    tarjeta.locator(".bien", has_text="Dejé tu llave").wait_for(timeout=40000)
                    comprobar(fallos, ancho, tarjeta.locator("button", has_text="ciérrala").count() == 1,
                              "ofrece cerrar la entrada con contraseña, sin hacerlo")
                    desborde(fallos, ancho, pg, "cerrar la contraseña")
                    tarjeta.scroll_into_view_if_needed()
                    time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-7c-cerrar-contrasena.png"))
                    tarjeta.locator("button", has_text="Déjala así").click()
                    tarjeta.locator(".bien", has_text="Entro en").wait_for(timeout=8000)
                    time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-7d-entra.png"))
                else:
                    tarjeta.locator(".opcion-srv", has_text="Lo hago yo").click()
                    tarjeta.locator("code.llave").first.wait_for(timeout=8000)
                    llave = tarjeta.locator("code.llave").first.inner_text().strip()
                    comprobar(fallos, ancho, llave.startswith("ssh-ed25519 "), "enseña la llave pública")
                    comprobar(fallos, ancho, "PRIVATE" not in tarjeta.inner_text(), "nunca la privada")
                    tarjeta.locator("button", has_text="Copiar la llave").click()
                    pg.wait_for_function("navigator.clipboard.readText().then(t => t.startsWith('ssh-ed25519 '))", timeout=5000)
                    comprobar(fallos, ancho, pg.evaluate("navigator.clipboard.readText()") == llave, "«Copiar» deja la llave en el portapapeles")
                    desborde(fallos, ancho, pg, "la llave")
                    tarjeta.scroll_into_view_if_needed()
                    time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-7b-llave.png"))
                    if ssh_falso:
                        ssh_falso.apuntar(alias)
                    tarjeta.locator("button", has_text="Ya la pegué").click()
                    tarjeta.locator(".mal").wait_for(timeout=30000)
                    comprobar(fallos, ancho, "Todavía no entra" in tarjeta.inner_text(), "sin pegarla, dice qué revisar")
                    time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-7c-no-entra.png"))
                    if ssh_falso:
                        ssh_falso.autorizar(llave)
                        tarjeta.locator("button", has_text="Volver a comprobar").click()
                        tarjeta.locator(".bien").wait_for(timeout=30000)
                        time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-7d-entra.png"))
                if ssh_falso:
                    tarjeta.locator("button.cta", has_text="Publicar en").click()
                    pg.wait_for_selector("#permiso-abierto:not([hidden])", timeout=8000)
                    comprobar(fallos, ancho, nombre_srv in pg.inner_text("#permiso-abierto"), "el permiso abierto se ve")
                    pg.wait_for_selector(".tarjeta-servidor.vista", timeout=8000)
                    pg.wait_for_selector("body.te-toca", timeout=20000)
                    # Un dato suyo: va a su servidor y no se queda en la página.
                    orden("valor", "--proyecto", str(ruta), "--clave", "CLAVE_DE_PAGOS", "--texto", "La que te dio tu banco.")
                    valor = pg.locator(".tarjeta-valor").last
                    valor.wait_for(timeout=5000)
                    comprobar(fallos, ancho, valor.locator("input.secreto").count() == 1, "el dato se pega en un campo tapado")
                    comprobar(fallos, ancho, valor.locator("input[type=password]").count() == 0, "y no de contraseña: el navegador no lo guarda")
                    desborde(fallos, ancho, pg, "la tarjeta del dato")
                    valor.scroll_into_view_if_needed()
                    time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-7e-valor.png"))
                    orden("publicacion", "--proyecto", str(ruta), "--estado", "publicada", "--url", "https://pedidos.ejemplo.org")
                    pg.wait_for_selector(".revisa.publicada a:has-text('https://pedidos.ejemplo.org')", timeout=8000)
                    pg.wait_for_selector("#pub-acciones a:has-text('Abrir la app publicada')")
                    pg.wait_for_selector("#permiso-abierto[hidden]", state="attached", timeout=8000)
                    comprobar(fallos, ancho, f"Publicada en «{nombre_srv}»" in pub.inner_text(), "dice dónde quedó, con su nombre")
                    comprobar(fallos, ancho, pub.locator("#pub-acciones button", has_text="Quitar del servidor").count() == 1, "ofrece quitarla")
                    pub.locator("#pub-acciones button", has_text="Quitar del servidor").click()
                    comprobar(fallos, ancho, pg.is_visible("#pub-confirmar"), "quitar pregunta antes, dentro del bloque")
                    pg.click("#pub-quitar-no")
                    desborde(fallos, ancho, pg, "publicada")
                    time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-7f-lista.png"))
                    pub.scroll_into_view_if_needed()
                    time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-7g-bloque-publicada.png"))
                    # Las copias: ella elige dónde y conecta su Google Drive.
                    orden("copias", "--proyecto", str(ruta), "--texto", "Tu app ya guarda una copia cada noche.")
                    copias = pg.locator(".tarjeta-copias").last
                    copias.wait_for(timeout=5000)
                    comprobar(fallos, ancho, copias.locator(".opcion-srv", has_text="Recomendada").count() == 1,
                              "las copias: dos caminos, uno recomendado")
                    desborde(fallos, ancho, pg, "la tarjeta de las copias")
                    copias.scroll_into_view_if_needed()
                    time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-7h-copias-elegir.png"))
                    copias.locator(".opcion-srv", has_text="Google Drive").click()
                    copias.locator("button", has_text="Conectar mi Google Drive").wait_for(timeout=8000)
                    time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-7i-copias-conectar.png"))
                    copias.locator("button", has_text="Conectar mi Google Drive").click()
                    enlace = copias.locator("a", has_text="Abrir Google y dar permiso")
                    enlace.wait_for(timeout=40000)
                    comprobar(fallos, ancho, (enlace.get_attribute("href") or "").startswith(
                        f"http://127.0.0.1:{env['ESTUDIO_PUERTO_DRIVE']}/auth?state="), "el enlace de Google, por el túnel")
                    desborde(fallos, ancho, pg, "el enlace de Google")
                    time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-7j-copias-google.png"))
                    with ctx.expect_page() as nueva:
                        enlace.click()
                    nueva.value.wait_for_load_state()   # su «Permitir» en Google (el rclone falso)
                    nueva.value.close()
                    copias.locator(".bien", has_text="Google Drive está conectado").wait_for(timeout=30000)
                    copias.scroll_into_view_if_needed()
                    time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-7k-copias-conectado.png"))
                    # Restaurar pide su sí en una tarjeta; con «No» no se abre nada.
                    orden("confirmar", "--proyecto", str(ruta), "--que", "restaurar", "--texto",
                          "Vuelvo a poner la copia de anoche: hoy se borraron dos clientes. Antes guardo lo de ahora.")
                    conf = pg.locator(".tarjeta-confirmar").last
                    conf.wait_for(timeout=5000)
                    desborde(fallos, ancho, pg, "la tarjeta de confirmar")
                    conf.scroll_into_view_if_needed()
                    time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-7l-confirmar.png"))
                    conf.locator("button", has_text="No").click()
                    conf.locator(".que", has_text="Dijiste que no").wait_for(timeout=8000)
                    comprobar(fallos, ancho, conf.locator("button").count() == 0, "contestada, sin botones")
                # «Sin pedir permiso»: antes de encenderlo, su aviso.
                if ancho > 900:
                    pg.locator("#sin-permisos").click()
                    comprobar(fallos, ancho, pg.is_visible("#aviso-permisos"), "avisa antes de encenderlo")
                    comprobar(fallos, ancho, not pg.locator("#sin-permisos").is_checked(), "sin su sí no se enciende")
                    pg.locator("#aviso-permisos").scroll_into_view_if_needed()
                    time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-8a-aviso-sin-permisos.png"))
                    pg.click("#sin-permisos-si")
                    pg.wait_for_selector("#placa-permisos:not([hidden])", timeout=5000)
                    time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-8b-placa.png"))
                    pg.locator("#sin-permisos").click()
                    pg.wait_for_selector("#placa-permisos[hidden]", state="attached", timeout=5000)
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
        # El token de su Drive, sólo en su servidor (_drive/rclone.conf).
        if ssh_falso:
            conf = tmp / "vps" / "srv-estudio" / "_drive" / "rclone.conf"
            comprobar(fallos, 390, conf.is_file(), "su Drive quedó conectado en el servidor")
            token = b"ya29.token-de-prueba-que-no-debe-salir"
            con_el = [str(f) for f in tmp.rglob("*") if f.is_file() and not f.is_symlink() and f != conf
                      and token in f.read_bytes()]
            comprobar(fallos, 390, not con_el, f"el token de Drive no está en ningún otro archivo {con_el}")
        # La contraseña de root no quedó en ningún archivo de la prueba.
        if ssh_falso:
            con_ella = [str(f) for f in tmp.rglob("*") if f.is_file() and not f.is_symlink()
                        and CONTRASENA.encode() in f.read_bytes()]
            comprobar(fallos, 390, not con_ella, f"la contraseña no está en ningún archivo {con_ella}")
    finally:
        servidor.terminate()
        servidor.wait(timeout=10)
        if ssh_falso:
            ssh_falso.parar()
        shutil.rmtree(tmp, ignore_errors=True)
    for e in errores:
        print("✗", e)
    for f in fallos:
        print("✗", f)
    print(f"capturas en {capturas}")
    if errores or fallos:
        sys.exit(1)
    print("✓ navegador: 1440, 1280 y 390 px sin errores")


# Un evento de pegar o de soltar con archivos de verdad (File en un
# DataTransfer), como los que manda el navegador al pulsar Ctrl+V.
PEGAR = """async ([tipo, nombre, evento]) => {
  let f;
  if (tipo === 'image/svg+xml') {
    f = new File(['<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'], nombre, { type: tipo });
  } else {
    const c = document.createElement('canvas'); c.width = 240; c.height = 140;
    const g = c.getContext('2d'); g.fillStyle = 'rgb(210,30,30)'; g.fillRect(0, 0, 240, 140);
    const blob = await new Promise((r) => c.toBlob(r, tipo));
    f = new File([blob], nombre, { type: tipo });
  }
  const dt = new DataTransfer(); dt.items.add(f);
  if (evento === 'paste') {
    document.querySelector('#caja').dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }));
  } else {
    const zona = document.querySelector('#charla-dentro');
    zona.dispatchEvent(new DragEvent('dragover', { dataTransfer: dt, bubbles: true, cancelable: true }));
    zona.dispatchEvent(new DragEvent('drop', { dataTransfer: dt, bubbles: true, cancelable: true }));
  }
}"""


# Un archivo de 105 MB de verdad, soltado: sólo para ver la pregunta; no se sube.
GRANDE = """([nombre, evento]) => {
  const f = new File([new Uint8Array(105 * 1024 * 1024)], nombre, { type: 'application/zip' });
  const dt = new DataTransfer(); dt.items.add(f);
  const zona = document.querySelector('#charla-dentro');
  zona.dispatchEvent(new DragEvent('dragover', { dataTransfer: dt, bubbles: true, cancelable: true }));
  zona.dispatchEvent(new DragEvent('drop', { dataTransfer: dt, bubbles: true, cancelable: true }));
}"""


def imagenes(fallos, ancho, pg, tmp, ruta, capturas):
    """Pegar una imagen, soltar otra, que un SVG se rechace en llano, mandar y
    ver las miniaturas en el historial; Claude recibe la ruta de cada una."""
    pg.evaluate(PEGAR, ["image/png", "captura.png", "paste"])
    pg.wait_for_selector("#adjuntos .adj img")
    pg.evaluate(PEGAR, ["image/jpeg", "foto.jpg", "drop"])
    pg.wait_for_selector("#adjuntos .adj:nth-child(2)")
    # Desde la 0.14 un SVG entra como archivo: en la fila, con su nombre y sin pintarse (C-0528).
    pg.evaluate(PEGAR, ["image/svg+xml", "logo.svg", "paste"])
    comprobar(fallos, ancho, pg.locator("#adjuntos .adj").count() == 3, "el SVG entra en la fila")
    comprobar(fallos, ancho, pg.locator("#adjuntos .adj").nth(2).locator("img").count() == 0
              and "logo.svg" in pg.locator("#adjuntos .adj").nth(2).inner_text(), "el SVG va como archivo, sin pintarse")
    desborde(fallos, ancho, pg, "las imágenes por mandar")
    time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-2b-imagenes-por-mandar.png"))
    # La ✕ quita uno.
    pg.locator("#adjuntos .adj .quitar").last.click()
    comprobar(fallos, ancho, pg.locator("#adjuntos .adj").count() == 2, "la ✕ lo quita")
    # Más de 100 MB: pregunta antes, y «No» no lo adjunta.
    pg.evaluate(GRANDE, ["copia.zip", "drop"])
    tarjeta = pg.locator("#confirmar-adjunto .grande")
    comprobar(fallos, ancho, tarjeta.count() == 1 and "tardar" in tarjeta.inner_text(), "uno de más de 100 MB pregunta y avisa de que tarda")
    comprobar(fallos, ancho, pg.locator("#adjuntos .adj").count() == 2, "sin confirmar, no entra")
    desborde(fallos, ancho, pg, "la pregunta de un archivo grande")
    time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-2b-archivo-grande.png"))
    tarjeta.locator("button", has_text="No").click()
    comprobar(fallos, ancho, pg.locator("#confirmar-adjunto").is_hidden() and pg.locator("#adjuntos .adj").count() == 2,
              "«No» lo deja fuera")
    pg.evaluate(GRANDE, ["copia.zip", "drop"])
    pg.locator("#confirmar-adjunto button", has_text="Adjuntar igual").click()
    comprobar(fallos, ancho, pg.locator("#adjuntos .adj").count() == 3, "«Adjuntar igual» lo pone en la fila")
    pg.locator("#adjuntos .adj .quitar").last.click()
    antes = len((tmp / "falso.jsonl").read_text().splitlines()) if (tmp / "falso.jsonl").exists() else 0
    pg.fill("#caja", "Así quiero el color")
    pg.click("#mandar")
    pg.wait_for_selector(".msg.tu .fotos img")
    pg.wait_for_selector(".msg.tu .fotos a:nth-child(2) img")
    # La CSP del estudio no deja a Playwright sondear con eval: se mira desde aquí.
    for _ in range(50):
        if pg.evaluate("[...document.querySelectorAll('.msg.tu .fotos img')].every((i) => i.complete && i.naturalWidth > 0)"):
            break
        time.sleep(0.1)
    comprobar(fallos, ancho, pg.evaluate("[...document.querySelectorAll('.msg.tu .fotos img')].every((i) => i.naturalWidth > 0)"),
              "las miniaturas se cargan de verdad")
    comprobar(fallos, ancho, pg.locator(".msg.tu .fotos img").count() == 2, "las dos miniaturas en el historial")
    comprobar(fallos, ancho, pg.locator("#adjuntos").is_hidden(), "la fila por mandar se vacía")
    for _ in range(150):
        llamadas = [json.loads(x) for x in (tmp / "falso.jsonl").read_text().splitlines()][antes:]
        if llamadas:
            break
        time.sleep(0.1)
    # El Claude falso repite la última línea de lo que recibe.
    pg.wait_for_selector(".msg.claude .burbuja:has-text('fuera de git')", timeout=15000)
    pg.wait_for_selector("body.te-toca", timeout=15000)
    entrada = llamadas[-1]["stdin"] if llamadas else ""
    comprobar(fallos, ancho, "Te adjunto estas imágenes: estudio/adjuntos/" in entrada and "míralas con Read" in entrada,
              "Claude recibe la ruta de cada imagen")
    guardadas = sorted(x.suffix for x in (ruta / "estudio/adjuntos").iterdir()
                       if not x.name.startswith(".") and x.suffix != ".json")
    comprobar(fallos, ancho, guardadas == [".jpg", ".png"], f"guardadas con su tipo de verdad ({guardadas})")
    desborde(fallos, ancho, pg, "las miniaturas del historial")
    time.sleep(0.3); pg.screenshot(path=str(capturas / f"{ancho}-2c-imagenes-mandadas.png"))


def comprobar(fallos, ancho, cierto, que):
    if not cierto:
        fallos.append(f"{ancho}: {que}")


def desborde(fallos, ancho, pg, donde):
    sobra = pg.evaluate("document.documentElement.scrollWidth - innerWidth")
    comprobar(fallos, ancho, sobra <= 1, f"sin desborde en {donde} ({sobra} px)")


if __name__ == "__main__":
    main()
