#!/usr/bin/env python3
"""Revisa el compose de una app antes de levantarla y da sus límites.

Lee por la entrada lo que imprime `docker compose config --format json` (el
compose ya resuelto: rutas absolutas, `extends` aplicados) y, si todo está
bien, escribe por la salida el archivo de límites que se le suma con `-f`:
memoria y CPU por servicio y, si va detrás de un proxy en contenedor, su red.

🔴 Por qué existe aunque el servidor sea suyo y entre como root: lo escribe
Claude, y en un VPS pequeño una app sin límite de memoria tumba todo lo
demás; y Docker publica sus puertos POR ENCIMA del cortafuegos, así que un
`ports: 8000:8000` deja la app abierta a internet aunque ufw diga que no.
Por eso cada puerto va sólo a 127.0.0.1 y al que se le dio a la app.

Lo que no deja pasar, cada cosa con su motivo en llano:
- `privileged`, `cap_add`, `devices`, `security_opt` sin confinar;
- la red, el pid, el ipc o los usuarios del servidor (`network_mode: host`…);
- el socket de Docker y cualquier carpeta fuera de la de la app, también
  por un volumen con `driver_opts.device`, un `secrets`/`configs` con
  `file:`, `volumes_from` o `sysctls`;
- un puerto publicado fuera de 127.0.0.1 o distinto del suyo;
- una red de fuera que no sea la del proxy que se le configuró;
- un volumen `external` que no es de esta app (los datos de otra, C-0550) y
  un `build.additional_contexts` con una carpeta de fuera;
- un volumen con `name:` de otro, un `env_file` o un `label_file` de fuera
  de la app, `build.ssh` y un `build.dockerfile` de fuera (C-0551);
- montar para escribir la carpeta entera de la app o una que contiene el
  origen de otro montaje, y un origen que es (o pasa por) un enlace (C-0553):
  Docker resuelve los enlaces al montar, no al revisar;
- en el compose ORIGINAL (`--original`, leído con yaml): `include`,
  `extends`, `label_file` y un `env_file` que no sea `.env`, que `config` ya
  resolvió y no dejan rastro en lo resuelto (tercera revisión);
- redes y `build`, por lista de ADMITIDOS: sólo su red y la del proxy, tal
  cual; del build, sólo las claves de `CLAVES_DE_BUILD` y sin caché local;
- lo que da el servidor por otras claves (revisión de seguridad de la 0.19,
  y lo que se vio llegar en `docker compose config` 5.0): el socket de Docker
  (`use_api_socket`), un programa del servidor (`provider`), la red del
  servidor en el build (`build.network`) o el build privilegiado,
  aparatos (`device_cgroup_rules`, `gpus`, `deploy…devices`), un cgroup o un
  runtime propios, quitarle el OOM killer o ganarle a los demás
  (`oom_score_adj` negativo), ganchos privilegiados y un `include`.

La excepción, una sola y decidida por ELLA (C-0549 del hub): la puerta
pública de un servicio que termina su propio TLS y no puede ir detrás del
proxy. No la da el compose: la escribe `puertos.sh` como root en
`<raíz>/<app>/puertos-publicos` («servicio N/tcp») tras su sí en la tarjeta
«confirmar». Ese servicio publica ese puerto y nada más, y a cambio cumple
condiciones duras (sin root, sólo lectura, sin permisos, imagen fijada,
montajes de sólo lectura) y se le imponen límites más bajos.

Sólo librería estándar: corre en el servidor, donde no se instala nada para esto.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import stat
import sys

LOOPBACK = {"127.0.0.1", "::1"}
#: Dónde escucha la puerta pública: en todas las direcciones, que es lo que
#: pide un receptor de internet. Una IP concreta del servidor no se admite:
#: no hace falta y es otra forma de que el puerto no sea el que se decidió.
TODAS = {"", "0.0.0.0", "::"}
SERVICIO_VALIDO = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,62}$")
LINEA_PUBLICA = re.compile(r"^([a-z0-9][a-z0-9_.-]{0,62}) ([1-9][0-9]{3,4})/tcp\n$")
#: Ni uid 0 ni grupo 0: el grupo root lee lo que en el servidor es de root:root 640.
#: Los dos, y numéricos: sin grupo, Docker le pone el 0.
USUARIO_NO_ROOT = re.compile(r"^[1-9][0-9]*:[1-9][0-9]*$")
#: Los espacios de nombres que puede compartir un contenedor. En el público
#: faltan todos: con `pid: "service:web"` veía el /proc de web, su .env dentro.
ESPACIOS = ("network_mode", "pid", "ipc", "uts", "userns_mode", "cgroup")
#: Redes de build que no llegan a nada del servidor: la suya de siempre o ninguna.
REDES_DE_BUILD = {"", "default", "none"}
#: Lo que se le impone al servicio público, diga lo que diga su compose: está
#: en internet, así que si algo sale mal, que tenga poco con qué hacer daño.
LIMITES_PUBLICO = {"mem_limit": "128m", "cpus": 0.25, "pids_limit": 64, "read_only": True,
                   "cap_drop": ["ALL"], "security_opt": ["no-new-privileges:true"]}


#: Las claves de `build` que se admiten; cualquier otra se rechaza (tercera
#: revisión de la 0.19): cada una nueva de compose era otra puerta.
#: Sin `tags` (quinta revisión): el nombre de lo construido lo pone el servidor.
CLAVES_DE_BUILD = {"context", "dockerfile", "dockerfile_inline", "args", "target", "labels", "cache_from",
                   "cache_to", "platforms", "pull", "no_cache"}
#: Un trozo de nombre de imagen de Docker. Lo construido se llama
#: `estudio-<app>_<servicio>`: el nombre de una app no lleva `_`, así que sólo
#: ESTA app puede producirlo (con `-`, la app `a` y su servicio `b-web`
#: chocaban con la app `a-b` y su `web`).
COMPONENTE_DE_IMAGEN = re.compile(r"^[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*$")
#: Montajes admitidos: los de siempre. `image` montaba la imagen de otra app.
TIPOS_DE_MONTAJE = {"bind", "volume", "tmpfs"}
#: Lo que le da a un contenedor el nombre o la dirección de otro en una red
#: compartida (la del proxy): Docker resuelve también el `hostname` (medido
#: el 9-dic), y Caddy llegaba a la app equivocada. `dns`, `dns_search` y
#: `extra_hosts` se quedan: sólo cambian lo que resuelve él mismo.
NOMBRES_DE_OTRO = ("container_name", "hostname", "domainname", "links", "external_links", "mac_address")
#: Una imagen, sólo como referencia de registro con nombre:
#: `[registro/]nombre[:etiqueta][@sha256:…]`. Un id (`671d035f5f25`, o sólo
#: `671d`) o `sha256:…` arrancaban la imagen de OTRA app del servidor, con
#: su .env dentro si se lo llevó (sexta revisión).
_TROZO = r"[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*"
REFERENCIA = re.compile(r"^(?:(?P<registro>[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9-]+)*(?::[0-9]+)?)/)?"
                        rf"(?P<nombre>{_TROZO}(?:/{_TROZO})*)"
                        r"(?::[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?(?:@sha256:[0-9a-f]{64})?$")
#: Lo que nunca va dentro de una imagen: el .env (sus llaves) y datos/.
FUERA_DE_LA_IMAGEN = (".env", "datos")
#: Lo que se admite de una red en el compose resuelto: su nombre y un `ipam`
#: vacío, que es lo que `config` pone siempre a la suya.
CLAVES_DE_RED = {"name", "ipam"}
#: Lo que `config` ya resolvió y no deja rastro: se busca en el original.


def _cargador_estricto(yaml):
    """SafeLoader que no admite NINGUNA etiqueta explícita (`!!binary`,
    `!!str`, `!reset`, `!foo`…), ni en claves ni en valores: con etiquetas,
    yaml y compose pueden leer cosas distintas del mismo texto, y un compose
    de app no las necesita."""

    class Estricto(yaml.SafeLoader):
        def _sin_etiqueta(self):
            evento = self.peek_event()
            if getattr(evento, "tag", None) is not None:
                raise yaml.constructor.ConstructorError(
                    None, None, f"etiqueta {evento.tag!r}: el compose va sin etiquetas de yaml", evento.start_mark)

        def compose_scalar_node(self, anchor):
            self._sin_etiqueta()
            return super().compose_scalar_node(anchor)

        def compose_sequence_node(self, anchor):
            self._sin_etiqueta()
            return super().compose_sequence_node(anchor)

        def compose_mapping_node(self, anchor):
            self._sin_etiqueta()
            return super().compose_mapping_node(anchor)

    return Estricto


def _claves_que_no_son_texto(nodo, camino: str) -> list[str]:
    raras: list[str] = []
    if isinstance(nodo, dict):
        for clave, valor in nodo.items():
            aqui = f"{camino}.{clave}" if camino else str(clave)
            if not isinstance(clave, str):
                raras.append(aqui)
            raras += _claves_que_no_son_texto(valor, aqui)
    elif isinstance(nodo, list):
        for i, valor in enumerate(nodo):
            raras += _claves_que_no_son_texto(valor, f"{camino}[{i}]")
    return raras


def revisar_original(ruta: str) -> list[str]:
    """El compose tal como lo escribió Claude, leído con yaml (anclas y
    escapes resueltos), clave por clave a cualquier profundidad. `config`
    ya ha metido en lo resuelto lo que traían `include`, `extends`,
    `label_file` y `env_file`, y desde ahí no se puede saber de dónde vino."""
    try:
        import yaml
    except ImportError:
        return ["falta python3-yaml en el servidor, y sin él no se puede revisar el compose: "
                "`instalar docker` lo pone (o apt install python3-yaml)"]
    try:
        fd = os.open(ruta, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                return ["el compose no es un archivo normal"]
            datos = yaml.load(f.read(2_000_000), Loader=_cargador_estricto(yaml))
    except (OSError, yaml.YAMLError) as exc:
        return [f"no se pudo leer el compose original ({exc.__class__.__name__}: {str(exc).splitlines()[0][:160]})"]
    errores: list[str] = []
    # Toda clave, texto: yaml y compose no leen igual una clave que no lo es
    # (`!!binary ZW52X2ZpbGU=` era bytes aquí y `env_file` para compose).
    raras = _claves_que_no_son_texto(datos, "")
    if raras:
        return [f"`{c}`: una clave que no es texto (número, sí/no, nula o fecha); escríbela entre comillas"
                for c in raras[:5]]

    def env_file_admitido(valor) -> bool:
        if isinstance(valor, list) and len(valor) == 1:
            valor = valor[0]
        if isinstance(valor, dict):
            return set(valor) <= {"path", "required"} and valor.get("path") == ".env"
        return valor == ".env"

    # Sólo donde compose las entiende (un `environment` o unas `labels` que se
    # llamen así no traen nada): `include` arriba (y su `env_file`), y
    # `extends`, `label_file` y `env_file` en cada servicio. Las anclas y los
    # `<<:` ya vienen resueltos por yaml dentro del servicio.
    if not isinstance(datos, dict):
        return ["el compose no es un mapa de claves"] if datos is not None else []
    if "include" in datos:
        errores.append("`include`: trae otro compose de fuera; todo va en el compose.yaml de la app")
        for i, entrada in enumerate(datos["include"] if isinstance(datos["include"], list) else []):
            if isinstance(entrada, dict) and "env_file" in entrada and not env_file_admitido(entrada["env_file"]):
                errores.append(f"`include[{i}].env_file`: el único env_file es `.env`")
    servicios = datos.get("services")
    if servicios is not None and not isinstance(servicios, dict):
        errores.append("`services` tiene que ser un mapa de servicios por nombre")
    for nombre, s in (servicios.items() if isinstance(servicios, dict) else ()):
        if not isinstance(s, dict):
            continue
        for clave in ("extends", "label_file"):
            if clave in s:
                errores.append(f"`services.{nombre}.{clave}`: trae algo de otro archivo; todo va en el compose.yaml")
        if "profiles" in s:
            # Un servicio con perfil no lo ve la revisión (ni lo quita
            # --remove-orphans): todos se levantan siempre.
            errores.append(f"`services.{nombre}.profiles`: sin perfiles; lo que no se levanta, fuera del compose")
        if "env_file" in s and not env_file_admitido(s["env_file"]):
            errores.append(f"`services.{nombre}.env_file`: el único env_file es `.env`")
    return errores


def _revisar_redes(config: dict, red: str | None, app: str | None, servicio_publico: str | None) -> list[str]:
    """Lista de admitidos: arriba, sólo `default` (la suya, tal como la pone
    `config`) y, si se le configuró, la del proxy como `external` con su
    nombre. Los servicios, sólo esas, sin IP ni alias; el público, sólo la suya."""
    errores: list[str] = []
    if red and red.startswith("estudio-"):
        # La red de una app (`estudio-<app>_default`) no es la del proxy: con
        # ella, web entraba en la red de OTRA app (sexta revisión).
        errores.append(f"la red del proxy «{red}» es la de una app del estudio: el proxy va en una red suya")
    redes = config.get("networks") or {}
    if not isinstance(redes, dict):
        return ["no se entienden las redes del compose"]
    for nombre, n in redes.items():
        n = n or {}
        if nombre == "default" and isinstance(n, dict):
            propio = f"estudio-{app}_default" if app else None
            if set(n) - CLAVES_DE_RED or n.get("ipam") or (n.get("name") and n.get("name") != propio):
                errores.append("red «default»: va tal cual, sin nombre, driver ni opciones")
        elif red and isinstance(n, dict) and n == {"external": True, "name": red}:
            continue
        else:
            errores.append(f"red «{nombre}»: la app sólo usa su red y, si va detrás de un proxy en contenedor, la de ése")
    # Los servicios, sólo la suya. A la del proxy conecta construir.sh el web,
    # con un alias propio: si la pone el compose, le añade el alias «web»,
    # que en esa red compartida tendrían todas las apps (sexta revisión).
    admitidas = {"default"}
    for nombre, s in (config.get("services") or {}).items():
        if not isinstance(s, dict):
            continue
        suyas = s.get("networks")
        pares = suyas.items() if isinstance(suyas, dict) else ((k, None) for k in suyas) if isinstance(suyas, list) else ()
        for clave, opciones in pares:
            if red and isinstance(redes.get(clave), dict) and redes[clave].get("name") == red:
                errores.append(f"{nombre}: a la red del proxy no se entra desde el compose: el servidor conecta "
                               "«web» con su propio nombre")
            elif clave not in admitidas or (nombre == servicio_publico and clave != "default"):
                errores.append(f"{nombre}: la red «{clave}» no es de esta app" + (" (el público, sólo la suya)"
                                                                               if nombre == servicio_publico else ""))
            elif opciones:
                errores.append(f"{nombre}: en la red «{clave}», ni IP fija ni alias")
    return errores


def referencia_invalida(imagen: str) -> str | None:
    """Por qué `imagen` no es una referencia de registro con nombre, o None.
    El nombre lleva al menos una letra que no es hexadecimal: si no, Docker
    puede tomarlo por el id de una imagen que ya está en el servidor."""
    texto = str(imagen)
    if texto.startswith("sha256:"):
        return "es el id de una imagen del servidor"
    m = REFERENCIA.match(texto)
    if not m:
        return "no es una referencia de registro ([registro/]nombre[:versión][@sha256:…], en minúsculas)"
    if not re.search(r"[g-z]", m.group("nombre")):
        return "su nombre podría ser el id de una imagen del servidor (sólo 0-9 y a-f)"
    return None


def imagen_del_estudio(imagen: str) -> bool:
    """Si un nombre de imagen (con registro, versión o digest) cae en el de
    las apps del estudio: `estudio-…`, `library/estudio-…`, `docker.io/…`."""
    ref = str(imagen).split("@", 1)[0]
    if ":" in ref.rsplit("/", 1)[-1]:
        ref = ref[:ref.rfind(":")]
    return any(trozo.startswith("estudio-") for trozo in ref.split("/"))


def _lineas_de(ruta: str) -> list[str] | None:
    try:
        fd = os.open(ruta, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            return None
        return f.read(200_000).decode("utf-8", "replace").splitlines()


def _excluido(patrones: list[str], nombre: str) -> bool:
    """Si un .dockerignore deja fuera `nombre` (de la raíz del contexto) y
    nada lo vuelve a meter: una línea `!…` que pueda tocarlo, aunque sea a un
    archivo de dentro, lo cuenta como dentro."""
    fuera = False
    for linea in patrones:
        p = linea.strip()
        if not p or p.startswith("#"):
            continue
        negado = p.startswith("!")
        p = p[1:].strip() if negado else p
        p = p.strip("/")
        if p.startswith("**/"):
            p = p[3:]
        if negado:
            primero = p.split("/", 1)[0]
            if fnmatch.fnmatchcase(nombre, primero) or primero.startswith("**"):
                fuera = False
            continue
        if p.endswith("/**"):
            p = p[:-3]
        if "/" not in p and fnmatch.fnmatchcase(nombre, p):
            fuera = True
    return fuera


def _revisar_lo_que_va_en_la_imagen(nombre: str, construir) -> list[str]:
    """Un build cuyo contexto tiene .env o datos/ se los llevaría a la imagen
    (`COPY . .`): hace falta un .dockerignore que los deje fuera. BuildKit
    usa primero el de su Dockerfile (`<Dockerfile>.dockerignore`)."""
    contexto = str(construir.get("context") if isinstance(construir, dict) else construir or "")
    if not contexto or not os.path.isdir(contexto):
        return []
    dentro_del_contexto = [n for n in FUERA_DE_LA_IMAGEN if os.path.lexists(os.path.join(contexto, n))]
    if not dentro_del_contexto:
        return []
    dockerfile = str((construir.get("dockerfile") if isinstance(construir, dict) else None) or "Dockerfile")
    df = dockerfile if os.path.isabs(dockerfile) else os.path.join(contexto, dockerfile)
    patrones = None
    for ruta in (df + ".dockerignore", os.path.join(contexto, ".dockerignore")):
        if os.path.lexists(ruta):
            patrones = _lineas_de(ruta) or []
            break
    faltan = [n for n in dentro_del_contexto if patrones is None or not _excluido(patrones, n)]
    if not faltan:
        return []
    return [f"{nombre}: su build se llevaría {' y '.join(n + ('/' if n == 'datos' else '') for n in faltan)} dentro "
            f"de la imagen: pon en {contexto}/.dockerignore (y en el de su Dockerfile, si tiene uno) las líneas "
            "`.env` y `datos`"]


def puerto_publico_valido(n: int) -> bool:
    """Ni los de sistema (<1024) ni los de las apps del estudio (8100-8999)."""
    return 1024 <= n <= 65535 and not 8100 <= n <= 8999


def leer_publicos(ruta: str) -> tuple[str, int]:
    """La puerta pública que decidió ella, o ValueError. Falla cerrado: un
    enlace, algo que no es un archivo, uno que no es de quien revisa (root en
    el servidor) o que otro puede escribir, o una línea que no es exactamente
    «servicio N/tcp», no abren nada."""
    try:
        st = os.lstat(ruta)
    except OSError as exc:
        raise ValueError(f"no se puede leer ({exc.strerror})") from exc
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise ValueError("no es un archivo normal")
    try:
        fd = os.open(ruta, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError as exc:
        raise ValueError(f"no se puede leer ({exc.strerror})") from exc
    with os.fdopen(fd, "rb") as f:
        # Lo que se lee es lo que se comprueba: el mismo archivo abierto.
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("no es un archivo normal")
        if st.st_uid != os.geteuid():
            raise ValueError("no lo escribió el estudio (no es de root)")
        if st.st_mode & 0o022:
            raise ValueError("otros lo pueden cambiar")
        contenido = f.read(200)
    m = LINEA_PUBLICA.match(contenido.decode("ascii", "replace"))
    if not m or not puerto_publico_valido(int(m.group(2))):
        raise ValueError("no es una línea «servicio N/tcp» con un puerto que se pueda abrir")
    return m.group(1), int(m.group(2))


def _imagen_fijada(imagen: str) -> bool:
    """Con su digest o con una versión que no sea `latest`: lo que corre en
    internet no cambia solo con un `pull`."""
    if "@sha256:" in imagen:
        return True
    ultima = imagen.rsplit("/", 1)[-1]
    return ":" in ultima and ultima.rsplit(":", 1)[1] not in ("", "latest")


def dentro(ruta: str, carpeta: str) -> bool:
    try:
        r = os.path.realpath(ruta)
        c = os.path.realpath(carpeta)
    except (OSError, ValueError):
        return False
    return r == c or r.startswith(c.rstrip("/") + "/")


def _redes_del_servicio(s: dict) -> list[str]:
    redes = s.get("networks")
    if isinstance(redes, dict):
        return [str(k) for k in redes]
    return [str(k) for k in redes] if isinstance(redes, list) else []


def _revisar_publico(nombre: str, s: dict, n: int, redes: dict | None = None) -> list[str]:
    """Las condiciones duras del servicio que ella abrió a internet. `redes`
    son las del compose (las de arriba), para saber cuáles son de fuera."""
    errores: list[str] = []
    for clave in ESPACIOS:
        if s.get(clave):
            errores.append(f"{nombre}: está en internet y no comparte nada con nadie: quita `{clave}`")
    for red in _redes_del_servicio(s):
        definida = (redes or {}).get(red)
        if isinstance(definida, dict) and definida.get("external"):
            errores.append(f"{nombre}: está en internet y no entra en redes de fuera (ni la del proxy): quita «{red}»")
    for g in s.get("group_add") or []:
        # Como número: «00» también es el 0. Un nombre puede ser cualquiera.
        if not re.fullmatch(r"[0-9]+", str(g).strip()) or int(str(g).strip()) == 0:
            errores.append(f"{nombre}: está en internet y sus `group_add` van con número y nunca 0 ({g})")
    puertos = s.get("ports") or []
    if len(puertos) != 1 or not isinstance(puertos[0], dict):
        errores.append(f"{nombre}: está en internet y publica exactamente un puerto, el {n}")
    else:
        p = puertos[0]
        if str(p.get("published") or "") != str(n):
            errores.append(f"{nombre}: publica el {p.get('published')}, y la puerta que decidiste es el {n}")
        if str(p.get("protocol") or "tcp") != "tcp":
            errores.append(f"{nombre}: la puerta es {n}/tcp, no {p.get('protocol')}")
        if str(p.get("host_ip") or "") not in TODAS:
            errores.append(f"{nombre}: la puerta va en todas las direcciones (\"{n}:…\"), no en {p.get('host_ip')}")
    if s.get("read_only") is not True:
        errores.append(f"{nombre}: está en internet y va con `read_only: true` (que no pueda cambiar sus archivos)")
    if "ALL" not in [str(c).upper() for c in (s.get("cap_drop") or [])]:
        errores.append(f"{nombre}: está en internet y va con `cap_drop: [ALL]` (sin permisos de sistema)")
    if not USUARIO_NO_ROOT.match(str(s.get("user") or "")):
        errores.append(f"{nombre}: está en internet y va con `user: \"uid:gid\"`, los dos con número y ninguno 0 "
                       "(`\"1000:1000\"`, o los de su imagen)")
    if s.get("build"):
        errores.append(f"{nombre}: está en internet y usa una imagen publicada (`image:`), no una que se construye aquí")
    imagen = str(s.get("image") or "")
    if not imagen:
        errores.append(f"{nombre}: le falta su `image:`")
    elif not _imagen_fijada(imagen):
        errores.append(f"{nombre}: `{imagen}` cambia sola; fíjala con su versión, o mejor con su digest (@sha256:…)")
    for v in s.get("volumes") or []:
        # Un tmpfs es memoria, no algo del servidor: no hace falta que sea de sólo lectura.
        if isinstance(v, dict) and v.get("type") != "tmpfs" and v.get("read_only") is not True:
            errores.append(f"{nombre}: está en internet y monta {v.get('source') or v.get('target')} "
                           "para escribir; sólo lectura (`:ro`)")
    return errores


def _revisar_claves_del_servidor(nombre: str, s: dict) -> list[str]:
    """Las claves que dan algo del servidor y no son montajes ni puertos."""
    errores: list[str] = []
    if s.get("use_api_socket"):
        errores.append(f"{nombre}: `use_api_socket` le da el socket de Docker, es decir, el servidor entero")
    if s.get("provider"):
        errores.append(f"{nombre}: `provider` hace que compose ejecute un programa en el servidor, como root")
    if s.get("device_cgroup_rules"):
        errores.append(f"{nombre}: `device_cgroup_rules` le da aparatos del servidor")
    if s.get("gpus"):
        errores.append(f"{nombre}: `gpus` le da aparatos del servidor")
    reservas = ((s.get("deploy") or {}).get("resources") or {}).get("reservations") if isinstance(s.get("deploy"), dict) else None
    if isinstance(reservas, dict) and reservas.get("devices"):
        errores.append(f"{nombre}: `deploy…devices` le da aparatos del servidor")
    if s.get("cgroup_parent"):
        errores.append(f"{nombre}: `cgroup_parent` lo saca de los límites que pone el servidor")
    if s.get("runtime"):
        errores.append(f"{nombre}: `runtime` cambia con qué se aísla el contenedor; va el de siempre")
    if s.get("oom_kill_disable"):
        errores.append(f"{nombre}: `oom_kill_disable` deja que se coma la memoria de todo el servidor")
    try:
        if int(s.get("oom_score_adj") or 0) < 0:
            errores.append(f"{nombre}: `oom_score_adj` negativo hace que, sin memoria, caigan antes otras apps")
    except (TypeError, ValueError):
        errores.append(f"{nombre}: no se entiende su `oom_score_adj`")
    for gancho in ("post_start", "pre_stop"):
        for g in s.get(gancho) or []:
            if isinstance(g, dict) and g.get("privileged"):
                errores.append(f"{nombre}: `{gancho}` con `privileged` le da el servidor entero")
    construir = s.get("build")
    if isinstance(construir, dict):
        for clave in sorted(set(construir) - CLAVES_DE_BUILD):
            errores.append(f"{nombre}: `build.{clave}` no se admite aquí")
        for clave in ("cache_from", "cache_to"):
            valores = construir.get(clave) or []
            for v in [valores] if isinstance(valores, str) else valores:
                texto = str(v)
                if "type=local" in texto or re.search(r"(^|,)\s*(src|dest)=", texto):
                    errores.append(f"{nombre}: `build.{clave}: {texto}` lee o escribe en una carpeta del servidor")
        if str(construir.get("network") or "") not in REDES_DE_BUILD:
            errores.append(f"{nombre}: `build.network: {construir.get('network')}` deja al build llegar a lo de "
                           "este servidor (127.0.0.1 y otras apps); va la de siempre")
        if construir.get("privileged"):
            errores.append(f"{nombre}: `build.privileged` le da el servidor entero al build")
        if construir.get("entitlements"):
            errores.append(f"{nombre}: `build.entitlements` le da permisos del servidor al build")
    return errores


def _enlace_en_el_camino(origen: str, carpeta: str) -> str | None:
    """El primer trozo del camino de `origen`, desde la carpeta de la app
    hacia abajo, que es un enlace (lstat), o None. Lo que aún no existe no es
    un enlace: lo crea Docker, como carpeta de verdad."""
    c = os.path.normpath(carpeta)
    o = os.path.normpath(origen)
    if o != c and not o.startswith(c.rstrip("/") + "/"):
        return None          # de fuera: eso ya lo dice `dentro`
    partes = [p for p in os.path.relpath(o, c).split(os.sep) if p not in ("", ".")]
    ruta = c
    for trozo in [""] + partes:
        ruta = os.path.join(ruta, trozo) if trozo else ruta
        try:
            if stat.S_ISLNK(os.lstat(ruta).st_mode):
                return ruta
        except OSError:
            return None
    return None


def _sus_certificados(nombre: str, v: dict, servicio_publico: str | None, certs: str | None) -> bool:
    """La ÚNICA excepción a «montajes sólo dentro de app/»: el servicio
    público monta EXACTAMENTE <raíz>/<app>/certs (la ruta la da construir.sh,
    no el compose), de sólo lectura, y que no sea un enlace."""
    if not (certs and servicio_publico and nombre == servicio_publico and v.get("read_only") is True):
        return False
    if os.path.normpath(str(v.get("source") or "")) != os.path.normpath(certs):
        return False
    try:
        return stat.S_ISDIR(os.lstat(certs).st_mode)
    except OSError:
        return False


def _origenes(config: dict, carpeta: str) -> list[tuple[tuple, str, str, bool]]:
    """Todo lo que Docker resuelve del servidor al levantar (o al reiniciar):
    [(clave, quién, ruta, se escribe)]. La clave dice qué cosa es, para no
    comparar un montaje consigo mismo; un volumen con nombre es uno solo
    aunque lo monten varios servicios."""
    origenes = []
    volumenes = config.get("volumes") or {}
    for nombre, s in (config.get("services") or {}).items():
        if not isinstance(s, dict):
            continue
        for i, v in enumerate(s.get("volumes") or []):
            if not isinstance(v, dict):
                continue
            escribe = v.get("read_only") is not True
            if v.get("type") == "bind" and v.get("source"):
                origenes.append((("bind", nombre, i), nombre, str(v["source"]), escribe))
            elif v.get("type") == "volume" and escribe:
                definido = volumenes.get(v.get("source")) if isinstance(volumenes, dict) else None
                opciones = definido.get("driver_opts") if isinstance(definido, dict) else None
                if isinstance(opciones, dict) and opciones.get("device"):
                    origenes.append((("vol", v.get("source")), nombre, str(opciones["device"]), True))
        construir = s.get("build")
        if isinstance(construir, dict):
            contexto = str(construir.get("context") or carpeta)
            if construir.get("context"):
                origenes.append((("contexto", nombre), nombre, contexto, False))
            if construir.get("dockerfile"):
                df = str(construir["dockerfile"])
                origenes.append((("dockerfile", nombre), nombre, df if os.path.isabs(df) else os.path.join(contexto, df), False))
            extra = construir.get("additional_contexts")
            pares = extra.items() if isinstance(extra, dict) else \
                (str(x).partition("=")[::2] for x in extra) if isinstance(extra, list) else ()
            for k, valor in pares:
                if _contexto_local(str(valor)):
                    origenes.append((("extra", nombre, k), nombre, str(valor), False))
        elif isinstance(construir, str):
            origenes.append((("contexto", nombre), nombre, construir, False))
    if isinstance(volumenes, dict):
        for nombre, v in volumenes.items():
            opciones = v.get("driver_opts") if isinstance(v, dict) else None
            if isinstance(opciones, dict) and opciones.get("device"):
                origenes.append((("vol", nombre), f"volumen «{nombre}»", str(opciones["device"]), False))
    for clase in ("secrets", "configs"):
        for nombre, d in (config.get(clase) or {}).items():
            if isinstance(d, dict) and d.get("file"):
                origenes.append(((clase, nombre), f"{clase} «{nombre}»", str(d["file"]), False))
    return origenes


def _revisar_montajes(config: dict, carpeta: str, publico: str | None = None, leidos=()) -> list[str]:
    """Que ningún contenedor pueda cambiar un origen por un enlace (C-0553 y
    segunda revisión de la 0.19). Docker resuelve los enlaces al levantar y
    al reiniciar, no al revisar: si un contenedor escribe en una carpeta que
    ES o CONTIENE un origen —de un montaje, un secreto, un `device`, el build—,
    puede cambiarlo por un enlace a <raíz>/<app>/ y otro (root) escribiría
    allí. Y ningún origen pasa ya por un enlace (lstat, desde app/)."""
    errores: list[str] = []
    # Lo que el servidor lee de app/ para revisar y levantar (el compose y su
    # .env) también es un origen: nadie lo escribe ni escribe donde está.
    origenes = _origenes(config, carpeta) + [(("leido", r), f"el servidor ({os.path.basename(r)})", r, False)
                                            for r in leidos]
    c = os.path.normpath(carpeta)
    certs = os.path.join(c, "certs")
    vistos = set()
    for _, quien, ruta, _ in origenes:
        enlace = _enlace_en_el_camino(ruta, carpeta)
        if enlace and (quien, enlace) not in vistos:
            vistos.add((quien, enlace))
            errores.append(f"{quien}: usa {ruta}, y {enlace} es un enlace; todo lo que se monta o se lee, "
                           "archivos y carpetas de verdad")
    for clave, quien, ruta, escribe in origenes:
        # certs/ sólo lo monta el público (y él, de sólo lectura): nadie más
        # la monta, ni una carpeta que la contenga, ni para leer.
        o = os.path.normpath(ruta)
        if clave[0] in ("bind", "vol") and quien != publico and (o == certs or certs.startswith(o.rstrip("/") + "/")):
            errores.append(f"{quien}: monta {o}, y ahí están los certificados (certs/): sólo los monta el servicio "
                           "de la puerta pública")
        if not escribe:
            continue
        origen = os.path.normpath(ruta)
        dentro_de = origen.rstrip("/") + "/"
        if origen == c:
            errores.append(f"{quien}: monta la carpeta entera de la app para escribir; monta sólo la de sus datos "
                           "(./datos), o la entera con `:ro`")
        if certs == origen or certs.startswith(dentro_de) or origen.startswith(certs + "/"):
            errores.append(f"{quien}: monta {origen} para escribir, y ahí están sus certificados (certs/); "
                           "móntala con `:ro`")
        for otra, de_quien, suya, _ in origenes:
            suya = os.path.normpath(suya)
            if otra != clave and (suya == origen or suya.startswith(dentro_de)):
                errores.append(f"{quien}: monta {origen} para escribir, y {'eso mismo' if suya == origen else 'esa carpeta contiene'} "
                               f"lo que usa {de_quien} ({suya}); sepáralas o móntala con `:ro`")
                break
    return errores


def _contexto_local(valor: str) -> bool:
    """Si un contexto extra del build es una carpeta de este servidor. Una
    imagen (`docker-image://`), otro servicio (`service:`) o una dirección
    (`https://`, `git://`) no lo son: no leen nada de aquí."""
    return not (re.match(r"^[a-z][a-z0-9+.-]*://", valor) or valor.startswith("service:"))


def _rutas(valor) -> list[str]:
    """Las rutas de `env_file` o `label_file`: un texto, una lista de textos
    o, en la forma larga, de `{path: …}`."""
    if isinstance(valor, (str, dict)):
        valor = [valor]
    if not isinstance(valor, list):
        return []
    return [str(v.get("path") or "") if isinstance(v, dict) else str(v) for v in valor]


def revisar(config: dict, carpeta: str, puerto: int, red: str | None = None,
            publico: tuple[str, int] | None = None, app: str | None = None,
            certs: str | None = None, leidos=()) -> list[str]:
    """Lo que está mal, una frase por cosa; vacío si se puede levantar.
    `publico` es la puerta que ella decidió (`leer_publicos`), o None. `app`
    dice qué volúmenes `external` son suyos; sin ella, ninguno."""
    errores: list[str] = []
    servicios = config.get("services")
    if not isinstance(servicios, dict) or not servicios:
        return ["el compose no tiene ningún servicio"]
    if config.get("include"):
        # `config` lo resuelve y no debería llegar; si llega, no se sabe qué trae.
        errores.append("`include` trae otro compose de fuera: todo va en el compose.yaml de la app")
    servicio_publico, n_publico = publico if publico else (None, None)
    if servicio_publico == "web":
        # `web` es el que va detrás del proxy, en 127.0.0.1: nunca el público.
        errores.append("«web» es el servicio que va detrás del proxy: el de la puerta pública tiene que ser otro")
    for nombre, s in servicios.items():
        if not isinstance(s, dict):
            errores.append(f"{nombre}: no se entiende su definición")
            continue
        if s.get("privileged"):
            errores.append(f"{nombre}: `privileged` le da el servidor entero; no hace falta para una app")
        if s.get("cap_add"):
            errores.append(f"{nombre}: `cap_add` le da permisos de administrador del servidor")
        if s.get("devices"):
            errores.append(f"{nombre}: `devices` le da aparatos del servidor")
        for opcion in s.get("security_opt") or []:
            if "unconfined" in str(opcion) or "disable" in str(opcion):
                errores.append(f"{nombre}: `security_opt: {opcion}` le quita el aislamiento")
        for clave in ("network_mode", "pid", "ipc", "userns_mode", "uts", "cgroup"):
            valor = str(s.get(clave) or "")
            if valor == "host" or valor.startswith("container:"):
                errores.append(f"{nombre}: `{clave}: {valor}` comparte el del servidor o el de otro contenedor")
            elif servicio_publico and nombre != servicio_publico and valor == f"service:{servicio_publico}":
                errores.append(f"{nombre}: `{clave}: {valor}` lo mete en el servicio que está en internet")
        if s.get("volumes_from"):
            errores.append(f"{nombre}: `volumes_from` monta lo de otro contenedor del servidor")
        if s.get("sysctls"):
            errores.append(f"{nombre}: `sysctls` cambia el núcleo del servidor; una app no lo necesita")
        for clave in NOMBRES_DE_OTRO:
            if s.get(clave):
                errores.append(f"{nombre}: `{clave}` puede darle el nombre o la dirección de otra app del servidor; "
                               "se llama por el nombre de su servicio")
        # Quinta revisión: el nombre de lo construido lo ponía el compose, y
        # `build` + `image: postgres:16` (o la de otra app) pisaba esa etiqueta.
        if s.get("build"):
            if s.get("image"):
                errores.append(f"{nombre}: con `build`, sin `image:`; su imagen la nombra el servidor "
                               f"(estudio-<app>_{nombre}) para que no pise la de nadie")
            if not COMPONENTE_DE_IMAGEN.match(f"estudio-{app or 'app'}_{nombre}"):
                errores.append(f"«{nombre}»: como nombre de servicio que se construye, sólo minúsculas, números "
                               "y separadores sueltos (- _ .)")
            errores += _revisar_lo_que_va_en_la_imagen(nombre, s.get("build"))
        elif s.get("image") and imagen_del_estudio(str(s["image"])):
            errores.append(f"{nombre}: `image: {s['image']}` es un nombre de las apps del estudio; usa una de un "
                           "registro (o constrúyela con `build`)")
        elif s.get("image") and referencia_invalida(str(s["image"])):
            errores.append(f"{nombre}: `image: {s['image']}` {referencia_invalida(str(s['image']))}")
        elif not s.get("image"):
            errores.append(f"{nombre}: sin `image:` ni `build`, no se sabe qué levantar")
        if "pull_policy" in s:
            # Con `never`, `pull` se lo saltaba y `up` tomaba lo que hubiera
            # en el servidor con ese nombre (o ese id): la imagen de otra app.
            errores.append(f"{nombre}: `pull_policy` lo pone el servidor (lo que no se construye, siempre del registro)")
        errores += _revisar_claves_del_servidor(nombre, s)
        construir = s.get("build")
        contexto = construir.get("context") if isinstance(construir, dict) else construir
        if contexto and not dentro(str(contexto), carpeta):
            errores.append(f"{nombre}: construye desde fuera de su carpeta ({contexto})")
        # Los contextos de más del build también se leen de este servidor
        # (C-0550 del hub): `additional_contexts: {llaves: /root/.ssh}` le
        # daba al build lo que quisiera.
        extra = construir.get("additional_contexts") if isinstance(construir, dict) else None
        pares = extra.items() if isinstance(extra, dict) else \
            (str(x).partition("=")[::2] for x in extra) if isinstance(extra, list) else ()
        for clave, valor in pares:
            if _contexto_local(str(valor)) and not dentro(str(valor), carpeta):
                errores.append(f"{nombre}: su build lee «{clave}» de {valor}, fuera de la carpeta de la app")
        # Lo que root lee del servidor y le pasa al contenedor (C-0551 del
        # hub): `env_file: /root/…` le metía en su entorno un archivo de root.
        for clave in ("env_file", "label_file"):
            for ruta in _rutas(s.get(clave)):
                if not ruta or not dentro(ruta, carpeta):
                    errores.append(f"{nombre}: `{clave}` lee {ruta or '?'}, fuera de la carpeta de la app")
        if isinstance(construir, dict):
            if construir.get("ssh"):
                errores.append(f"{nombre}: `build.ssh` le pasa al build el acceso SSH del servidor (sus llaves); "
                               "una app no lo necesita")
            dockerfile = construir.get("dockerfile")
            if dockerfile:
                ruta = dockerfile if os.path.isabs(str(dockerfile)) else os.path.join(str(contexto or carpeta), str(dockerfile))
                if not dentro(ruta, carpeta):
                    errores.append(f"{nombre}: su Dockerfile ({dockerfile}) está fuera de la carpeta de la app")
        for v in s.get("volumes") or []:
            if not isinstance(v, dict):
                continue
            if v.get("type") not in TIPOS_DE_MONTAJE:
                errores.append(f"{nombre}: un montaje de tipo «{v.get('type')}» no se admite (sólo bind, volume y "
                               "tmpfs); `image` montaba la imagen de otra app")
            if v.get("type") == "bind":
                origen = str(v.get("source") or "")
                if _sus_certificados(nombre, v, servicio_publico, certs):
                    continue
                if "docker.sock" in origen:
                    errores.append(f"{nombre}: montar el socket de Docker es darle el servidor entero")
                elif not dentro(origen, carpeta):
                    errores.append(f"{nombre}: monta {origen}, fuera de la carpeta de la app")
        if nombre == servicio_publico:
            errores += _revisar_publico(nombre, s, n_publico, config.get("networks") or {})
            continue
        for p in s.get("ports") or []:
            if not isinstance(p, dict):
                errores.append(f"{nombre}: no se entiende el puerto {p}")
                continue
            host_ip = str(p.get("host_ip") or "")
            publicado = str(p.get("published") or "")
            if n_publico and publicado == str(n_publico):
                errores.append(f"{nombre}: publica el {n_publico}, que es la puerta de «{servicio_publico}» y de nadie más")
            elif host_ip not in LOOPBACK:
                errores.append(f"{nombre}: publica el puerto {publicado or p.get('target')} a todo internet; "
                               f"va como \"127.0.0.1:${{PUERTO}}:{p.get('target')}\" (Docker se salta el cortafuegos)")
            elif publicado != str(puerto):
                errores.append(f"{nombre}: publica el {publicado}, y el de esta app es el {puerto} "
                               "(\"127.0.0.1:${PUERTO}:…\")")
    errores += _revisar_montajes(config, carpeta, servicio_publico, leidos)
    errores += _revisar_redes(config, red, app, servicio_publico)
    # `$` en una ruta: `config` la deja como `$$` y `up -f -` la vuelve a
    # interpolar, así que se revisaba una y se montaba otra (reproducido con
    # Docker de verdad el 9-dic). Ninguna ruta lleva `$`.
    con_dolar = [r for _, _, r, _ in _origenes(config, carpeta) if "$" in r]
    for s in servicios.values():
        if isinstance(s, dict):
            con_dolar += [r for clave in ("env_file", "label_file") for r in _rutas(s.get(clave)) if "$" in r]
    for ruta in dict.fromkeys(con_dolar):
        errores.append(f"{ruta}: una ruta con `$` no se puede revisar (compose la vuelve a leer); cámbiale el nombre")
    if config.get("models"):
        errores.append("`models` hace que el servidor descargue y corra modelos; una app no lo necesita aquí")
    # Las puertas de atrás: montan algo del servidor sin pasar por los
    # `volumes` del servicio (lo vio el revisor de C-0517).
    # Un volumen `external` es uno que ya existe en el servidor: si no es de
    # ESTA app (compose los llama `estudio-<app>_<nombre>`), son los datos de
    # otra (C-0550 del hub).
    propios = f"estudio-{app}_" if app else None
    for nombre, v in (config.get("volumes") or {}).items():
        # Uno que no es `external` pero lleva `name:` también reutiliza el que
        # ya exista con ese nombre (C-0551 del hub). Sin `name`, compose le
        # pone `estudio-<app>_<nombre>`: suyo.
        if isinstance(v, dict) and (v.get("external") or v.get("name")):
            real = str(v.get("name") or nombre)
            if not propios or not real.startswith(propios):
                errores.append(f"volumen «{real}»: es de fuera de esta app (otra app o el servidor); "
                               "sus datos van en un volumen suyo o en ./datos")
        # Lista de ADMITIDOS: el driver de siempre, y si lleva opciones, sólo
        # un bind a una carpeta suya. Cualquier otro driver u opción puede
        # montar lo que sea (nfs, cifs, un plugin, opciones de montaje).
        if v is not None and not isinstance(v, dict):
            errores.append(f"volumen «{nombre}»: no se entiende su definición")
            continue
        v = v or {}
        if str(v.get("driver") or "local") != "local":
            errores.append(f"volumen «{nombre}»: el driver «{v.get('driver')}» no se admite; va el de siempre (local)")
        opciones = v.get("driver_opts")
        if opciones:
            if not (isinstance(opciones, dict) and set(opciones) == {"type", "o", "device"}
                    and str(opciones["type"]) == "none" and str(opciones["o"]) == "bind"):
                errores.append(f"volumen «{nombre}»: sus `driver_opts` sólo pueden ser {{type: none, o: bind, "
                               "device: una carpeta de la app}")
            elif not dentro(str(opciones["device"]), carpeta):
                errores.append(f"volumen «{nombre}»: monta {opciones['device']}, fuera de la carpeta de la app")
    for clase in ("secrets", "configs"):
        for nombre, d in (config.get(clase) or {}).items():
            archivo = d.get("file") if isinstance(d, dict) else None
            if archivo and not dentro(str(archivo), carpeta):
                errores.append(f"{clase} «{nombre}»: lee {archivo}, fuera de la carpeta de la app")
    return errores


def limites(config: dict, app: str, memoria: str, cpus: str, red: str | None = None,
            publico: tuple[str, int] | None = None) -> dict:
    """Lo que se le suma al compose: memoria y CPU por servicio y, con `red`,
    el servicio `web` en la red del proxy con un nombre fijo. Al servicio
    público, sus límites duros (`LIMITES_PUBLICO`)."""
    servicios = {}
    for nombre, s in (config.get("services") or {}).items():
        # Sin NET_RAW: en la red del proxy, compartida, un contenedor con
        # sockets crudos podía mentir por ARP y quedarse el tráfico de otra.
        servicios[nombre] = {"mem_limit": memoria, "cpus": float(cpus), "restart": "unless-stopped",
                             "cap_drop": ["NET_RAW"]}
        if isinstance(s, dict) and s.get("build"):
            # Un nombre que sólo esta app puede producir (quinta revisión).
            servicios[nombre]["image"] = f"estudio-{app}_{nombre}"
        else:
            # Siempre del registro, nunca lo que haya en el servidor (sexta).
            servicios[nombre]["pull_policy"] = "always"
        if publico and nombre == publico[0]:
            servicios[nombre].update(json.loads(json.dumps(LIMITES_PUBLICO)))
    # La red del proxy ya no va aquí: la conecta construir.sh (sexta revisión).
    return {"services": servicios}


def revisar_volumenes_existentes(config: dict, carpeta: str, app: str, existentes: list) -> list[str]:
    """Los volúmenes `estudio-<app>_*` que YA existen (`docker volume
    inspect`). Compose usa el que hay aunque el compose diga otra cosa: uno
    creado antes con otra carpeta se montaría sin que nadie lo revisara."""
    errores: list[str] = []
    prefijo = f"estudio-{app}_"
    declarados = {}
    for clave, v in (config.get("volumes") or {}).items():
        v = v if isinstance(v, dict) else {}
        declarados[str(v.get("name") or prefijo + str(clave))] = v
    for vol in existentes if isinstance(existentes, list) else []:
        nombre = str(vol.get("Name") or "") if isinstance(vol, dict) else ""
        if not nombre.startswith(prefijo):
            continue
        opciones = {str(k): str(x) for k, x in (vol.get("Options") or {}).items()}
        quitar = f"quítalo a mano si no guarda nada suyo (docker volume rm {nombre}) y vuelve a publicar"
        if (vol.get("Driver") or "local") != "local":
            errores.append(f"el volumen {nombre} ya existe con el driver «{vol.get('Driver')}»: {quitar}")
            continue
        dev = opciones.get("device")
        if dev is not None:
            if "$" in dev or not dentro(dev, carpeta) or _enlace_en_el_camino(dev, carpeta):
                errores.append(f"el volumen {nombre} ya existe y monta {dev}, fuera de la carpeta de la app o por "
                               f"un enlace: {quitar}")
                continue
        if nombre in declarados:
            esperadas = {str(k): str(x) for k, x in (declarados[nombre].get("driver_opts") or {}).items()}
            if opciones != esperadas:
                errores.append(f"el volumen {nombre} ya existe con otras opciones que las del compose: {quitar}")
    return errores


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--carpeta", required=True)
    ap.add_argument("--puerto", type=int, required=True)
    ap.add_argument("--app", required=True)
    ap.add_argument("--memoria", default="256m")
    ap.add_argument("--cpus", default="0.5")
    ap.add_argument("--red")
    ap.add_argument("--publicos", help="el archivo de la puerta pública que ella decidió, si lo hay")
    ap.add_argument("--original", required=True, help="el compose.yaml tal como está, para lo que `config` ya resolvió")
    ap.add_argument("--volumenes", help="`docker volume inspect` de los estudio-<app>_* que ya existen (JSON)")
    ap.add_argument("--certs", help="<raíz>/<app>/certs: la única ruta de fuera que puede montar el público, de sólo lectura")
    a = ap.parse_args(argv)
    publico = None
    if a.publicos:
        try:
            publico = leer_publicos(a.publicos)
        except ValueError as exc:
            print(f"✗ la puerta pública de esta app no es de fiar ({exc}): no se levanta. "
                  "Ciérrala y vuelve a abrirla con su sí.", file=sys.stderr)
            return 1
    try:
        config = json.load(sys.stdin)
    except (ValueError, OSError):
        print("✗ no se pudo leer el compose resuelto", file=sys.stderr)
        return 1
    existentes = []
    if a.volumenes:
        try:
            with open(a.volumenes) as f:
                existentes = json.load(f)
        except (ValueError, OSError):
            print("✗ no se pudieron leer los volúmenes que ya existen", file=sys.stderr)
            return 1
    leidos = (a.original, os.path.join(a.carpeta, ".env"))
    errores = (revisar_original(a.original)
               + revisar(config, a.carpeta, a.puerto, a.red, publico, a.app, a.certs, leidos)
               + revisar_volumenes_existentes(config, a.carpeta, a.app, existentes))
    if errores:
        for e in errores:
            print(f"✗ {e}", file=sys.stderr)
        return 1
    json.dump(limites(config, a.app, a.memoria, a.cpus, a.red, publico), sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
