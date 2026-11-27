#!/usr/bin/env python3
"""Como el claude real: ante SIGTERM sale con 143 en vez de morir por la señal.

Así lo hace cli.js, y es lo que pasa en un apagado ordenado (systemd manda
SIGTERM a todo el grupo). El resto, igual que claude_falso.py.
"""
import runpy
import signal
import sys
from pathlib import Path

signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
sys.argv = ["claude_falso.py"] + sys.argv[1:]
runpy.run_path(str(Path(__file__).with_name("claude_falso.py")), run_name="__main__")
