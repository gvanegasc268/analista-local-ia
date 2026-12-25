import json

import pytest
from pydantic import ValidationError

from analista.plan import Plan
from analista.prompt import EJEMPLOS, esquema, sistema
from analista.semantica import DIMENSIONES, METRICAS


def test_rechaza_lo_que_no_esta_en_el_modelo_semantico():
    for malo in (
        {"alcance": "consulta", "metricas": ["empleados"]},
        {"alcance": "consulta", "metricas": ["ingresos"], "anios": [2018]},
        {"alcance": "consulta", "metricas": ["ingresos"], "sql": "DROP TABLE estados"},
        {"alcance": "consulta", "metricas": ["ingresos"], "filtros": [{"campo": "sector", "valores": ["Minería"]}]},
        {"alcance": "consulta"},
    ):
        with pytest.raises(ValidationError):
            Plan.model_validate(malo)


def test_la_variacion_no_se_abre_por_anio():
    with pytest.raises(ValidationError, match="ya compara"):
        Plan(alcance="consulta", metricas=["ingresos"], agrupar_por=["anio"], variacion=True)


def test_el_prompt_nombra_todas_las_metricas_y_dimensiones():
    for nombre in (*METRICAS, *DIMENSIONES):
        assert f"- {nombre}: " in sistema()


def test_los_ejemplos_del_prompt_son_planes_validos():
    for _, plan in EJEMPLOS:
        Plan.model_validate(plan)


def test_el_esquema_cubre_los_campos_del_plan():
    consulta, fuera = esquema()["anyOf"]
    assert set(consulta["properties"]) == set(Plan.model_fields)
    assert fuera["properties"] == {"alcance": {"const": "fuera_de_alcance"}}
    json.dumps(esquema())
