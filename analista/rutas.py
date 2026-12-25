"""Rutas del proyecto. Todo se resuelve desde la raíz o desde ANALISTA_HOME."""

from __future__ import annotations

import os
from pathlib import Path

RAIZ = Path(os.environ.get("ANALISTA_HOME") or Path(__file__).resolve().parent.parent)
DATOS = RAIZ / "datos"
CRUDO = DATOS / "crudo"
BASE = DATOS / "analista.duckdb"
MODELOS = RAIZ / "modelos"
HERRAMIENTAS = RAIZ / "herramientas"
