#!/usr/bin/env python3
"""Un `rclone` de mentira para las pruebas de las copias (C-0517).

Lo que hace, y nada más:
- `authorize drive <alcance> --auth-no-open-browser`: como el de verdad,
  escucha en 127.0.0.1 (el puerto de `RCLONE_FALSO_PUERTO`), dice su enlace
  `/auth?state=…`, que redirige a `/?state=…&code=…` (lo que haría Google), y
  entonces escribe el token entre `--->` y `<---End paste`.
- `copyto`, `lsf`, `deletefile`, `mkdir` y `version` sobre una carpeta
  (`RCLONE_FALSO_DRIVE`), como si fuera su Drive. Exige que el `--config`
  traiga el token: sin él, falla como el de verdad sin permiso.
"""
import http.server
import json
import os
import shutil
import sys
import threading
from pathlib import Path

TOKEN = os.environ.get("RCLONE_FALSO_TOKEN") or "ya29.token-de-prueba-que-no-debe-salir"
args, config = [], None
resto = sys.argv[1:]
while resto:
    a = resto.pop(0)
    if a in ("--config", "--low-level-retries", "--retries"):
        valor = resto.pop(0)
        if a == "--config":
            config = valor
    elif a.startswith("--drive-"):
        pass
    else:
        args.append(a)
with open(os.environ.get("RCLONE_FALSO_LOG", os.devnull), "a") as f:
    f.write(" ".join(args) + "\n")

if args[:1] == ["version"]:
    print("rclone v1.60.1-falso")
    sys.exit(0)

if args[:1] == ["authorize"]:
    puerto = int(os.environ["RCLONE_FALSO_PUERTO"])
    hecho = threading.Event()

    class Atender(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path.startswith("/auth?state="):
                self.send_response(302)
                self.send_header("Location", "/?state=x&code=codigo-falso")
                self.end_headers()
            elif "code=" in self.path:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"Success! All done. Please go back to rclone.")
                hecho.set()
            else:
                self.send_response(404)
                self.end_headers()

    srv = http.server.HTTPServer(("127.0.0.1", puerto), Atender)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    sys.stderr.write("NOTICE: Make sure your Redirect URL is set to \"http://127.0.0.1:53682/\" in your custom config.\n")
    sys.stderr.write(f"NOTICE: If your browser doesn't open automatically go to the following link: "
                     f"http://127.0.0.1:{puerto}/auth?state=estado-falso\n")
    sys.stderr.write("NOTICE: Log in and authorize rclone for access\nNOTICE: Waiting for code...\n")
    sys.stderr.flush()
    if not hecho.wait(float(os.environ.get("RCLONE_FALSO_ESPERA") or 30)):
        sys.stderr.write("Error: timed out\n")
        sys.exit(1)
    srv.shutdown()
    print("Paste the following into your remote machine --->")
    print(json.dumps({"access_token": TOKEN, "token_type": "Bearer", "refresh_token": "1//refresco-falso",
                      "expiry": "2026-11-28T12:00:00Z"}))
    print("<---End paste")
    sys.exit(0)

if not config or TOKEN not in Path(config).read_text():
    sys.stderr.write("Failed to create file system: didn't find section in config file\n")
    sys.exit(1)
drive = Path(os.environ["RCLONE_FALSO_DRIVE"])


def ruta(remoto: str) -> Path:
    return drive / remoto.split(":", 1)[1]


orden = args[0]
if orden == "copyto":
    destino = ruta(args[2])
    destino.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(args[1], destino)
elif orden == "lsf":
    d = ruta(args[-1])
    for f in sorted(d.iterdir()) if d.is_dir() else []:
        if f.is_file():
            print(f.name)
elif orden == "deletefile":
    ruta(args[1]).unlink()
elif orden == "mkdir":
    ruta(args[1]).mkdir(parents=True, exist_ok=True)
else:
    sys.stderr.write(f"orden no soportada por el falso: {orden}\n")
    sys.exit(2)
