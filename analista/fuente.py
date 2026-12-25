"""Descarga de los estados financieros que publica Supersociedades en datos.gov.co.

Las tablas vienen en formato largo (una fila por empresa, concepto y periodo) y suman
37 millones de filas. Se pide solo lo necesario: un archivo por concepto y año.
"""

from __future__ import annotations

import csv
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

import httpx

URL = "https://www.datos.gov.co/resource/{tabla}.csv"
ANIOS = (2021, 2022, 2023, 2024, 2025)
TOPE = 200_000
INTENTOS = 5

BALANCE = "pfdp-zks5"
RESULTADO = "prwj-nzxa"
CARATULA = "6hqw-m3dm"


@dataclass(frozen=True)
class Concepto:
    """Un concepto de la fuente y la columna que alimenta.

    La fuente publica las tildes y las eñes reemplazadas por U+FFFD. `patron` usa `_`,
    el comodín de un carácter de LIKE, en el lugar de cada letra dañada.
    """

    tabla: str
    columna: str
    patron: str
    periodo: str = "Periodo Actual"


CONCEPTOS = (
    Concepto(RESULTADO, "ingresos", "Ingresos de actividades ordinarias"),
    Concepto(RESULTADO, "costo_ventas", "Costo de ventas"),
    Concepto(RESULTADO, "utilidad_bruta", "Ganancia bruta"),
    Concepto(RESULTADO, "gastos_administracion", "Gastos de administraci_n"),
    Concepto(RESULTADO, "gastos_ventas", "Gastos de ventas"),
    Concepto(RESULTADO, "utilidad_operacional", "Ganancia (p_rdida) por actividades de operaci_n"),
    Concepto(RESULTADO, "costos_financieros", "Costos financieros"),
    Concepto(RESULTADO, "utilidad_neta", "Ganancia (p_rdida)"),
    Concepto(BALANCE, "activos", "Total de activos"),
    Concepto(BALANCE, "activos_corrientes", "Activos corrientes totales"),
    Concepto(BALANCE, "pasivos", "Total pasivos"),
    Concepto(BALANCE, "pasivos_corrientes", "Pasivos corrientes totales"),
    Concepto(BALANCE, "patrimonio", "Patrimonio total"),
    Concepto(BALANCE, "inventarios", "Inventarios corrientes"),
    Concepto(BALANCE, "cartera", "Cuentas comerciales por cobrar y otras cuentas por cobrar corrientes"),
    Concepto(BALANCE, "efectivo", "Efectivo y equivalentes al efectivo"),
    # Lo que cada empresa declaró del año anterior: sirve para detectar reportes en otra unidad.
    Concepto(RESULTADO, "ingresos_previo", "Ingresos de actividades ordinarias", "Periodo Anterior"),
    Concepto(BALANCE, "activos_previo", "Total de activos", "Periodo Anterior"),
    Concepto(CARATULA, "razon_social", "Raz_n social de la sociedad"),
    Concepto(CARATULA, "departamento", "Departamento de la direcci_n del domicilio"),
    Concepto(CARATULA, "ciudad", "Ciudad de la direcci_n del domicilio"),
    Concepto(CARATULA, "actividad", "Clasificaci_n Industrial Internacional Uniforme%"),
    Concepto(CARATULA, "tipo_societario", "Tipo societario"),
    Concepto(CARATULA, "estado", "Estado actual"),
)

CAMPOS = "nit,numero_radicado,punto_entrada,valor"


def consulta(concepto: Concepto, anio: int) -> dict[str, str]:
    """Parámetros SoQL de un concepto en un año."""
    condiciones = [
        f"fecha_corte='{anio}-12-31T00:00:00.000'",
        f"concepto like '{concepto.patron}'",
    ]
    if concepto.tabla != CARATULA:
        condiciones.append(f"periodo='{concepto.periodo}'")
    return {
        "$select": CAMPOS,
        "$where": " and ".join(condiciones),
        "$limit": str(TOPE),
    }


def archivo(carpeta: Path, concepto: Concepto, anio: int) -> Path:
    return carpeta / f"{concepto.columna}_{anio}.csv"


def _contar(ruta: Path) -> int:
    with ruta.open(encoding="utf-8", newline="") as f:
        return sum(1 for _ in csv.reader(f)) - 1


def _descargar(cliente: httpx.Client, concepto: Concepto, anio: int, carpeta: Path) -> tuple[str, int]:
    destino = archivo(carpeta, concepto, anio)
    if destino.exists():
        return destino.name, _contar(destino)

    parcial = destino.with_suffix(".parcial")
    for intento in range(1, INTENTOS + 1):
        try:
            with cliente.stream("GET", URL.format(tabla=concepto.tabla), params=consulta(concepto, anio)) as r:
                r.raise_for_status()
                with parcial.open("wb") as f:
                    for bloque in r.iter_bytes():
                        f.write(bloque)
            break
        except (httpx.TransportError, httpx.HTTPStatusError):
            if intento == INTENTOS:
                raise
            time.sleep(2**intento)

    filas = _contar(parcial)
    if filas == 0:
        raise RuntimeError(f"{destino.name}: la fuente no devolvió filas")
    if filas >= TOPE:
        raise RuntimeError(f"{destino.name}: llegó al tope de {TOPE} filas, la descarga está incompleta")
    parcial.replace(destino)
    return destino.name, filas


def descargar(carpeta: Path, anios: tuple[int, ...] = ANIOS, hilos: int = 6, avisar=print) -> int:
    """Descarga lo que falte y devuelve el total de filas. Se puede interrumpir y repetir."""
    carpeta.mkdir(parents=True, exist_ok=True)
    tareas = [(c, a) for a in sorted(anios, reverse=True) for c in CONCEPTOS]
    total = 0
    with (
        httpx.Client(timeout=httpx.Timeout(300, connect=30), follow_redirects=True) as cliente,
        ThreadPoolExecutor(hilos) as grupo,
    ):
        futuros = [grupo.submit(_descargar, cliente, c, a, carpeta) for c, a in tareas]
        for n, futuro in enumerate(as_completed(futuros), 1):
            nombre, filas = futuro.result()
            total += filas
            avisar(f"  {n}/{len(tareas)} {nombre}: {filas:,} filas".replace(",", "."))
    return total
