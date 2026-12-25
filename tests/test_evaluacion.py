import json
from collections import Counter
from pathlib import Path

import pytest

from analista.plan import Plan
from analista.servicio import ejecutar
from entrenamiento.generar import compacto, llave
from evaluacion.comparar import equivalentes

BANCO = Path(__file__).parents[1] / "evaluacion" / "preguntas.jsonl"


@pytest.fixture(scope="module")
def banco() -> list[dict]:
    return [json.loads(linea) for linea in BANCO.read_text(encoding="utf-8").splitlines()]


def test_el_banco_tiene_planes_validos_y_preguntas_unicas(banco):
    for caso in banco:
        Plan.model_validate(caso["plan"])
        if "anterior" in caso:
            assert Plan.model_validate(caso["anterior"]).compacto() == caso["anterior"]
    assert len({llave(c) for c in banco}) == len({c["id"] for c in banco}) == len(banco)
    assert Counter(c["id"].split("-")[0] for c in banco) == {"ajuste": 50, "prueba": 100}


def comparar(almacen, referencia: dict, obtenido: dict) -> bool:
    plan = Plan.model_validate({"alcance": "consulta", **referencia})
    columnas, esperadas, _ = ejecutar(almacen, plan)
    filas = ejecutar(almacen, Plan.model_validate({"alcance": "consulta", **obtenido}))[1]
    return equivalentes(plan, columnas, esperadas, filas)


RANKING = {"metricas": ["ingresos"], "agrupar_por": ["empresa"], "anios": [2025], "orden": {"metrica": "ingresos"}}


@pytest.mark.parametrize(
    ("referencia", "obtenido", "iguales"),
    [
        # Otro plan que llega al mismo resultado
        ({"metricas": ["ingresos"]}, {"metricas": ["ingresos"], "anios": [2025]}, True),
        ({"metricas": ["ingresos"]}, {"metricas": ["ingresos", "activos"]}, True),
        ({"metricas": ["ingresos"]}, {"metricas": ["ingresos"], "anios": [2024]}, False),
        ({"metricas": ["ingresos"]}, {"metricas": ["ingresos"], "agrupar_por": ["departamento"]}, False),
        # Un ranking sin cantidad acepta los primeros, pero en orden y al menos tres
        (RANKING, {**RANKING, "limite": 5}, True),
        (RANKING, {**RANKING, "limite": 2}, False),
        (RANKING, {**RANKING, "orden": {"metrica": "ingresos", "direccion": "asc"}}, False),
        # Si la pregunta dice cuántos, tienen que ser esos
        ({**RANKING, "limite": 2}, {**RANKING, "limite": 5}, False),
    ],
)
def test_criterio_de_acierto(almacen, referencia, obtenido, iguales):
    assert comparar(almacen, referencia, obtenido) is iguales


def test_los_planes_de_entrenamiento_no_llevan_campos_vacios():
    plan = compacto({"alcance": "consulta", "metricas": ["ingresos"], "filtros": [], "anios": [], "limite": None})
    assert plan == {"alcance": "consulta", "metricas": ["ingresos"]}
