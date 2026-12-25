"""Preguntas sencillas con empresas y municipios que el generador de entrenamiento no usa.

El banco mide preguntas variadas. Este conjunto mide otra cosa: que un nombre desconocido no se
confunda con algo fuera de alcance ni cambie el plan.
"""

from __future__ import annotations

import random

from analista.almacen import Almacen
from analista.semantica import ANIO_MAX, ANIO_MIN

VISTAS = 1500  # el generador de entrenamiento usa las empresas con más ingresos
MUNICIPIO_VISTO = 8  # y los municipios con al menos estas empresas

EMPRESA = (
    ("¿Cuánto vendió {n} en {a}?", "ingresos"),
    ("Ingresos de {n} en {a}", "ingresos"),
    ("¿Cuánto ganó {n} en {a}?", "utilidad_neta"),
    ("¿Cuáles eran los activos de {n} en {a}?", "activos"),
    ("Patrimonio de {n} al cierre de {a}", "patrimonio"),
)
MUNICIPIO = (
    ("¿Cuántas empresas hay en {n}?", {"metricas": ["numero_empresas"]}),
    ("¿Cuánto vendieron las empresas de {n}?", {"metricas": ["ingresos"]}),
    (
        "Top 5 de empresas de {n} por ingresos",
        {
            "metricas": ["ingresos"],
            "agrupar_por": ["empresa"],
            "orden": {"metrica": "ingresos", "direccion": "desc"},
            "limite": 5,
        },
    ),
)


def _empresas(almacen: Almacen, azar: random.Random, cantidad: int) -> list[tuple[str, int]]:
    """Nombre corto de empresas poco conocidas y un año en que reportaron."""
    filas = almacen.consultar(
        f"""SELECT e.nit, e.nombre_busqueda, LIST(s.anio ORDER BY s.anio)
            FROM empresas e JOIN estados s USING (nit)
            GROUP BY ALL
            HAVING MAX(s.ingresos) FILTER (WHERE s.anio = {ANIO_MAX}) > 0
            ORDER BY MAX(s.ingresos) FILTER (WHERE s.anio = {ANIO_MAX}) DESC, e.nit
            OFFSET {VISTAS * 2}"""
    )
    azar.shuffle(filas)
    elegidas = []
    for nit, nombre, anios in filas:
        corto = " ".join(nombre.split()[:3])
        if len(nombre.split()) >= 4 and [c[0] for c in almacen.buscar_empresa(corto)] == [nit]:
            elegidas.append((corto.title(), azar.choice([a for a in anios if a >= ANIO_MIN])))
        if len(elegidas) == cantidad:
            break
    return elegidas


def casos(almacen: Almacen, cantidad: int = 120, semilla: int = 2025) -> list[dict]:
    azar = random.Random(semilla)
    preguntas = []
    for nombre, anio in _empresas(almacen, azar, cantidad // 2):
        texto, metrica = azar.choice(EMPRESA)
        plan = {"metricas": [metrica], "filtros": [{"campo": "empresa", "valores": [nombre]}], "anios": [anio]}
        preguntas.append(("empresa nueva", texto.format(n=nombre, a=anio), plan))
    municipios = almacen.consultar(
        f"""SELECT ciudad FROM reportes WHERE anio = {ANIO_MAX} AND NOT contains(ciudad, '·')
              AND ciudad IN (SELECT ciudad FROM empresas GROUP BY 1 HAVING COUNT(*) < {MUNICIPIO_VISTO})
              AND strip_accents(upper(ciudad)) NOT IN (SELECT strip_accents(upper(departamento)) FROM empresas)
            GROUP BY ciudad ORDER BY ciudad"""
    )
    for (municipio,) in azar.sample(municipios, min(cantidad - len(preguntas), len(municipios))):
        texto, plan = azar.choice(MUNICIPIO)
        filtro = {"filtros": [{"campo": "ciudad", "valores": [municipio]}]}
        preguntas.append(("municipio nuevo", texto.format(n=municipio), plan | filtro))
    return [
        {"id": f"nombres-{i:03}", "categoria": c, "pregunta": p, "plan": {"alcance": "consulta", **plan}}
        for i, (c, p, plan) in enumerate(preguntas, 1)
    ]
