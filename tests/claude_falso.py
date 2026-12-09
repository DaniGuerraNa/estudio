#!/usr/bin/env python3
"""Un `claude` falso para las pruebas: lee stdin y emite el `stream-json`
medido el 26-nov (init, rate_limit_event, assistant con tool_use y texto,
result). Apunta en FALSO_LOG con qué argumentos y entorno lo llamaron.

Palabras que cambian lo que hace, si van en el mensaje:
  LENTO    se queda esperando un minuto a mitad de turno (para matarlo)
  GOTEO    trabaja 8 s dando señales cada medio segundo (un tool_use y su
           tool_result, como una tarea larga que avanza)
  PERMISO  el resultado trae un permission_denials
  PIDE     igual, con una orden que se puede conceder (make build)
  INTERNET WebFetch negado tres veces y un curl con ; en la URL
  TARJETA  usa la orden del estudio ($ESTUDIO_CLI) para dejar una tarjeta
  ERROR    el resultado es is_error
  PASOS    dos órdenes con su descripción, con una pausa entre ellas
  BUCLE    tras el resultado sigue vivo y abre otro turno solo, como el real
           cuando una tarea en segundo plano le avisa (medido el 27-nov)
"""
import json
import os
import shlex
import subprocess
import sys
import time
import uuid

args = sys.argv[1:]
entrada = sys.stdin.read()
if not entrada.strip():
    print("Error: Input must be provided either through stdin or as a prompt argument when using --print", file=sys.stderr)
    sys.exit(1)
sid = args[args.index("--resume") + 1] if "--resume" in args else str(uuid.uuid4())
if os.environ.get("FALSO_LOG"):
    with open(os.environ["FALSO_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"args": args, "stdin": entrada, "cwd": os.getcwd(),
                            "autocompact": os.environ.get("CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"),
                            "cli": os.environ.get("ESTUDIO_CLI"),
                            "servidor": os.environ.get("ESTUDIO_SERVIDOR"),
                            "sin_autoactualizar": os.environ.get("DISABLE_AUTOUPDATER")}, ensure_ascii=False) + "\n")


if "--resume" in args and os.environ.get("FALSO_SESIONES_PERDIDAS") and sid in open(os.environ["FALSO_SESIONES_PERDIDAS"]).read():
    # Lo que contesta el real (2.1.322, medido el 27-nov) si no encuentra la conversación.
    print(json.dumps({"type": "result", "subtype": "error_during_execution", "is_error": True, "num_turns": 0,
                      "session_id": sid, "permission_denials": [],
                      "errors": [f"No conversation found with session ID: {sid}"]}), flush=True)
    sys.exit(1)


def emitir(d):
    print(json.dumps(d, ensure_ascii=False), flush=True)


modelo = "claude-opus-5-5"
uso = {"input_tokens": 6, "cache_creation_input_tokens": 1200, "cache_read_input_tokens": 60000, "output_tokens": 40}
emitir({"type": "system", "subtype": "init", "session_id": sid, "model": modelo, "claude_code_version": "9.9.9-falso",
        "cwd": os.getcwd(), "tools": [], "permissionMode": "acceptEdits"})
emitir({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "resetsAt": 1795791600, "rateLimitType": "seven_day",
        "unifiedWindows": {"seven_day": {"utilization": 0.42, "resetsAt": 1795791600, "status": "allowed"}}}})
emitir({"type": "assistant", "message": {"content": [{"type": "thinking", "thinking": "borrador que no se enseña"}], "usage": uso}})
emitir({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Write", "input": {"file_path": os.path.join(os.getcwd(), "app/models.py")}}], "usage": uso}})
emitir({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Write", "input": {"file_path": os.path.join(os.getcwd(), "app/models.py")}}], "usage": uso}})
if "PASOS" in entrada:
    for desc in ("instalar las dependencias", "levantar la app de prueba"):
        emitir({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "make x", "description": desc}}], "usage": uso}})
        time.sleep(3)
if "LENTO" in entrada:
    time.sleep(60)
if "GOTEO" in entrada:
    for i in range(16):
        time.sleep(0.5)
        if i % 2:
            emitir({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": f"g{i}", "content": "ok"}]}})
        else:
            emitir({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"g{i + 1}", "name": "Bash",
                    "input": {"command": "make x", "description": f"paso {i // 2 + 1}"}}], "usage": uso}})
if "TARJETA" in entrada:
    subprocess.run(shlex.split(os.environ["ESTUDIO_CLI"]) + ["tarjeta", "--tipo", "decide", "--titulo", "Cómo paga",
                                                           "--texto", "Te recomiendo efectivo", "--opcion", "Efectivo", "--opcion", "Tarjeta"], check=True)
emitir({"type": "assistant", "message": {"content": [{"type": "text", "text": "Listo: " + entrada.strip().splitlines()[-1][:60]}], "usage": uso}})
negados = [{"tool_name": "Bash", "tool_use_id": "t1", "tool_input": {"command": "git push origin main"}}] if "PERMISO" in entrada else []
if "PIDE" in entrada:
    negados.append({"tool_name": "Bash", "tool_use_id": "t2", "tool_input": {"command": "make build"}})
if "INTERNET" in entrada:
    # 29-nov: WebFetch tres veces y un curl con & en la URL, como en su chat.
    for i in range(3):
        negados.append({"tool_name": "WebFetch", "tool_use_id": f"w{i}", "tool_input": {"url": "https://nominatim.openstreetmap.org/search?q=x&format=json"}})
    negados.append({"tool_name": "Bash", "tool_use_id": "c1", "tool_input": {"command": 'curl -s "https://router.project-osrm.org/route/v1/driving/-89.5,21.0;-89.6,20.9?overview=false"'}})
emitir({"type": "result", "subtype": "success", "is_error": "ERROR" in entrada, "result": "Fallo simulado" if "ERROR" in entrada else "Listo",
        "session_id": sid, "total_cost_usd": 0.01, "usage": uso,
        "modelUsage": {modelo: {"contextWindow": 200000, "inputTokens": 6}}, "permission_denials": negados})
if "BUCLE" in entrada:
    for _ in range(30):
        time.sleep(1)
        emitir({"type": "system", "subtype": "task_notification"})
        emitir({"type": "system", "subtype": "init", "session_id": sid, "model": modelo})
        emitir({"type": "assistant", "message": {"content": [{"type": "text", "text": "La app se había apagado y ya la volví a encender"}], "usage": uso}})
        emitir({"type": "result", "subtype": "success", "is_error": False, "result": "otra vez", "session_id": sid, "usage": uso})
