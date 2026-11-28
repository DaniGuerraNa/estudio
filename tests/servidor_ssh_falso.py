"""Un servidor SSH de mentira para probar la publicación de punta a punta.

No hay `sshd` ni Docker en la máquina de pruebas, y probar contra un VPS de
verdad no es una prueba que se pueda repetir. Esto es un servidor SSH real
(asyncssh) en 127.0.0.1, que:

- sólo deja entrar con llave (ni contraseña ni teclado);
- ejecuta cada orden con `bash -c`, en su carpeta, con un PATH que empieza por
  la carpeta de programas falsos (un `docker`, un `caddy`) que le den;
- no da una shell interactiva;
- sirve `git push` (git-receive-pack de verdad) y `scp` (por sftp).

Lo que NO prueba: que Docker, Caddy, systemd o ufw hagan lo que se les pide.
Eso se ve con un VPS de verdad.

    python servidor_ssh_falso.py --llaves authorized_keys --raiz <carpeta> [--bin <carpeta>]

Imprime el puerto en la primera línea y sigue hasta que lo maten.
Necesita `asyncssh` (va en un entorno aparte, no es dependencia del kit).
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

import asyncssh


class Servidor(asyncssh.SSHServer):
    def __init__(self, llaves: str, casa: Path, contrasena: str | None = None, caducada: bool = False):
        self.llaves = llaves
        self.casa = casa
        self.contrasena = contrasena
        self.caducada = caducada

    def begin_auth(self, username: str) -> bool:
        return True

    # Con `--contrasena`, como un VPS recién creado: root entra con la que dio
    # el proveedor. Con `--caducada`, además pide cambiarla al entrar.
    # Y como un sshd, deja de ofrecerla si su `sshd_config.d` lo dice.
    def password_auth_supported(self) -> bool:
        conf = self.casa.parent / "sshd_config.d" / "00-estudio-sin-contrasena.conf"
        if conf.is_file() and "PasswordAuthentication no" in conf.read_text():
            return False
        return self.contrasena is not None

    def validate_password(self, username: str, password: str) -> bool:
        if password != self.contrasena:
            return False
        if self.caducada:
            raise asyncssh.PasswordChangeRequired("You are required to change your password immediately")
        return True

    def change_password(self, username: str, old_password: str, new_password: str) -> bool:
        return False

    # `ssh -L` (el túnel de «Conectar mi Google Drive»): sólo a 127.0.0.1.
    def connection_requested(self, dest_host, dest_port, orig_host, orig_port):
        return dest_host in ("127.0.0.1", "localhost")

    def kbdint_auth_supported(self) -> bool:
        return False

    def public_key_auth_supported(self) -> bool:
        return True

    def validate_public_key(self, username: str, key) -> bool:
        # Las de --llaves y las que se dejen en ~/.ssh/authorized_keys de su HOME.
        for archivo in (Path(self.llaves), self.casa / ".ssh" / "authorized_keys"):
            if archivo.is_file() and archivo.read_text().strip():
                autorizadas = asyncssh.read_authorized_keys(str(archivo))
                if autorizadas.validate(key, username, "127.0.0.1", "127.0.0.1") is not None:
                    return True
        return False


def crear(raiz: Path, programas: str | None):
    async def atender(proceso: asyncssh.SSHServerProcess) -> None:
        orden = proceso.command
        if not orden:
            proceso.stderr.write(b"este servidor de pruebas no da shell interactiva\n")
            proceso.exit(1)
            return
        entorno = {
            "HOME": str(raiz / "home"), "LANG": "C.UTF-8",
            "PATH": ((programas + ":") if programas else "") + os.environ.get("PATH", "/usr/bin:/bin"),
            "SSH_CONNECTION": f"127.0.0.1 0 127.0.0.1 {proceso.get_extra_info('sockname')[1]}",
            # Lo que configura los programas falsos del «servidor» (rclone, systemd).
            **{k: v for k, v in os.environ.items() if k.startswith(("RCLONE_FALSO_", "ESTUDIO_SYSTEMD_DIR", "ESTUDIO_ESPERA_"))},
        }
        hijo = await asyncio.create_subprocess_exec(
            "bash", "-c", orden, cwd=str(raiz), env=entorno,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        await proceso.redirect(stdin=hijo.stdin, stdout=hijo.stdout, stderr=hijo.stderr)
        proceso.exit(await hijo.wait())
    return atender


async def principal(a) -> None:
    raiz = Path(a.raiz).resolve()
    (raiz / "home").mkdir(parents=True, exist_ok=True)
    clave_host = raiz / "clave-host"
    if not clave_host.exists():
        asyncssh.generate_private_key("ssh-ed25519").write_private_key(str(clave_host))
    servidor = await asyncssh.create_server(
        lambda: Servidor(a.llaves, raiz / "home", a.contrasena, a.caducada), "127.0.0.1", a.puerto, server_host_keys=[str(clave_host)],
        process_factory=crear(raiz, a.bin), encoding=None, sftp_factory=True, allow_scp=True)
    puerto = servidor.sockets[0].getsockname()[1]
    print(puerto, flush=True)
    await servidor.wait_closed()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--llaves", required=True)
    ap.add_argument("--raiz", required=True)
    ap.add_argument("--bin")
    ap.add_argument("--puerto", type=int, default=0)
    ap.add_argument("--contrasena", help="la de root, para entrar con contraseña")
    ap.add_argument("--caducada", action="store_true", help="y pide cambiarla al entrar")
    a = ap.parse_args()
    try:
        asyncio.run(principal(a))
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
