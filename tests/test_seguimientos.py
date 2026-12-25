"""Los cambios sobre el plan anterior con los que se entrena la conversación."""

import json
import random
from contextlib import suppress

import pytest

from analista.almacen import NombreNoEncontrado
from analista.compilador import PlanFueraDeAlcance
from analista.plan import Plan
from analista.servicio import ejecutar
from entrenamiento import seguimientos
from entrenamiento.generar import compacto


class Azar:
    """Las piezas del generador que usan los seguimientos, sin leer la base completa."""

    empresas = ("Bavaria", "Cementos Argos", "Postobón")

    def __init__(self, semilla: int):
        self.r = random.Random(semilla)

    def uno(self, *opciones):
        return self.r.choice(opciones[0] if len(opciones) == 1 else opciones)

    def si(self, probabilidad: float) -> bool:
        return self.r.random() < probabilidad

    def metrica(self, _=0.3) -> str:
        return self.uno("ingresos", "utilidad_neta", "margen_neto", "activos")

    def nombre(self, m: str) -> str:
        return m

    def lugar(self):
        return {"campo": "departamento", "valores": ["Quindío"]}, "en Quindío"

    def exclusion(self):
        return {"campo": "departamento", "valores": ["Bogotá D. C."], "excluir": True}, "sin Bogotá"


ANTERIORES = [
    {"metricas": ["ingresos"]},
    {"metricas": ["ingresos"], "anios": [2021]},
    {"metricas": ["margen_neto"], "agrupar_por": ["anio"], "filtros": [{"campo": "sector", "valores": ["Comercio"]}]},
    {"metricas": ["ingresos"], "filtros": [{"campo": "empresa", "valores": ["Bavaria"]}], "anios": [2024]},
    {
        "metricas": ["utilidad_neta"],
        "agrupar_por": ["empresa"],
        "anios": [2025],
        "orden": {"metrica": "utilidad_neta", "direccion": "desc"},
        "limite": 10,
    },
    {"metricas": ["activos"], "agrupar_por": ["sector"], "variacion": True},
]


@pytest.mark.parametrize("anterior", ANTERIORES, ids=lambda p: "-".join(p))
def test_todo_seguimiento_da_un_plan_valido_que_se_ejecuta(almacen, anterior):
    anterior = {"alcance": "consulta", **anterior}
    original = json.dumps(anterior)
    g = Azar(1)
    for _ in range(150):
        plan, texto = seguimientos.continuar(g, anterior)
        assert texto
        if plan is None:
            continue
        assert compacto(plan) != compacto(anterior), texto
        with suppress(NombreNoEncontrado, PlanFueraDeAlcance):  # la muestra trae nueve empresas
            ejecutar(almacen, Plan.model_validate(plan))
    assert json.dumps(anterior) == original


@pytest.mark.parametrize(
    ("cambio", "anterior", "esperado"),
    [
        (seguimientos.abrir, {"metricas": ["ingresos"], "umbrales": [{}]}, None),
        (seguimientos.invertir, {"metricas": ["ingresos"]}, None),
        (seguimientos.otra_empresa, {"metricas": ["ingresos"]}, None),
        (seguimientos.crecimiento, {"metricas": ["ingresos"], "anios": [2021]}, None),
    ],
)
def test_no_propone_cambios_sin_sentido(cambio, anterior, esperado):
    assert cambio(Azar(3), anterior) is esperado
