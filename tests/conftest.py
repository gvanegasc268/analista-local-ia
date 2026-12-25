"""Base de prueba con filas reales de la fuente.

`datos/muestra.csv` trae, tal como se publicaron, los reportes de 2022 a 2025 de nueve empresas
escogidas porque tienen los casos difíciles: consolidados, filas duplicadas, un estado radicado
en pesos y tildes dañadas.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from analista import base, fuente
from analista.almacen import Almacen

ANIOS = (2022, 2023, 2024, 2025)
CAMPOS = ["nit", "numero_radicado", "punto_entrada", "valor"]


@pytest.fixture(scope="session")
def muestra() -> list[dict]:
    with (Path(__file__).parent / "datos" / "muestra.csv").open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


@pytest.fixture(scope="session")
def ruta_base(tmp_path_factory, muestra):
    carpeta = tmp_path_factory.mktemp("crudo")
    for anio in ANIOS:
        for concepto in fuente.CONCEPTOS:
            with fuente.archivo(carpeta, concepto, anio).open("w", encoding="utf-8", newline="") as f:
                hoja = csv.DictWriter(f, CAMPOS, extrasaction="ignore")
                hoja.writeheader()
                hoja.writerows(r for r in muestra if r["columna"] == concepto.columna and r["anio"] == str(anio))
    destino = tmp_path_factory.mktemp("datos") / "prueba.duckdb"
    base.construir(carpeta, destino, ANIOS)
    return destino


@pytest.fixture(scope="session")
def almacen(ruta_base) -> Almacen:
    return Almacen(ruta_base)
