"""Línea base: el mismo modelo escribe el SQL sin capa semántica ni esquema."""

from __future__ import annotations

import re
from functools import lru_cache

from analista.almacen import Almacen
from analista.catalogos import DEPARTAMENTOS, SECTORES
from analista.motor import Medicion, Motor

SIN_RESPUESTA = "SIN_RESPUESTA"


@lru_cache(maxsize=1)
def sistema() -> str:
    return f"""Escribes una consulta SQL de DuckDB que responde la pregunta. Devuelve solo el SQL.

Vista reportes: una fila por empresa y año, estados financieros anuales de 2021 a 2025, valores en pesos.
- nit VARCHAR, anio INTEGER, razon_social VARCHAR (mayúsculas), nombre_busqueda VARCHAR (mayúsculas, sin tildes)
- departamento VARCHAR: {", ".join(DEPARTAMENTOS.values())}
- ciudad VARCHAR: por ejemplo Medellín
- sector VARCHAR: {", ".join(SECTORES.values())}
- actividad VARCHAR: texto CIIU, por ejemplo «A0145 - Cría de aves de corral»
- grupo_niif VARCHAR: Plenas, Pymes
- BIGINT: ingresos, costo_ventas, utilidad_bruta, gastos_administracion, gastos_ventas, utilidad_operacional,
  costos_financieros, utilidad_neta, activos, activos_corrientes, pasivos, pasivos_corrientes, patrimonio,
  inventarios, cartera, efectivo

Reglas:
- Si no se indica el año, usa 2025.
- Las razones se calculan sobre sumas: margen_neto = SUM(utilidad_neta) / SUM(ingresos); endeudamiento = pasivos / \
activos; razon_corriente = activos_corrientes / pasivos_corrientes; roe = utilidad_neta / patrimonio; roa = \
utilidad_neta / activos.
- El crecimiento compara contra el año anterior y solo cuenta las empresas que reportaron en los dos años.
- Si la pregunta no se puede responder con esta vista, devuelve {SIN_RESPUESTA}.

Pregunta: ¿Cuánto vendieron las empresas de Caldas en 2023?
SELECT SUM(ingresos) FROM reportes WHERE departamento = 'Caldas' AND anio = 2023

Pregunta: Top 5 de empresas de transporte con mayor utilidad neta
SELECT razon_social, SUM(utilidad_neta) AS utilidad_neta FROM reportes WHERE sector = 'Transporte y almacenamiento' \
AND anio = 2025 GROUP BY nit, razon_social ORDER BY utilidad_neta DESC LIMIT 5

Pregunta: ¿Cuántos empleados tiene Alpina?
{SIN_RESPUESTA}"""


def responder(motor: Motor, almacen: Almacen, caso: dict) -> tuple[list[tuple] | None, str, Medicion]:
    """Devuelve las filas, o None si el modelo dijo que no se puede responder."""
    texto, medicion = motor.completar(
        [{"role": "system", "content": sistema()}, {"role": "user", "content": f"Pregunta: {caso['pregunta']}"}]
    )
    sql = re.sub(r"^```(?:sql)?|```$", "", texto.strip(), flags=re.MULTILINE).strip().rstrip(";")
    if SIN_RESPUESTA in sql:
        return None, sql, medicion
    return almacen.consultar(sql), sql, medicion
