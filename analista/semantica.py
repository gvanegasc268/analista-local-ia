"""Modelo semántico: qué se puede preguntar y cómo se calcula cada cosa.

Es la única definición de las métricas. De aquí salen el prompt, el esquema que limita
la respuesta del modelo, el SQL y las descripciones de la pantalla.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .catalogos import DEPARTAMENTOS, GRUPOS_NIIF, SECTORES


@dataclass(frozen=True)
class Metrica:
    nombre: str
    etiqueta: str
    sql: str
    formato: str  # pesos, porcentaje, veces o conteo
    definicion: str
    sinonimos: tuple[str, ...] = ()


@dataclass(frozen=True)
class Dimension:
    nombre: str
    etiqueta: str
    definicion: str
    valores: tuple[str, ...] = field(default=())  # vacío: texto libre


def _suma(columna: str) -> str:
    return f"SUM({columna})"


def _razon(numerador: str, denominador: str) -> str:
    # Las dos sumas usan las mismas empresas: las que reportaron ambos conceptos.
    return (
        f"SUM({numerador}) FILTER (WHERE {denominador} IS NOT NULL) * 1.0"
        f" / NULLIF(SUM({denominador}) FILTER (WHERE {numerador} IS NOT NULL), 0)"
    )


METRICAS = {
    m.nombre: m
    for m in (
        Metrica(
            "ingresos",
            "Ingresos",
            _suma("ingresos"),
            "pesos",
            "Ingresos de actividades ordinarias del año.",
            ("ventas", "facturación"),
        ),
        Metrica(
            "costo_ventas",
            "Costo de ventas",
            _suma("costo_ventas"),
            "pesos",
            "Costo de los bienes y servicios vendidos.",
            ("costos",),
        ),
        Metrica(
            "utilidad_bruta",
            "Utilidad bruta",
            _suma("utilidad_bruta"),
            "pesos",
            "Ingresos menos costo de ventas.",
            ("ganancia bruta",),
        ),
        Metrica(
            "gastos_administracion",
            "Gastos de administración",
            _suma("gastos_administracion"),
            "pesos",
            "Gastos administrativos del año.",
        ),
        Metrica("gastos_ventas", "Gastos de ventas", _suma("gastos_ventas"), "pesos", "Gastos comerciales del año."),
        Metrica(
            "utilidad_operacional",
            "Utilidad operacional",
            _suma("utilidad_operacional"),
            "pesos",
            "Resultado de la operación, antes de intereses e impuestos.",
            ("ganancia operacional", "EBIT"),
        ),
        Metrica(
            "costos_financieros",
            "Costos financieros",
            _suma("costos_financieros"),
            "pesos",
            "Intereses y otros costos de la deuda.",
            ("intereses",),
        ),
        Metrica(
            "utilidad_neta",
            "Utilidad neta",
            _suma("utilidad_neta"),
            "pesos",
            "Ganancia o pérdida final del año.",
            ("ganancias", "utilidades", "pérdidas"),
        ),
        Metrica("activos", "Activos", _suma("activos"), "pesos", "Total de activos al cierre."),
        Metrica(
            "activos_corrientes",
            "Activos corrientes",
            _suma("activos_corrientes"),
            "pesos",
            "Activos que se convierten en efectivo en menos de un año.",
        ),
        Metrica("pasivos", "Pasivos", _suma("pasivos"), "pesos", "Total de obligaciones al cierre.", ("deudas",)),
        Metrica(
            "pasivos_corrientes",
            "Pasivos corrientes",
            _suma("pasivos_corrientes"),
            "pesos",
            "Obligaciones que vencen en menos de un año.",
            ("deuda de corto plazo",),
        ),
        Metrica("patrimonio", "Patrimonio", _suma("patrimonio"), "pesos", "Activos menos pasivos."),
        Metrica("inventarios", "Inventarios", _suma("inventarios"), "pesos", "Inventarios corrientes al cierre."),
        Metrica(
            "cartera",
            "Cartera",
            _suma("cartera"),
            "pesos",
            "Cuentas comerciales por cobrar de corto plazo.",
            ("cuentas por cobrar",),
        ),
        Metrica(
            "efectivo",
            "Efectivo",
            _suma("efectivo"),
            "pesos",
            "Caja, bancos y equivalentes al cierre.",
            ("caja", "liquidez disponible"),
        ),
        Metrica(
            "numero_empresas",
            "Número de empresas",
            "COUNT(DISTINCT nit)",
            "conteo",
            "Empresas que reportaron en el año.",
            ("cuántas empresas", "cantidad de empresas"),
        ),
        Metrica(
            "margen_bruto",
            "Margen bruto",
            _razon("utilidad_bruta", "ingresos"),
            "porcentaje",
            "Utilidad bruta sobre ingresos.",
        ),
        Metrica(
            "margen_operacional",
            "Margen operacional",
            _razon("utilidad_operacional", "ingresos"),
            "porcentaje",
            "Utilidad operacional sobre ingresos.",
        ),
        Metrica(
            "margen_neto",
            "Margen neto",
            _razon("utilidad_neta", "ingresos"),
            "porcentaje",
            "Utilidad neta sobre ingresos.",
            ("rentabilidad sobre ventas",),
        ),
        Metrica(
            "endeudamiento",
            "Endeudamiento",
            _razon("pasivos", "activos"),
            "porcentaje",
            "Pasivos sobre activos.",
            ("nivel de deuda",),
        ),
        Metrica(
            "razon_corriente",
            "Razón corriente",
            _razon("activos_corrientes", "pasivos_corrientes"),
            "veces",
            "Activos corrientes sobre pasivos corrientes.",
            ("liquidez",),
        ),
        Metrica(
            "roa",
            "ROA",
            _razon("utilidad_neta", "activos"),
            "porcentaje",
            "Utilidad neta sobre activos.",
            ("rentabilidad de los activos",),
        ),
        Metrica(
            "roe",
            "ROE",
            _razon("utilidad_neta", "patrimonio"),
            "porcentaje",
            "Utilidad neta sobre patrimonio.",
            ("rentabilidad del patrimonio",),
        ),
    )
}

DIMENSIONES = {
    d.nombre: d
    for d in (
        Dimension("anio", "Año", "Año del reporte."),
        Dimension("departamento", "Departamento", "Departamento del domicilio.", tuple(DEPARTAMENTOS.values())),
        Dimension("ciudad", "Ciudad", "Ciudad o municipio del domicilio."),
        Dimension("sector", "Sector", "Sector económico, sección CIIU.", tuple(SECTORES.values())),
        Dimension("actividad", "Actividad", "Actividad CIIU detallada; se busca por palabras, por ejemplo «avícola»."),
        Dimension("empresa", "Empresa", "Razón social de una empresa."),
        Dimension(
            "grupo_niif",
            "Grupo NIIF",
            "Norma contable que aplica: Plenas (grandes) o Pymes.",
            tuple(GRUPOS_NIIF.values()),
        ),
    )
}

COLUMNA = {"empresa": "razon_social"}
ANIO_MIN, ANIO_MAX = 2021, 2025

UNIDADES = {"pesos": 1, "millones": 10**6, "miles_de_millones": 10**9, "billones": 10**12}
