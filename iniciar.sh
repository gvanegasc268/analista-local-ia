#!/usr/bin/env bash
# Primera vez: crea el entorno, descarga el motor, el modelo y los datos. Después solo abre la aplicación.
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
  .venv/bin/python -m pip install --quiet --disable-pip-version-check -e .
fi
.venv/bin/python -m analista preparar
exec .venv/bin/python -m analista abrir
