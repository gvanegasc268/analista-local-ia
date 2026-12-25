"""Decide si dos resultados responden lo mismo, sin importar cómo se escribió el SQL."""

from __future__ import annotations

import math

from analista.compilador import Columna
from analista.plan import Plan

MINIMO_RANKING = 3


def columnas_clave(plan: Plan, columnas: list[Columna]) -> list[int]:
    """Lo que la respuesta tiene que traer: las dimensiones y el dato pedido.

    Se ignoran las columnas de apoyo, como la métrica que solo sirve para ordenar.
    """
    claves = []
    for i, c in enumerate(columnas):
        es_dimension = c.formato in ("texto", "anio")
        pedida = f"{c.nombre.removesuffix('_variacion')}" in plan.metricas
        if es_dimension or (pedida and (not plan.variacion or c.nombre.endswith("_variacion"))):
            claves.append(i)
    return claves


def _igual(esperado, obtenido, porcentaje: bool) -> bool:
    if isinstance(esperado, str) or isinstance(obtenido, str):
        return esperado == obtenido
    if esperado is None or obtenido is None:
        return esperado is obtenido
    try:
        e, o = float(esperado), float(obtenido)
    except (TypeError, ValueError):
        return False
    # Un porcentaje vale como 0,042 o como 4,2.
    return math.isclose(e, o, rel_tol=1e-4, abs_tol=1e-9) or (
        porcentaje and math.isclose(e * 100, o, rel_tol=1e-2, abs_tol=0.01)
    )


def _contiene(esperada: list, obtenida: tuple, porcentajes: list[bool]) -> bool:
    libres = list(obtenida)
    for valor, es_porcentaje in zip(esperada, porcentajes, strict=True):
        i = next((i for i, o in enumerate(libres) if _igual(valor, o, es_porcentaje)), None)
        if i is None:
            return False
        libres.pop(i)
    return True


def equivalentes(plan: Plan, columnas: list[Columna], esperadas: list[tuple], obtenidas: list[tuple]) -> bool:
    """Compara contra la respuesta de referencia.

    - Si la pregunta pide un orden, las filas deben venir en ese orden.
    - Si pide un orden pero no cuántas filas («qué sectores crecieron más»), se aceptan las
      primeras, con un mínimo de tres.
    """
    claves = columnas_clave(plan, columnas)
    porcentajes = [columnas[i].formato in ("porcentaje", "variacion", "puntos") for i in claves]
    esperadas = [[f[i] for i in claves] for f in esperadas]

    if plan.orden and plan.limite is None:
        n = min(len(esperadas), len(obtenidas))
        if n < min(MINIMO_RANKING, len(esperadas)):
            return False
        esperadas, obtenidas = esperadas[:n], obtenidas[:n]
    if len(esperadas) != len(obtenidas):
        return False
    if plan.orden:
        return all(_contiene(e, o, porcentajes) for e, o in zip(esperadas, obtenidas, strict=True))

    libres = list(obtenidas)
    for e in esperadas:
        i = next((i for i, o in enumerate(libres) if _contiene(e, o, porcentajes)), None)
        if i is None:
            return False
        libres.pop(i)
    return True
