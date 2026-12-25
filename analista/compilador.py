"""Traduce un plan validado a SQL de DuckDB. Es determinista: el mismo plan da el mismo SQL."""

from __future__ import annotations

from dataclasses import dataclass, field

from .plan import Filtro, Plan
from .semantica import ANIO_MAX, ANIO_MIN, COLUMNA, DIMENSIONES, METRICAS, UNIDADES
from .texto import normalizar

LIMITE_POR_DEFECTO = 200
LIMITE_RANKING = 10


@dataclass(frozen=True)
class Consulta:
    sql: str
    parametros: list
    columnas: list[Columna]
    supuestos: list[str] = field(default_factory=list)
    tope: int | None = None  # límite que puso el compilador, no la pregunta: si se alcanza, hay que avisar


@dataclass(frozen=True)
class Columna:
    nombre: str
    etiqueta: str
    formato: str  # texto, anio, pesos, porcentaje, veces, conteo, variacion o puntos


class PlanFueraDeAlcance(ValueError):
    """La pregunta no se puede responder con estos datos."""


def compilar(plan: Plan) -> Consulta:
    if plan.alcance != "consulta":
        raise PlanFueraDeAlcance("La pregunta no se puede responder con los estados financieros.")

    supuestos: list[str] = []
    anios = _anios(plan, supuestos)
    metricas = _metricas(plan)
    condiciones, parametros = _condiciones(plan.filtros)
    if _por_empresa(plan):
        condiciones.append(_umbral_por_empresa(plan))
    if plan.variacion:
        return _variacion(plan, metricas, anios, condiciones, parametros, supuestos)

    grupos = list(dict.fromkeys(plan.agrupar_por))
    if len(anios) > 1 and "anio" not in grupos:
        # Sumar saldos de balance de varios años no significa nada: se abre por año.
        grupos.append("anio")
        supuestos.append("El resultado se muestra por año.")

    de_empresas = "empresa" in grupos or any(f.campo == "empresa" for f in plan.filtros)
    if "anio" in grupos and not de_empresas and any(METRICAS[m].formato == "pesos" for m in metricas):
        supuestos.append("El número de empresas que reportan cambia cada año, y eso mueve los totales.")

    columnas = [_columna_dimension(d) for d in grupos] + [_columna_metrica(m) for m in metricas]
    select = [f"{_expresion(d)} AS {d}" for d in grupos]
    select += [f"{METRICAS[m].sql} AS {m}" for m in metricas]
    donde = [f"anio IN ({', '.join(map(str, anios))})", *condiciones]

    lineas = [f"SELECT {', '.join(select)}", "FROM reportes", f"WHERE {' AND '.join(donde)}"]
    if grupos:
        lineas.append(f"GROUP BY {', '.join(_llaves(grupos))}")
    lineas += _having(plan)
    if grupos:
        lineas += [_orden(plan, grupos, metricas), f"LIMIT {plan.limite or _tope(plan, grupos)}"]
    return Consulta("\n".join(lineas), parametros, columnas, supuestos, _tope(plan, grupos))


def _variacion(plan, metricas, anios, condiciones, parametros, supuestos) -> Consulta:
    """Compara contra el año anterior. Pesos y conteos en %, razones en puntos."""
    actual = max(anios)
    if actual == ANIO_MIN:
        raise PlanFueraDeAlcance(f"No hay datos anteriores a {ANIO_MIN} para calcular la variación.")
    anterior = min(anios) if len(anios) > 1 else actual - 1
    supuestos.append(f"La variación compara {actual} contra {anterior}.")

    if "numero_empresas" not in metricas:
        # Sin esto, una empresa que empieza o deja de reportar se vería como crecimiento o caída.
        condiciones = [
            *condiciones,
            f"nit IN (SELECT nit FROM estados WHERE anio IN ({anterior}, {actual}) GROUP BY nit HAVING COUNT(*) = 2)",
        ]
        supuestos.append("Solo cuenta las empresas que reportaron en los dos años.")

    grupos = [d for d in dict.fromkeys(plan.agrupar_por) if d != "anio"]
    columnas = [_columna_dimension(d) for d in grupos]
    internas = [f"{_expresion(d)} AS {d}" for d in grupos]
    externas = list(grupos)
    for m in metricas:
        for anio in (anterior, actual):
            internas.append(f"{_en_anio(METRICAS[m].sql, anio)} AS {m}_{anio}")
            externas.append(f"{m}_{anio}")
            columnas.append(Columna(f"{m}_{anio}", f"{METRICAS[m].etiqueta} {anio}", METRICAS[m].formato))
        if METRICAS[m].formato == "porcentaje":
            externas.append(f"{m}_{actual} - {m}_{anterior} AS {m}_variacion")
            columnas.append(Columna(f"{m}_variacion", "Variación", "puntos"))
        else:
            externas.append(f"({m}_{actual} - {m}_{anterior}) * 1.0 / NULLIF(ABS({m}_{anterior}), 0) AS {m}_variacion")
            columnas.append(Columna(f"{m}_variacion", "Variación", "variacion"))

    donde = [f"anio IN ({anterior}, {actual})", *condiciones]
    lineas = [
        "WITH comparado AS (",
        f"  SELECT {', '.join(internas)}",
        "  FROM reportes",
        f"  WHERE {' AND '.join(donde)}",
    ]
    if grupos:
        lineas.append(f"  GROUP BY {', '.join(_llaves(grupos))}")
    lineas += [")", f"SELECT {', '.join(externas)}", "FROM comparado"]

    principal = plan.orden.metrica if plan.orden and plan.orden.metrica in metricas else metricas[0]
    filtros = []
    if not _por_empresa(plan):
        filtros = [f"{u.metrica}_{actual} {u.operador} {_valor_umbral(u)}" for u in plan.umbrales]
    if grupos:
        # Un crecimiento solo existe si el grupo tuvo dato en los dos años.
        filtros.append(f"{principal}_variacion IS NOT NULL")
    if filtros:
        lineas.append(f"WHERE {' AND '.join(filtros)}")
    if grupos:
        direccion = plan.orden.direccion.upper() if plan.orden else "DESC"
        lineas.append(f"ORDER BY {principal}_variacion {direccion} NULLS LAST, {grupos[0]}")
        lineas.append(f"LIMIT {plan.limite or _tope(plan, grupos)}")
    return Consulta("\n".join(lineas), parametros, columnas, supuestos, _tope(plan, grupos))


def _en_anio(sql: str, anio: int) -> str:
    """Restringe cada agregación a un año: SUM(x) pasa a SUM(x) FILTER (WHERE anio = N)."""
    if "FILTER (WHERE " in sql:
        return sql.replace("FILTER (WHERE ", f"FILTER (WHERE anio = {anio} AND ")
    return f"{sql} FILTER (WHERE anio = {anio})"


def _anios(plan: Plan, supuestos: list[str]) -> list[int]:
    if plan.anios:
        return sorted(set(plan.anios))
    if "anio" in plan.agrupar_por:
        return list(range(ANIO_MIN, ANIO_MAX + 1))
    supuestos.append(f"No se indicó el año: se usó {ANIO_MAX}, el más reciente.")
    return [ANIO_MAX]


def _metricas(plan: Plan) -> list[str]:
    """Las pedidas más las que hacen falta para ordenar o filtrar, sin repetir."""
    extra = [plan.orden.metrica] if plan.orden else []
    if not _por_empresa(plan):
        extra += [u.metrica for u in plan.umbrales]
    return list(dict.fromkeys([*plan.metricas, *extra]))


def _expresion(dimension: str) -> str:
    # Dos empresas pueden llamarse igual: se agrupa por NIT y se muestra el nombre.
    return "ANY_VALUE(razon_social)" if dimension == "empresa" else COLUMNA.get(dimension, dimension)


def _llaves(grupos: list[str]) -> list[str]:
    return ["nit" if d == "empresa" else COLUMNA.get(d, d) for d in grupos]


def _condiciones(filtros: list[Filtro]) -> tuple[list[str], list]:
    condiciones, parametros = [], []
    for f in filtros:
        if DIMENSIONES[f.campo].valores:
            expresion = f"{f.campo} IN ({', '.join('?' * len(f.valores))})"
            parametros += f.valores
        elif f.campo in ("empresa", "ciudad"):
            # `resolver` ya cambió las empresas por su NIT y las ciudades por el nombre de la base.
            columna = "nit" if f.campo == "empresa" else "ciudad"
            expresion = f"{columna} IN ({', '.join('?' * len(f.valores))})"
            parametros += f.valores
        else:
            partes = [f"strip_accents(upper({f.campo})) LIKE ?" for _ in f.valores]
            expresion = f"({' OR '.join(partes)})"
            parametros += [f"%{normalizar(v)}%" for v in f.valores]
        condiciones.append(f"NOT {expresion}" if f.excluir else expresion)
    return condiciones, parametros


def _valor_umbral(u) -> str:
    if u.unidad == "porcentaje":
        return repr(u.valor / 100)
    return repr(u.valor * UNIDADES.get(u.unidad, 1))


def _por_empresa(plan: Plan) -> bool:
    """«Cuántas empresas venden más de X» evalúa el monto empresa por empresa, no sobre el total."""
    return "numero_empresas" in plan.metricas and any(u.metrica != "numero_empresas" for u in plan.umbrales)


def _umbral_por_empresa(plan: Plan) -> str:
    return f"(nit, anio) IN (SELECT (nit, anio) FROM reportes GROUP BY nit, anio HAVING {_comparaciones(plan)})"


def _comparaciones(plan: Plan) -> str:
    return " AND ".join(f"{METRICAS[u.metrica].sql} {u.operador} {_valor_umbral(u)}" for u in plan.umbrales)


def _having(plan: Plan) -> list[str]:
    return [f"HAVING {_comparaciones(plan)}"] if plan.umbrales and not _por_empresa(plan) else []


def _tope(plan: Plan, grupos: list[str]) -> int | None:
    """Cuántas filas mostrar cuando la pregunta no lo dice."""
    if plan.limite or not grupos:
        return None
    return LIMITE_RANKING if plan.orden and "empresa" in grupos else LIMITE_POR_DEFECTO


def _orden(plan: Plan, grupos: list[str], metricas: list[str]) -> str:
    if plan.orden is None and "anio" in grupos:
        return f"ORDER BY {', '.join(['anio', *(d for d in grupos if d != 'anio')])}"
    clave = plan.orden.metrica if plan.orden else metricas[0]
    direccion = plan.orden.direccion.upper() if plan.orden else "DESC"
    return f"ORDER BY {clave} {direccion} NULLS LAST, {grupos[0]}"


def _columna_dimension(d: str) -> Columna:
    return Columna(d, DIMENSIONES[d].etiqueta, "anio" if d == "anio" else "texto")


def _columna_metrica(m: str) -> Columna:
    return Columna(m, METRICAS[m].etiqueta, METRICAS[m].formato)
