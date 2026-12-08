"""Subir los cambios a su repositorio: la mano de ella, no la de Claude.

🔴 Cada turno del estudio niega `git push` a propósito: publicar es decisión
suya (estándares mínimos, 1). Esto es la otra mitad: el botón «Subir cambios
al repo» de la vista del proyecto. Sólo lo llama la web del estudio, con su
`Origin` (estudio.py lo comprueba), nunca una orden de Claude.

Lo que hace y lo que no:

- Enseña antes qué se sube (cuántos cambios, a qué repositorio y rama, y si
  hay cambios sin guardar) y espera su sí.
- Guarda en un commit lo que no está guardado, con el mensaje que ella elija.
- Conecta el proyecto a un repositorio por primera vez (`git remote add`).
- Entra en su GitHub con `gh` (el código de un solo uso de GitHub), si lo
  tiene instalado: la sesión la guarda `gh`, nunca el estudio.
- 🔴 Nunca `--force`: si el repositorio tiene cambios que aquí no están, se
  para y se lo explica. Machacarlos perdería trabajo de otra persona.
- No sube lo que parece una contraseña o una llave: en git queda para siempre.

Sólo librería estándar, como el resto del kit. Toda orden va como lista de
argumentos, sin shell; lo único que acaba en una shell (el ayudante de
credenciales de `gh`) va con `shlex.quote`.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

#: Lo que tarda como mucho mirar el repositorio (`git fetch`) y subir.
PLAZO_MIRAR_S = 45
PLAZO_SUBIR_S = 180
#: Cuántos commits y archivos se enseñan antes de «y N más».
MUESTRA = 8
#: Lo que se le deja de largo a un mensaje de commit.
MENSAJE_MAXIMO = 300

#: Una dirección de repositorio que se puede pegar: https (sin usuario ni
#: contraseña dentro: un token en la dirección quedaría en .git/config), la
#: de ssh de GitHub y parecidos, o `file://` (un repositorio en el disco). Sin
#: espacios y sin empezar por «-», que git leería como una opción.
URL_VALIDA = re.compile(
    r"^(https://[A-Za-z0-9.-]+(:\d{1,5})?/[A-Za-z0-9._~/-]+"
    r"|ssh://[A-Za-z0-9._-]+@[A-Za-z0-9.-]+(:\d{1,5})?/[A-Za-z0-9._~/-]+"
    r"|[A-Za-z0-9._-]+@[A-Za-z0-9.-]+:[A-Za-z0-9._~][A-Za-z0-9._~/-]*"
    r"|file:///[A-Za-z0-9._~/-]+)$")
NOMBRE_REMOTO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

#: Lo que parece un secreto por su nombre. Una red, no una garantía: el
#: `.gitignore` del estudio ya los deja fuera; esto es por si un proyecto
#: añadido no lo tiene, o alguien lo quitó.
_SECRETO = re.compile(r"(^|/)(\.env(\.[^/]*)?|id_(rsa|dsa|ecdsa|ed25519)(\.[^/]*)?|[^/]+\.(pem|key|p12|pfx))$")
_NO_SECRETO = re.compile(r"(^|/)\.env\.(ejemplo|example|sample|template|plantilla)$|\.pub$")


def parece_secreto(ruta: str) -> bool:
    return bool(_SECRETO.search(ruta)) and not _NO_SECRETO.search(ruta)


# ── git, sin shell y sin preguntar nada por la terminal ─────────────────────

def entorno_git() -> dict:
    """El entorno de cada orden de git.

    Sin terminal no hay a quién preguntarle la contraseña: con
    `GIT_TERMINAL_PROMPT=0` git falla enseguida en vez de quedarse esperando
    (y el fallo se explica). `BatchMode` hace lo mismo con ssh; `accept-new`
    acepta la huella de un servidor la primera vez (como harían a mano), pero
    se niega si cambia. Una ventana para entrar (el administrador de
    credenciales de Windows, por ejemplo) sí se deja: es suya y la ve.
    `LC_ALL=C`, para que lo que dice git salga en inglés y `explicar` lo
    reconozca."""
    e = dict(os.environ)
    e.update(GIT_TERMINAL_PROMPT="0", LC_ALL="C", LANG="C")
    e.pop("GIT_ASKPASS", None)
    e.pop("SSH_ASKPASS", None)
    if not e.get("GIT_SSH_COMMAND") and not e.get("GIT_SSH"):
        e["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes -o ConnectTimeout=15 -o StrictHostKeyChecking=accept-new"
    return e


def git(ruta: Path, *args: str, plazo: float = 20, extra_env: dict | None = None,
        config: list[str] | None = None) -> subprocess.CompletedProcess:
    orden = ["git", "-C", str(ruta)]
    for c in config or []:
        orden += ["-c", c]
    orden += list(args)
    entorno = entorno_git()
    entorno.update(extra_env or {})
    try:
        # utf-8 a mano: bajo systemd el idioma puede ser C, y un mensaje con
        # «ñ» rompería la lectura.
        return subprocess.run(orden, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=plazo, env=entorno, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as exc:
        return subprocess.CompletedProcess(orden, 124, exc.stdout or "", "timed out: " + str(exc.stderr or ""))
    except OSError as exc:
        return subprocess.CompletedProcess(orden, 127, "", f"git: {exc}")


def _linea(r: subprocess.CompletedProcess) -> str:
    return (r.stdout or "").strip()


def url_visible(url: str) -> str:
    """La dirección sin usuario ni contraseña: nunca se enseña un token."""
    if "://" in url:
        partes = urlsplit(url)
        if partes.username or partes.password:
            host = partes.hostname or ""
            if partes.port:
                host += f":{partes.port}"
            return f"{partes.scheme}://{host}{partes.path}"
    return url


def _host_y_ruta(url: str) -> tuple[str, str]:
    if "://" in url:
        partes = urlsplit(url)
        return (partes.hostname or "").lower(), partes.path.lstrip("/")
    m = re.match(r"^[^@/]+@([^:/]+):(.*)$", url)
    if m:
        return m.group(1).lower(), m.group(2)
    return "", url


def nombre_del_repo(url: str) -> str:
    """«GitHub · ana/pedidos»: lo que ella reconoce de su repositorio."""
    host, ruta = _host_y_ruta(url)
    ruta = ruta.removesuffix("/").removesuffix(".git")
    if host == "github.com":
        return f"GitHub · {ruta}"
    if host == "gitlab.com":
        return f"GitLab · {ruta}"
    if host == "bitbucket.org":
        return f"Bitbucket · {ruta}"
    if not host:
        return f"la carpeta {Path(ruta).name}"
    return f"{host} · {ruta}"


def es_github_https(url: str) -> bool:
    return url.startswith("https://") and _host_y_ruta(url)[0] == "github.com"


def es_repo(ruta: Path) -> bool:
    r = git(ruta, "rev-parse", "--is-inside-work-tree", plazo=5)
    return r.returncode == 0 and _linea(r) == "true"


def rama_actual(ruta: Path) -> str | None:
    r = git(ruta, "symbolic-ref", "--quiet", "--short", "HEAD", plazo=5)
    return _linea(r) or None if r.returncode == 0 else None


def hay_commits(ruta: Path) -> bool:
    return git(ruta, "rev-parse", "--verify", "--quiet", "HEAD", plazo=5).returncode == 0


def remoto_de(ruta: Path, rama: str | None) -> dict | None:
    """El remoto al que se sube: el que sigue la rama, si sigue uno; si no,
    `origin`; si no, el único que haya. Con varios y ninguno de ésos, el
    primero de GitHub. None si no hay ninguno."""
    # Un nombre raro (a mano en .git/config) no llega a la línea de órdenes.
    nombres = [x for x in _linea(git(ruta, "remote", plazo=5)).splitlines() if NOMBRE_REMOTO.match(x)]
    if not nombres:
        return None
    elegido, rama_remota = None, rama
    if rama:
        sigue = _linea(git(ruta, "config", "--get", f"branch.{rama}.remote", plazo=5))
        if sigue in nombres:
            elegido = sigue
            merge = _linea(git(ruta, "config", "--get", f"branch.{rama}.merge", plazo=5))
            if merge.startswith("refs/heads/"):
                rama_remota = merge[len("refs/heads/"):]
    urls = {n: _linea(git(ruta, "remote", "get-url", "--push", n, plazo=5)) for n in nombres}
    if not elegido:
        if "origin" in nombres:
            elegido = "origin"
        elif len(nombres) == 1:
            elegido = nombres[0]
        else:
            elegido = next((n for n in nombres if "github.com" in urls[n]), nombres[0])
    sigue_rama = bool(rama) and _linea(git(ruta, "config", "--get", f"branch.{rama}.remote", plazo=5)) == elegido
    return {"nombre": elegido, "url": urls[elegido], "rama": rama_remota, "sigue": sigue_rama}


# ── gh: su sesión de GitHub (la guarda gh, nunca el estudio) ────────────────

def binario_gh() -> str | None:
    return os.environ.get("ESTUDIO_GH") or shutil.which("gh")


def sesion_gh() -> str:
    """«no-instalado», «sin-sesion» o «con-sesion» (en github.com)."""
    gh = binario_gh()
    if not gh:
        return "no-instalado"
    try:
        r = subprocess.run([gh, "auth", "status", "--hostname", "github.com"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace",
                           timeout=15, stdin=subprocess.DEVNULL, env={**os.environ, "GH_PROMPT_DISABLED": "1"})
    except (OSError, subprocess.SubprocessError):
        return "no-instalado"
    return "con-sesion" if r.returncode == 0 else "sin-sesion"


def config_credenciales(url: str) -> list[str]:
    """Si sube a GitHub por https y `gh` tiene sesión, git le pide la
    contraseña a `gh` sólo para esta orden: no se toca la configuración de
    nadie. Se añade al final: si ya tenía otro ayudante que funciona, sigue
    mandando ése."""
    gh = binario_gh()
    if not gh or not es_github_https(url) or sesion_gh() != "con-sesion":
        return []
    return [f"credential.https://github.com.helper=!{shlex.quote(gh)} auth git-credential"]


class EntrarEnGitHub:
    """`gh auth login --web`, sin terminal: medido con gh 2.45 el 8-dic, sin
    terminal escribe en stderr «! First copy your one-time code: XXXX-XXXX»
    y «Open this URL to continue in your web browser: https://…», y espera a
    que lo autorice en el navegador. El estudio le enseña el código y el
    enlace; la sesión la guarda gh. Uno a la vez por máquina."""

    PLAZO_S = 15 * 60

    def __init__(self):
        self._lock = threading.Lock()
        self.proc: subprocess.Popen | None = None
        self.codigo: str | None = None
        self.url: str | None = None
        self.desde = 0.0
        self.salida: list[str] = []

    def _leer(self, proc: subprocess.Popen) -> None:
        try:
            self._leer_lineas(proc)
        except (ValueError, OSError):  # se cerró al pararlo
            pass

    def _leer_lineas(self, proc: subprocess.Popen) -> None:
        for linea in proc.stderr:  # type: ignore[union-attr]
            self.salida.append(linea.rstrip()[:300])
            del self.salida[:-20]
            m = re.search(r"one-time code:\s*([A-Z0-9]{4}-[A-Z0-9]{4})", linea)
            if m:
                self.codigo = m.group(1)
            m = re.search(r"(https://github\.com/login/device\S*)", linea)
            if m:
                self.url = m.group(1)

    def empezar(self) -> dict:
        gh = binario_gh()
        if not gh:
            raise ValueError("En esta computadora no está «gh», la herramienta de GitHub.")
        with self._lock:
            if self.proc and self.proc.poll() is None and time.time() - self.desde < self.PLAZO_S and self.codigo:
                return self.vista()
            self.parar()
            self.codigo = self.url = None
            self.salida = []
            self.desde = time.time()
            # Sin navegador que abrir: el enlace lo abre ella desde el estudio.
            entorno = {**os.environ, "GH_PROMPT_DISABLED": "1", "BROWSER": "true", "GH_BROWSER": "true"}
            self.proc = subprocess.Popen([gh, "auth", "login", "--web", "--hostname", "github.com",
                                          "--git-protocol", "https", "--skip-ssh-key"],
                                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                         text=True, env=entorno, start_new_session=True)
            threading.Thread(target=self._leer, args=(self.proc,), daemon=True).start()
        fin = time.time() + 20
        while time.time() < fin and not self.codigo and self.proc.poll() is None:
            time.sleep(0.1)
        if not self.codigo:
            ultima = next((x for x in reversed(self.salida) if x.strip()), "")
            self.parar()
            raise ValueError("GitHub no me dio el código para entrar. ¿Hay internet?"
                             + (f" (gh dijo: {ultima})" if ultima else ""))
        return self.vista()

    def vista(self) -> dict:
        vivo = bool(self.proc and self.proc.poll() is None)
        if vivo and time.time() - self.desde > self.PLAZO_S:
            self.parar()
            vivo = False
        termino_bien = bool(self.proc and self.proc.poll() == 0)
        return {"codigo": self.codigo if vivo else None, "url": self.url or "https://github.com/login/device",
                "esperando": vivo, "conectado": termino_bien or sesion_gh() == "con-sesion"}

    def parar(self) -> None:
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, 15)
            except OSError:
                pass
            try:
                self.proc.wait(timeout=5)
            except subprocess.SubprocessError:
                pass
        if self.proc and self.proc.stderr:
            try:
                self.proc.stderr.close()
            except OSError:
                pass


GITHUB = EntrarEnGitHub()


# ── los fallos, en llano ────────────────────────────────────────────────────

def explicar(salida: str, url: str = "") -> dict:
    """De lo que dice git a lo que tiene que hacer ella. `tipo` lo usa la
    interfaz para ofrecer el botón que toque."""
    s = salida or ""
    bajo = s.lower()
    donde = nombre_del_repo(url) if url else "tu repositorio"
    github = "github.com" in url
    if re.search(r"gh006|protected branch|protected branches|cannot force-push to a protected", bajo):
        return {"tipo": "rama-protegida", "titulo": "Esa rama está protegida",
                "texto": f"En {donde} la rama no acepta cambios directos: sus reglas piden que se suban a otra rama "
                         "y se unan después con una revisión (una «pull request»).",
                "pasos": ["Pídele a Claude que te guíe: puede dejar tus cambios en una rama nueva y "
                          "decirte cómo pedir que se unan.",
                          "O pídele a quien administra el repositorio que te deje subir a esa rama."]}
    if re.search(r"\[rejected\].*\((fetch first|non-fast-forward)\)|updates were rejected because|"
                 r"tip of your current branch is behind|remote contains work that you do", bajo):
        return {"tipo": "remoto-adelantado", "titulo": "El repositorio tiene cambios que aquí no están",
                "texto": f"Alguien (o tú desde otra computadora) subió cambios a {donde} que este proyecto no tiene. "
                         "No se sube encima a la fuerza: se perderían esos cambios.",
                "pasos": ["Pídele a Claude que traiga esos cambios y los junte con los tuyos (es lo normal y "
                          "no pierde nada). Después vuelves a pulsar «Subir cambios al repo»."]}
    if re.search(r"gh001|large files detected|exceeds github's file size limit|file size limit", bajo):
        return {"tipo": "archivo-grande", "titulo": "Hay un archivo demasiado grande",
                "texto": f"{donde} no acepta archivos tan grandes (GitHub, más de 100 MB).",
                "pasos": ["Pídele a Claude que lo saque de lo que se sube: los archivos grandes van aparte, "
                          "no en el repositorio."]}
    if re.search(r"permission to .* denied to|the requested url returned error: 403|you are not allowed to push", bajo):
        return {"tipo": "sin-permiso", "titulo": "Tu cuenta no puede escribir en ese repositorio",
                "texto": f"Entraste, pero la cuenta con la que entra esta computadora no tiene permiso de subir a {donde}.",
                "pasos": ["Si el repositorio es de otra persona, pídele que te añada con permiso de escritura.",
                          "Si es tuyo, puede que esta computadora haya entrado con otra cuenta: vuelve a conectar tu GitHub."]}
    if re.search(r"repository not found|does not appear to be a git repository|not found\b.*repository|"
                 r"project you were looking for could not be found", bajo):
        return {"tipo": "no-encontrado", "titulo": "No encuentro ese repositorio",
                "texto": f"{donde} no responde como un repositorio: o la dirección está mal, o es privado y "
                         "esta computadora no tiene permiso para verlo.",
                "pasos": ["Comprueba que el repositorio existe abriendo su página en el navegador.",
                          "Si existe y es privado, conecta tu cuenta" + (" de GitHub" if github else "") + " y vuelve a intentarlo."]}
    if re.search(r"could not read (username|password)|terminal prompts disabled|authentication failed|"
                 r"invalid username or password|http basic: access denied|permission denied \(publickey|"
                 r"host key verification failed|could not read from remote repository|"
                 r"the requested url returned error: 401|missing or invalid credentials", bajo):
        ssh = not url.startswith(("https://", "http://"))
        return {"tipo": "sin-credenciales", "titulo": "Esta computadora no puede entrar en tu repositorio",
                "texto": (f"Para subir a {donde} hace falta que esta computadora entre con tu cuenta, y no tiene "
                          + ("una llave que ese servidor acepte." if ssh else "tu usuario guardado.")),
                "pasos": (["Conecta tu cuenta de GitHub con el botón de abajo: te da un código, lo pegas en GitHub "
                           "y listo. No se guarda ninguna contraseña en el estudio."]
                          if github and not ssh else
                          ["Pídele a Claude que te guíe paso a paso para conectar esta computadora con tu cuenta."])}
    if re.search(r"could not resolve host|failed to connect|connection timed out|network is unreachable|"
                 r"connection refused|timed out|operation timed out|couldn't connect", bajo):
        return {"tipo": "sin-conexion", "titulo": "No llego al repositorio",
                "texto": f"No pude conectar con {donde}: puede que no haya internet ahora mismo, o que la dirección esté mal.",
                "pasos": ["Comprueba que tienes internet y vuelve a intentarlo en un momento."]}
    if re.search(r"hook declined|pre-receive|remote rejected", bajo):
        return {"tipo": "rechazado", "titulo": "El repositorio no aceptó los cambios",
                "texto": f"{donde} tiene una regla que rechazó lo que se subía.",
                "pasos": ["Pídele a Claude que lo mire contigo: lo que dijo el repositorio está abajo."]}
    return {"tipo": "otro", "titulo": "No se pudo subir",
            "texto": "Algo falló al subir, y no sé decirlo en llano.",
            "pasos": ["Pídele a Claude que lo mire contigo: lo que dijo git está abajo."]}


def fallo(detalle: str, url: str) -> dict:
    """`explicar`, más lo que se puede hacer desde aquí con su GitHub.

    Si sube a GitHub por https y lo que falla es entrar, el estudio ofrece
    «Conectar mi GitHub» (con `gh`); si `gh` no está, lo dice en vez de
    prometer un botón que no funcionaría."""
    f = {**explicar(detalle, url), "detalle": detalle, "conectar_github": False}
    if es_github_https(url) and f["tipo"] in ("sin-credenciales", "no-encontrado", "sin-permiso"):
        gh = sesion_gh()
        f["gh"] = gh
        if gh == "no-instalado":
            f["pasos"] = [x for x in f["pasos"] if "botón de abajo" not in x and "conecta tu cuenta" not in x.lower()] + [
                "Para conectar tu GitHub desde aquí hace falta «gh», la herramienta de GitHub, y en esta "
                "computadora no está. Pídele a quien te instaló el estudio que la instale, o a Claude que te "
                "guíe por otro camino."]
        else:
            f["conectar_github"] = True
            if gh == "con-sesion" and f["tipo"] == "sin-credenciales":
                f["pasos"] = ["Tu sesión de GitHub no sirvió para este repositorio: vuelve a conectarla con el "
                              "botón de abajo, con la cuenta dueña del repositorio."]
    return f


def adelantado(url: str) -> dict:
    """Lo mismo que diría `git push`, pero antes de intentarlo."""
    return {**explicar("updates were rejected because the remote contains work that you do not have", url),
            "detalle": "", "conectar_github": False}


def _detalle(r: subprocess.CompletedProcess) -> str:
    """Lo último que dijo git, sin direcciones con contraseña."""
    texto = ((r.stderr or "") + "\n" + (r.stdout or "")).strip()
    texto = re.sub(r"(https?://)[^/\s@]+@", r"\1", texto)
    return "\n".join(texto.splitlines()[-12:])[:1500]


# ── mirar: lo que se va a subir ─────────────────────────────────────────────

def _sin_guardar(ruta: Path) -> list[str]:
    r = git(ruta, "status", "--porcelain=v1", "-z", "--untracked-files=all", plazo=20)
    if r.returncode != 0:
        return []
    archivos, trozos = [], (r.stdout or "").split("\0")
    i = 0
    while i < len(trozos):
        t = trozos[i]
        if len(t) > 3:
            archivos.append(t[3:])
            if t[0] in "RC":  # el renombrado lleva su nombre de antes detrás
                i += 1
        i += 1
    return archivos


def mirar(ruta: Path, buscar: bool = True, con_gh: bool = True) -> dict:
    """Todo lo que ella tiene que saber antes de decir que sí.

    Con `buscar`, pregunta antes al repositorio qué tiene (`git fetch`): así
    sabe si allí hay cambios que aquí no están antes de intentarlo."""
    ruta = Path(ruta)
    if not es_repo(ruta):
        return {"git": False}
    rama = rama_actual(ruta)
    vista: dict = {"git": True, "rama": rama, "commits_locales": hay_commits(ruta)}
    sin_guardar = _sin_guardar(ruta)
    vista["sin_guardar"] = len(sin_guardar)
    vista["archivos"] = sin_guardar[:MUESTRA]
    secretos = [a for a in sin_guardar if parece_secreto(a)]
    remoto = remoto_de(ruta, rama) if rama else None
    vista["remoto"] = None
    if remoto:
        vista["remoto"] = {"nombre": remoto["nombre"], "url": url_visible(remoto["url"]),
                           "donde": nombre_del_repo(remoto["url"]), "rama": remoto["rama"],
                           "github": "github.com" in remoto["url"]}
    vista["gh"] = sesion_gh() if con_gh and remoto and es_github_https(remoto["url"]) else None
    vista["fallo"] = None
    if not rama or not remoto or not vista["commits_locales"]:
        vista.update(por_subir=0, commits=[], por_bajar=0, secretos=secretos[:MUESTRA])
        return vista
    referencia = f"refs/remotes/{remoto['nombre']}/{remoto['rama']}"
    if buscar:
        r = git(ruta, "fetch", "--quiet", "--no-tags", remoto["nombre"], plazo=PLAZO_MIRAR_S,
                config=config_credenciales(remoto["url"]))
        if r.returncode != 0:
            vista["fallo"] = fallo(_detalle(r), remoto["url"])
    existe = git(ruta, "rev-parse", "--verify", "--quiet", referencia, plazo=5).returncode == 0
    vista["rama_nueva"] = not existe
    rango = f"{referencia}..HEAD" if existe else "HEAD"
    vista["por_subir"] = int(_linea(git(ruta, "rev-list", "--count", rango, plazo=10)) or 0)
    log = git(ruta, "log", "--format=%s", f"-{MUESTRA}", rango, plazo=10)
    vista["commits"] = [x[:200] for x in _linea(log).splitlines() if x.strip()]
    vista["por_bajar"] = int(_linea(git(ruta, "rev-list", "--count", f"HEAD..{referencia}", plazo=10)) or 0) if existe else 0
    if vista["por_bajar"] and not vista["fallo"]:
        vista["fallo"] = adelantado(remoto["url"])
    # Lo que ya está guardado y aún no subido también cuenta: una llave en un
    # commit sin subir se puede sacar todavía; subida, no.
    if vista["por_subir"]:
        r = git(ruta, "diff", "--name-only", f"{referencia}" if existe else _primer_commit_vacio(ruta), "HEAD", plazo=15)
        secretos += [a for a in _linea(r).splitlines() if parece_secreto(a) and a not in secretos]
    vista["secretos"] = secretos[:MUESTRA]
    return vista


def _primer_commit_vacio(ruta: Path) -> str:
    """El árbol vacío: para comparar una rama que aún no existe allí."""
    return _linea(git(ruta, "hash-object", "-t", "tree", "/dev/null", plazo=5)) or "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


_RESUMENES: dict[str, tuple[float, dict]] = {}
RESUMEN_S = 20


def resumen(ruta: Path) -> dict:
    """Lo del bloque «Tu repositorio», que la interfaz pide cada segundo:
    sin preguntar a internet y guardado unos segundos, para no lanzar git en
    cada sondeo."""
    clave = str(ruta)
    ahora = time.monotonic()
    hecho = _RESUMENES.get(clave)
    if hecho and ahora - hecho[0] < RESUMEN_S:
        return hecho[1]
    try:
        v = mirar(Path(ruta), buscar=False, con_gh=False)
    except Exception:  # noqa: BLE001 — el bloque no puede tumbar el estado entero
        v = {"git": False}
    r = {"git": v.get("git", False), "donde": (v.get("remoto") or {}).get("donde"),
         "rama": v.get("rama"), "por_subir": v.get("por_subir", 0), "sin_guardar": v.get("sin_guardar", 0)}
    _RESUMENES[clave] = (ahora, r)
    return r


def olvidar_resumen(ruta: Path) -> None:
    _RESUMENES.pop(str(ruta), None)


# ── guardar, conectar y subir ───────────────────────────────────────────────

def mensaje_propuesto(archivos: list[str], iteracion: str | None = None) -> str:
    """Un mensaje que se entiende, para que no tenga que inventarlo."""
    nombres = [Path(a).name for a in archivos[:3]]
    resto = len(archivos) - len(nombres)
    lista = ", ".join(nombres) + (f" y {resto} más" if resto > 0 else "")
    if iteracion:
        return f"{iteracion}: cambios en {lista}"[:MENSAJE_MAXIMO]
    return f"Cambios en {lista}"[:MENSAJE_MAXIMO]


def guardar(ruta: Path, mensaje: str, identidad: dict | None = None) -> dict:
    """Guarda en un commit todo lo que no está guardado."""
    mensaje = " ".join((mensaje or "").split())[:MENSAJE_MAXIMO]
    if not mensaje:
        raise ValueError("Escribe en una frase qué cambió: es lo que verás en el historial.")
    archivos = _sin_guardar(ruta)
    if not archivos:
        return {"ok": True, "guardados": 0}
    secretos = [a for a in archivos if parece_secreto(a)]
    if secretos:
        raise ValueError(f"No lo guardo: {secretos[0]} parece una contraseña o una llave, y en el repositorio "
                         "quedaría para siempre. Pídele a Claude que lo deje fuera (en .gitignore).")
    r = git(ruta, "add", "--all", plazo=60)
    if r.returncode == 0:
        r = git(ruta, "commit", "--quiet", "-m", mensaje, plazo=60, extra_env=identidad)
    if r.returncode != 0:
        if "index.lock" in (r.stderr or ""):
            raise ValueError("Ahora mismo hay otra cosa usando git (puede que Claude). Prueba en un momento.")
        raise ValueError("No se pudo guardar: " + (_detalle(r).splitlines() or ["git no dijo por qué"])[-1])
    return {"ok": True, "guardados": len(archivos)}


def normalizar_url(url: str) -> str:
    url = (url or "").strip()
    if url.startswith("https://github.com/"):
        # La dirección de la página del repositorio también vale.
        url = url.removesuffix("/")
        partes = url[len("https://github.com/"):].split("/")
        if len(partes) >= 2:
            url = "https://github.com/" + "/".join(partes[:2])
        if not url.endswith(".git"):
            url += ".git"
    return url


def conectar(ruta: Path, url: str) -> dict:
    """Conecta el proyecto a su repositorio por primera vez (`origin`)."""
    url = normalizar_url(url)
    if "://" in url and "@" in url.split("://", 1)[1].split("/", 1)[0] and not url.startswith("ssh://"):
        raise ValueError("Esa dirección lleva un usuario o una contraseña dentro. Pega la dirección sin ellos: "
                         "la contraseña no se guarda en el proyecto.")
    if not URL_VALIDA.match(url) or len(url) > 300:
        raise ValueError("Eso no parece la dirección de un repositorio. En GitHub es la de la página del "
                         "repositorio, como https://github.com/tu-usuario/tu-app")
    if remoto_de(ruta, rama_actual(ruta) or "main"):
        raise ValueError("Este proyecto ya está conectado a un repositorio.")
    r = git(ruta, "remote", "add", "origin", url, plazo=10)
    if r.returncode != 0:
        raise ValueError("No se pudo conectar: " + (_detalle(r).splitlines() or ["git no dijo por qué"])[-1])
    return {"ok": True, "donde": nombre_del_repo(url)}


def subir(ruta: Path) -> dict:
    """Sube lo guardado de la rama actual. 🔴 Nunca a la fuerza."""
    v = mirar(ruta, buscar=False)
    if not v.get("git"):
        raise ValueError("Esta carpeta no es un repositorio de git.")
    if not v["rama"]:
        raise ValueError("Ahora mismo no estás en ninguna rama (git lo llama «HEAD separado»). "
                         "Pídele a Claude que vuelva a la rama de trabajo.")
    if not v["remoto"]:
        raise ValueError("Este proyecto aún no está conectado a ningún repositorio.")
    if v["secretos"]:
        return {"ok": False, "fallo": {"tipo": "secreto", "titulo": "Hay algo que parece una contraseña",
                                       "texto": f"Entre lo que se subiría está {v['secretos'][0]}, que parece una "
                                                "contraseña o una llave. Subido, queda en la historia del repositorio "
                                                "para siempre, aunque luego se borre.",
                                       "pasos": ["Pídele a Claude que lo saque de lo guardado y lo deje en .gitignore."]}}
    remoto = remoto_de(ruta, v["rama"])
    assert remoto is not None
    args = ["push", "--porcelain"]
    if not remoto["sigue"]:
        # La primera vez: que esta rama recuerde a dónde sube.
        args.append("--set-upstream")
    args += [remoto["nombre"], f"HEAD:refs/heads/{remoto['rama']}"]
    antes = v["por_subir"]
    r = git(ruta, *args, plazo=PLAZO_SUBIR_S, config=config_credenciales(remoto["url"]))
    if r.returncode != 0:
        return {"ok": False, "fallo": fallo(_detalle(r), remoto["url"])}
    if not remoto["sigue"] and v["rama"] != remoto["rama"]:
        git(ruta, "branch", f"--set-upstream-to={remoto['nombre']}/{remoto['rama']}", plazo=5)
    al_dia = "up to date" in (r.stdout or "").lower() or "[up to date]" in (r.stdout or "")
    return {"ok": True, "subidos": 0 if al_dia else antes, "donde": nombre_del_repo(remoto["url"]),
            "rama": remoto["rama"], "url": url_visible(remoto["url"])}
