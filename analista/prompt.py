"""Prompt y esquema de salida. Los dos se generan desde el modelo semántico."""

from __future__ import annotations

import json
from functools import lru_cache

from .semantica import ANIO_MAX, ANIO_MIN, DIMENSIONES, METRICAS, UNIDADES

EJEMPLOS = (
    (
        "¿Cuánto vendieron las empresas de Caldas en 2023?",
        {
            "alcance": "consulta",
            "metricas": ["ingresos"],
            "filtros": [{"campo": "departamento", "valores": ["Caldas"]}],
            "anios": [2023],
        },
    ),
    (
        "Top 5 de empresas de transporte con mayor utilidad neta",
        {
            "alcance": "consulta",
            "metricas": ["utilidad_neta"],
            "agrupar_por": ["empresa"],
            "filtros": [{"campo": "sector", "valores": ["Transporte y almacenamiento"]}],
            "orden": {"metrica": "utilidad_neta", "direccion": "desc"},
            "limite": 5,
        },
    ),
    (
        "¿Qué departamentos crecieron más en activos en 2024 frente a 2023?",
        {
            "alcance": "consulta",
            "metricas": ["activos"],
            "agrupar_por": ["departamento"],
            "anios": [2024],
            "variacion": True,
            "orden": {"metrica": "activos", "direccion": "desc"},
        },
    ),
    (
        "Evolución del margen neto de las empresas avícolas",
        {
            "alcance": "consulta",
            "metricas": ["margen_neto"],
            "agrupar_por": ["anio"],
            "filtros": [{"campo": "actividad", "valores": ["aves de corral"]}],
        },
    ),
    (
        "Empresas del Huila con patrimonio superior a 200 mil millones en 2022",
        {
            "alcance": "consulta",
            "metricas": ["patrimonio"],
            "agrupar_por": ["empresa"],
            "filtros": [{"campo": "departamento", "valores": ["Huila"]}],
            "anios": [2022],
            "umbrales": [{"metrica": "patrimonio", "operador": ">", "valor": 200, "unidad": "miles_de_millones"}],
        },
    ),
    (
        "¿Cuántas empresas de comercio tuvieron pérdidas en 2021?",
        {
            "alcance": "consulta",
            "metricas": ["numero_empresas"],
            "filtros": [{"campo": "sector", "valores": ["Comercio"]}],
            "anios": [2021],
            "umbrales": [{"metrica": "utilidad_neta", "operador": "<", "valor": 0, "unidad": "pesos"}],
        },
    ),
    ("¿Cuántos empleados tiene Alpina?", {"alcance": "fuera_de_alcance"}),
)


def _metricas() -> str:
    lineas = []
    for m in METRICAS.values():
        sinonimos = f" También: {', '.join(m.sinonimos)}." if m.sinonimos else ""
        lineas.append(f"- {m.nombre}: {m.definicion}{sinonimos}")
    return "\n".join(lineas)


def _dimensiones() -> str:
    lineas = []
    for d in DIMENSIONES.values():
        valores = f" Valores: {', '.join(d.valores)}." if d.valores else ""
        lineas.append(f"- {d.nombre}: {d.definicion}{valores}")
    return "\n".join(lineas)


@lru_cache(maxsize=1)
def sistema() -> str:
    """Prompt fijo: no cambia entre preguntas para que el servidor reutilice su caché."""
    ejemplos = "\n\n".join(f"Pregunta: {p}\nPlan: {json.dumps(plan, ensure_ascii=False)}" for p, plan in EJEMPLOS)
    return f"""Conviertes preguntas en español en un plan de consulta en JSON. Los datos son los estados \
financieros anuales de las empresas colombianas vigiladas por Supersociedades, de {ANIO_MIN} a {ANIO_MAX}.

Métricas:
{_metricas()}

Dimensiones:
{_dimensiones()}

Reglas:
- Incluye solo lo que la pregunta pide y omite los campos que no apliquen. No agregues filtros por tu cuenta.
- anios: solo los años escritos en la pregunta. Si no hay ninguno, no pongas anios: se usa el más reciente.
- agrupar_por: cómo se abre el resultado («por sector», «qué empresas», «cada año»). «Evolución» o «histórico» \
agrupa por anio. «Las empresas del Quindío» o «cuántas empresas» piden un solo total: no agrupan.
- filtros: restringen los datos a un lugar, un sector o una empresa. excluir en true para «sin», «excepto» o «fuera de».
- umbrales: condiciones de monto. En unidad, «mil millones» es miles_de_millones y «millones» es millones; 60 % es \
valor 60 y unidad porcentaje.
- variacion: true cuando se pregunta cuánto creció, cayó o cambió algo, o por la comparación con el año anterior. En \
anios va el año final; si se comparan dos años que no son seguidos, van los dos.
- orden y limite: para «mayores», «menores» o «top N». «Cuál es la que más» lleva limite 1.
- alcance: fuera_de_alcance si piden datos que no están (empleados, precios, impuestos por persona, proyecciones), \
otros países, otros años, opiniones o cualquier tema que no sea estados financieros.

{ejemplos}"""


CONTINUAR = (
    "La pregunta puede continuar la anterior («¿y en 2023?», «ahora por sector»). Si la continúa, devuelve "
    "completo el plan anterior con ese cambio. Si es una pregunta nueva, ignora el plan anterior."
)


def mensajes(pregunta: str, especializado: bool = False, anterior: dict | None = None) -> list[dict]:
    """El modelo especializado aprendió el modelo semántico al entrenarse: no necesita que se lo expliquen."""
    contenido = f"Pregunta: {pregunta.strip()}"
    if anterior:
        contenido = f"Anterior: {compactar(anterior)}\n{contenido}"
        if not especializado:
            contenido = f"{CONTINUAR}\n{contenido}"
    usuario = {"role": "user", "content": contenido}
    return [usuario] if especializado else [{"role": "system", "content": sistema()}, usuario]


def compactar(plan: dict) -> str:
    return json.dumps(plan, ensure_ascii=False, separators=(",", ":"))


def _objeto(propiedades: dict, requeridas: list[str]) -> dict:
    return {
        "type": "object",
        "properties": propiedades,
        "required": requeridas,
        "additionalProperties": False,
    }


def _lista(elemento: dict, maximo: int) -> dict:
    return {"type": "array", "items": elemento, "minItems": 1, "maxItems": maximo}


def _filtro(dimension) -> dict:
    valor = {"enum": list(dimension.valores)} if dimension.valores else {"type": "string", "maxLength": 80}
    return _objeto(
        {"campo": {"const": dimension.nombre}, "valores": _lista(valor, 6), "excluir": {"type": "boolean"}},
        ["campo", "valores"],
    )


@lru_cache(maxsize=2)
def esquema(puede_rechazar: bool = True) -> dict:
    """Esquema JSON que el servidor convierte en gramática: el modelo no puede salirse de él."""
    metrica = {"enum": list(METRICAS)}
    consulta = _objeto(
        {
            "alcance": {"const": "consulta"},
            "metricas": _lista(metrica, 4),
            "agrupar_por": _lista({"enum": list(DIMENSIONES)}, 2),
            "filtros": _lista({"anyOf": [_filtro(d) for d in DIMENSIONES.values() if d.nombre != "anio"]}, 4),
            "anios": _lista({"enum": list(range(ANIO_MIN, ANIO_MAX + 1))}, 5),
            "umbrales": _lista(
                _objeto(
                    {
                        "metrica": metrica,
                        "operador": {"enum": [">", ">=", "<", "<="]},
                        "valor": {"type": "number"},
                        "unidad": {"enum": [*UNIDADES, "porcentaje", "veces", "conteo"]},
                    },
                    ["metrica", "operador", "valor", "unidad"],
                ),
                2,
            ),
            "variacion": {"type": "boolean"},
            "orden": _objeto({"metrica": metrica, "direccion": {"enum": ["desc", "asc"]}}, ["metrica", "direccion"]),
            "limite": {"type": "integer", "minimum": 1, "maximum": 100},
        },
        ["alcance", "metricas"],
    )
    if not puede_rechazar:
        return consulta
    return {"anyOf": [consulta, _objeto({"alcance": {"const": "fuera_de_alcance"}}, ["alcance"])]}
