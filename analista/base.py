"""Construye la base DuckDB a partir de los archivos descargados y verifica su calidad."""

from __future__ import annotations

import csv
import re
import tempfile
from collections.abc import Iterator
from pathlib import Path

import duckdb

from . import fuente
from .catalogos import CIUDADES, DEPARTAMENTOS, GRUPOS_NIIF, SECTORES
from .texto import normalizar, reparar

RESULTADO = tuple(c.columna for c in fuente.CONCEPTOS if c.tabla == fuente.RESULTADO and c.columna != "ingresos_previo")
BALANCE = tuple(c.columna for c in fuente.CONCEPTOS if c.tabla == fuente.BALANCE and c.columna != "activos_previo")
MEDIDAS = RESULTADO + BALANCE
PESOS_POR_UNIDAD = 1000  # la fuente reporta en miles de pesos
SIN_DATO = "Sin dato"
ERROR_DE_UNIDAD = (500, 2000)  # veces: un reporte en pesos queda 1.000 veces por encima
SALTO_IMPOSIBLE = (300, 5000)  # veces, contra otro año de la misma empresa
MONTO_SOSPECHOSO = 10**12  # pesos: el salto solo se revisa por encima de un billón


def _filas(ruta: Path) -> Iterator[dict[str, str]]:
    with ruta.open(encoding="utf-8", newline="") as f:
        yield from csv.DictReader(f)


def ultimo_reporte(filas: Iterator[dict[str, str]]) -> dict[str, dict[str, str]]:
    """Una fila por NIT: la del último radicado, sin contar los estados consolidados.

    Resuelve tres casos de la fuente: matrices que además radican el consolidado (sumarlo
    contaría dos veces a sus filiales), empresas que corrigieron y volvieron a radicar, y el
    corte 2022, que está publicado con todas las filas duplicadas.
    """
    elegidas: dict[str, dict[str, str]] = {}
    for fila in filas:
        if "Consolidado" in fila["punto_entrada"]:
            continue
        actual = elegidas.get(fila["nit"])
        if actual is None or fila["numero_radicado"] > actual["numero_radicado"]:
            elegidas[fila["nit"]] = fila
    return elegidas


def _atributo(columna: str, valor: str) -> str:
    if columna == "departamento":
        return DEPARTAMENTOS.get(normalizar(valor), SIN_DATO)
    if columna == "ciudad":
        return _ciudad(valor)
    if columna == "tipo_societario":
        valor = valor.split(". ", 1)[-1]  # «01. SOCIEDAD ANÓNIMA»
    return reparar(valor) or SIN_DATO


def _ciudad(valor: str) -> str:
    """«SANTA-MARTA-MAGDALENA» pasa a «Santa Marta»: la fuente pega el departamento al final."""
    nombre = " ".join(valor.rsplit("-", 1)[0].replace("-", " ").split())
    if conocida := CIUDADES.get(normalizar(nombre)):
        return conocida
    enlace = re.compile(r"(?<= )(De|Del|La|Las|Los|El|Y)(?= )")  # «Santa Rosa de Cabal»
    return enlace.sub(lambda m: m.group().lower(), reparar(nombre).title()) or SIN_DATO


def _grupo_niif(punto_entrada: str) -> str:
    return next((v for k, v in GRUPOS_NIIF.items() if k in punto_entrada), SIN_DATO)


def _leer_anio(carpeta: Path, anio: int) -> dict[str, dict]:
    empresas: dict[str, dict] = {}
    for concepto in fuente.CONCEPTOS:
        for nit, fila in ultimo_reporte(_filas(fuente.archivo(carpeta, concepto, anio))).items():
            registro = empresas.setdefault(nit, {"nit": nit, "anio": anio})
            if concepto.tabla != fuente.CARATULA:
                registro[concepto.columna] = int(float(fila["valor"] or 0)) * PESOS_POR_UNIDAD
            else:
                registro[concepto.columna] = _atributo(concepto.columna, fila["valor"])
                registro["grupo_niif"] = _grupo_niif(fila["punto_entrada"])
    # Sin carátula no hay cómo ubicar a la empresa; sin activos no hay balance que analizar.
    return {n: r for n, r in empresas.items() if r.get("razon_social") and r.get("activos")}


def _veces(mayor: int | None, menor: int | None, rango: tuple[int, int]) -> bool:
    return bool(mayor and menor) and rango[0] <= mayor / menor <= rango[1]


def corregir_unidades(por_anio: dict[int, dict[str, dict]]) -> list[tuple[str, int, str]]:
    """Pasa a miles los estados que la empresa radicó en pesos y devuelve cuáles fueron.

    La evidencia es de la propia empresa: su reporte del año siguiente repite la cifra de este
    año, y el de este año repite la del anterior. Si una de las dos difiere unas mil veces, la
    unidad de este reporte estaba mal. Si no hay reportes seguidos, un monto de más de un
    billón se compara con el año más cercano. El balance y el resultado se revisan por separado.
    """
    originales = {a: {n: (r.get("activos"), r.get("ingresos")) for n, r in f.items()} for a, f in por_anio.items()}
    corregidos = []
    for anio, filas in por_anio.items():
        for nit, r in filas.items():
            siguiente = por_anio.get(anio + 1, {}).get(nit, {})
            previo = originales.get(anio - 1, {}).get(nit, (None, None))
            for i, (nombre, medidas) in enumerate((("activos", BALANCE), ("ingresos", RESULTADO))):
                valor = r.get(nombre)
                en_pesos = (
                    _veces(valor, siguiente.get(f"{nombre}_previo"), ERROR_DE_UNIDAD)
                    or _veces(r.get(f"{nombre}_previo"), previo[i], ERROR_DE_UNIDAD)
                    or (
                        (valor or 0) > MONTO_SOSPECHOSO
                        and _veces(valor, _mas_cercano(originales, nit, anio, i), SALTO_IMPOSIBLE)
                    )
                )
                if en_pesos:
                    for m in medidas:
                        if r.get(m) is not None:
                            r[m] = round(r[m] / 1000)
                    corregidos.append((nit, anio, "balance" if nombre == "activos" else "resultado"))
    return corregidos


def _mas_cercano(originales: dict, nit: str, anio: int, i: int) -> int | None:
    otros = [(abs(a - anio), f[nit][i]) for a, f in originales.items() if a != anio and nit in f and f[nit][i]]
    return min(otros)[1] if otros else None


def construir(carpeta: Path, destino: Path, anios: tuple[int, ...] = fuente.ANIOS) -> dict[str, int]:
    """Reconstruye la base completa y devuelve las filas por año."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    nueva = destino.with_suffix(".nueva")
    nueva.unlink(missing_ok=True)

    por_anio = {anio: _leer_anio(carpeta, anio) for anio in anios}
    corregidos = corregir_unidades(por_anio)
    ficha: dict[str, dict] = {}
    for anio in sorted(anios):  # queda la carátula del año más reciente de cada empresa
        ficha.update(por_anio[anio])

    with duckdb.connect(str(nueva)) as con:
        medidas = ",\n  ".join(f"{m} BIGINT" for m in MEDIDAS)
        con.execute(f"""
            CREATE TABLE empresas (
              nit VARCHAR PRIMARY KEY, razon_social VARCHAR NOT NULL, nombre_busqueda VARCHAR NOT NULL,
              departamento VARCHAR NOT NULL, ciudad VARCHAR NOT NULL, sector VARCHAR NOT NULL,
              actividad VARCHAR NOT NULL, tipo_societario VARCHAR NOT NULL, estado VARCHAR NOT NULL,
              grupo_niif VARCHAR NOT NULL
            );
            CREATE TABLE estados (
              nit VARCHAR NOT NULL, anio INTEGER NOT NULL,
              {medidas},
              PRIMARY KEY (nit, anio)
            );
            -- Estados radicados en pesos que se pasaron a miles
            CREATE TABLE correcciones (nit VARCHAR NOT NULL, anio INTEGER NOT NULL, estado VARCHAR NOT NULL);
        """)
        _insertar(con, "correcciones", iter(corregidos))
        _insertar(con, "empresas", (_ficha(r) for r in ficha.values()))
        _insertar(
            con,
            "estados",
            ([r["nit"], r["anio"], *(r.get(m) for m in MEDIDAS)] for a in por_anio.values() for r in a.values()),
        )
        con.execute("CREATE VIEW reportes AS SELECT * FROM estados JOIN empresas USING (nit)")

    nueva.replace(destino)
    return {str(anio): len(filas) for anio, filas in por_anio.items()}


def _ficha(r: dict) -> list[str]:
    actividad = r.get("actividad", SIN_DATO)
    return [
        r["nit"],
        r["razon_social"],
        normalizar(r["razon_social"].replace("·", "")),
        r.get("departamento", SIN_DATO),
        r.get("ciudad", SIN_DATO),
        SECTORES.get(actividad[:1], SIN_DATO),
        actividad,
        r.get("tipo_societario", SIN_DATO),
        r.get("estado", SIN_DATO),
        r.get("grupo_niif", SIN_DATO),
    ]


def _insertar(con: duckdb.DuckDBPyConnection, tabla: str, filas: Iterator[list]) -> None:
    """Carga por CSV temporal: executemany es lento y no se quiere depender de pandas."""
    with tempfile.TemporaryDirectory() as carpeta:
        ruta = Path(carpeta) / f"{tabla}.csv"
        with ruta.open("w", encoding="utf-8", newline="") as f:
            csv.writer(f, quoting=csv.QUOTE_MINIMAL).writerows(filas)
        con.execute(
            f"INSERT INTO {tabla} SELECT * FROM read_csv(?, header=false, all_varchar=true, quote='\"', escape='\"')",
            [str(ruta)],
        )


CONTROLES = {
    "Estados en pesos que se pasaron a miles": "SELECT COUNT(*) FROM correcciones",
    "Empresa y año repetidos": "SELECT COUNT(*) FROM (SELECT 1 FROM estados GROUP BY nit, anio HAVING COUNT(*) > 1)",
    "Reportes sin ficha de empresa": "SELECT COUNT(*) FROM estados ANTI JOIN empresas USING (nit)",
    "Activo distinto de pasivo más patrimonio (más de 0,1 %)": """
        SELECT COUNT(*) FROM estados
        WHERE pasivos IS NOT NULL AND patrimonio IS NOT NULL
          AND ABS(activos - pasivos - patrimonio) > GREATEST(ABS(activos) * 0.001, 5000)""",
    "Utilidad bruta distinta de ingresos menos costo (más de 0,1 %)": """
        SELECT COUNT(*) FROM estados
        WHERE ingresos IS NOT NULL AND costo_ventas IS NOT NULL AND utilidad_bruta IS NOT NULL
          AND ABS(ingresos - costo_ventas - utilidad_bruta) > GREATEST(ABS(ingresos) * 0.001, 5000)""",
    "Empresas sin departamento": f"SELECT COUNT(*) FROM empresas WHERE departamento = '{SIN_DATO}'",
    "Empresas sin sector": f"SELECT COUNT(*) FROM empresas WHERE sector = '{SIN_DATO}'",
}


def verificar(ruta: Path) -> dict[str, int]:
    """Corre los controles de calidad sobre la base construida."""
    with duckdb.connect(str(ruta), read_only=True) as con:
        return {nombre: con.execute(sql).fetchone()[0] for nombre, sql in CONTROLES.items()}
