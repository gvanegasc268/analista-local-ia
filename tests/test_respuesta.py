import pytest

from analista.plan import Plan
from analista.respuesta import formatear, redactar
from analista.servicio import ejecutar


@pytest.mark.parametrize(
    ("valor", "formato", "texto"),
    [
        (1_563_035_825_000, "pesos", "$1,56 billones"),
        (-138_037_747_000, "pesos", "−$138,04 mil millones"),
        (2_380_000, "pesos", "$2,38 millones"),
        (850, "pesos", "$850"),
        (0.0408, "porcentaje", "4,1 %"),
        (0.2284, "variacion", "+22,8 %"),
        (-0.0069, "puntos", "−0,7 puntos"),
        (-0.0001, "variacion", "0,0 %"),
        (1.5, "veces", "1,50 veces"),
        (12345, "conteo", "12.345"),
        (None, "pesos", "sin dato"),
    ],
)
def test_formato_colombiano(valor, formato, texto):
    assert formatear(valor, formato) == texto


def redactado(almacen, **campos):
    plan = Plan(alcance="consulta", **campos)
    columnas, filas, extra = ejecutar(almacen, plan)
    return redactar(plan, columnas, filas, extra["nombres"])


QUINDIO = [{"campo": "departamento", "valores": ["Quindío"]}]
BIOMAX = [{"campo": "empresa", "valores": ["Biomax"]}]
MAS_DE_UN_BILLON = [{"metrica": "ingresos", "operador": ">", "valor": 1, "unidad": "billones"}]


@pytest.mark.parametrize(
    ("campos", "frase"),
    [
        ({"filtros": QUINDIO}, "Ingresos en Quindío en 2025: $577,97 mil millones."),
        ({"filtros": QUINDIO, "anios": [2023]}, "Ingresos en Quindío en 2023: $523,97 mil millones."),
        (
            {"filtros": BIOMAX, "agrupar_por": ["anio"]},
            "Ingresos de BIOMAX BIOCOMBUSTIBLES S.A.: de $3,05 billones en 2022 a $4,46 billones en 2025.",
        ),
        (
            {"filtros": QUINDIO, "agrupar_por": ["departamento", "anio"], "anios": [2023, 2025]},
            "Ingresos en 2025: Quindío $577,97 mil millones (en 2023, $523,97 mil millones).",
        ),
        (
            {"filtros": BIOMAX, "agrupar_por": ["empresa"], "metricas": ["ingresos", "utilidad_neta"]},
            "Resultados de BIOMAX BIOCOMBUSTIBLES S.A. en 2025: "
            "ingresos $4,46 billones y utilidad neta $90,45 mil millones.",
        ),
        (
            {"filtros": QUINDIO, "variacion": True, "anios": [2023, 2025]},
            "Ingresos en Quindío: +10,3 % en 2025 frente a 2023, de $523,97 mil millones a $577,97 mil millones.",
        ),
        (
            {"filtros": [{"campo": "departamento", "valores": ["Vaupés"]}]},
            "No hay datos que cumplan esas condiciones.",
        ),
    ],
)
def test_frase_dice_metrica_filtros_y_periodo(almacen, campos, frase):
    assert redactado(almacen, **{"metricas": ["ingresos"], **campos}) == frase


@pytest.mark.parametrize(
    ("campos", "inicio"),
    [
        ({"orden": {"metrica": "ingresos"}}, "El departamento con más ingresos en 2025 es Bogotá D. C.: $11,35"),
        ({"orden": {"metrica": "ingresos", "direccion": "asc"}}, "El departamento con menos ingresos en 2025 es "),
        ({"metricas": ["numero_empresas"]}, "El departamento con más empresas en 2025 es "),
        ({"variacion": True}, "El departamento que más creció en ingresos en 2025 frente a 2024 es "),
        ({"umbrales": MAS_DE_UN_BILLON}, "Hay 2 con ingresos por encima de $1 billón. El departamento con más"),
    ],
)
def test_frase_de_un_ranking(almacen, campos, inicio):
    frase = redactado(almacen, **{"metricas": ["ingresos"], "agrupar_por": ["departamento"], **campos})
    assert frase.startswith(inicio), frase
