"""Arma la respuesta en español a partir del resultado. El modelo de lenguaje nunca escribe una cifra."""

from __future__ import annotations

import re

from .compilador import LIMITE_POR_DEFECTO, Columna
from .plan import Plan
from .semantica import ANIO_MAX, METRICAS, UNIDADES
from .texto import sin_tildes

ESCALAS = ((10**12, "billones"), (10**9, "mil millones"), (10**6, "millones"))
MENOS = "\u2212"
ENLACES = {"empresa": "de", "sector": "en el sector", "actividad": "en la actividad", "grupo_niif": "en el grupo NIIF"}
ARTICULOS = {
    "empresa": "La empresa",
    "sector": "El sector",
    "departamento": "El departamento",
    "ciudad": "La ciudad",
    "actividad": "La actividad",
    "grupo_niif": "El grupo NIIF",
}
OPERADORES = {">": "por encima de", ">=": "desde", "<": "por debajo de", "<=": "hasta"}


def numero(valor: float, decimales: int = 0) -> str:
    """Formato colombiano: punto para miles y coma para decimales."""
    texto = f"{abs(valor):,.{decimales}f}".replace(",", " ").replace(".", ",").replace(" ", ".")
    es_cero = not texto.strip("0,.")
    return texto if valor >= 0 or es_cero else MENOS + texto


def formatear(valor, formato: str) -> str:
    if valor is None:
        return "sin dato"
    if formato in ("texto", "anio"):
        return str(valor)
    if formato == "pesos":
        for tamano, nombre in ESCALAS:
            if abs(valor) >= tamano:
                return f"${numero(valor / tamano, 2)} {nombre}".replace("$" + MENOS, MENOS + "$")
        return f"${numero(valor)}".replace("$" + MENOS, MENOS + "$")
    if formato == "porcentaje":
        return f"{numero(valor * 100, 1)} %"
    if formato == "variacion":
        return ("+" if valor > 0 else "") + f"{numero(valor * 100, 1)} %"
    if formato == "puntos":
        return ("+" if valor > 0 else "") + f"{numero(valor * 100, 1)} puntos"
    if formato == "veces":
        return f"{numero(valor, 2)} veces"
    return numero(valor)


def _lista(elementos: list[str]) -> str:
    if len(elementos) == 1:
        return elementos[0]
    enlace = "e" if sin_tildes(elementos[-1]).lower().startswith(("i", "hi")) else "y"
    return f"{', '.join(elementos[:-1])} {enlace} {elementos[-1]}"


def _minuscula(etiqueta: str) -> str:
    return etiqueta if etiqueta.isupper() else etiqueta[0].lower() + etiqueta[1:]


def _alcance(plan: Plan, nombres: dict[str, str]) -> str:
    """Los filtros en palabras. Así se ve cómo se entendió la pregunta sin abrir el SQL."""
    partes = []
    for f in plan.filtros:
        valores = _lista([nombres.get(v, v) for v in f.valores])
        enlace = "sin contar" if f.excluir else ENLACES.get(f.campo, "en")
        if enlace == "de" and "empresa" in plan.agrupar_por and len(f.valores) > 1:
            enlace = "entre"
        elif f.campo == "sector" and len(f.valores) > 1 and not f.excluir:
            enlace = "en los sectores"
        partes.append(f"{enlace} {valores}")
    return "".join(f" {p}" for p in partes)


def _condicion(plan: Plan) -> str:
    """«con ingresos por encima de $300 mil millones»."""
    partes = []
    for u in plan.umbrales:
        formato = METRICAS[u.metrica].formato
        valor = u.valor / 100 if u.unidad == "porcentaje" else u.valor * UNIDADES.get(u.unidad, 1)
        cifra = re.sub(r",0+(?= |$)", "", formatear(valor, formato)).replace("$1 billones", "$1 billón")
        partes.append(f"{_minuscula(METRICAS[u.metrica].etiqueta)} {OPERADORES[u.operador]} {cifra}")
    return f"con {_lista(partes)}" if partes else ""


def redactar(plan: Plan, columnas: list[Columna], filas: list[tuple], nombres: dict[str, str] | None = None) -> str:
    """Una frase con el dato principal, el periodo y los filtros. El detalle va en la tabla."""
    if not filas or all(v is None for v in filas[0]):
        return "No hay datos que cumplan esas condiciones."
    alcance = _alcance(plan, nombres or {})
    dimensiones = [i for i, c in enumerate(columnas) if c.formato in ("texto", "anio")]
    medidas = [i for i in range(len(columnas)) if i not in dimensiones]
    principal = plan.orden.metrica if plan.orden else plan.metricas[0]
    if condicion := _condicion(plan):
        if dimensiones and len(filas) > 1:
            cuantos = (
                f"Hay {len(filas)} {condicion}. "
                if len(filas) not in (plan.limite, LIMITE_POR_DEFECTO)
                else f"Solo {condicion}. "
            )
            return cuantos + redactar(plan.model_copy(update={"umbrales": []}), columnas, filas, nombres)
        alcance += f" {condicion}"
    if plan.variacion:
        return _variacion(plan, columnas, filas, alcance, dimensiones, principal)

    clave = next(i for i in medidas if columnas[i].nombre == principal)
    metrica = METRICAS[principal].etiqueta
    if any(columnas[i].formato == "anio" for i in dimensiones):
        propios = [f for f in plan.filtros if f.campo not in plan.agrupar_por or f.excluir]
        resto = _alcance(plan.model_copy(update={"filtros": propios}), nombres or {})
        return _serie(columnas, filas, metrica, alcance, resto, dimensiones, clave)

    periodo = f" en {max(plan.anios, default=ANIO_MAX)}"
    if dimensiones and (len(filas) > 1 or plan.orden):
        quien = _primero(plan, "con menos" if _ascendente(plan) else "con más", metrica)
        return f"{quien}{alcance}{periodo} es {_nombre(filas[0], dimensiones)}: {_dato(filas[0], columnas, clave)}."

    if dimensiones:
        nombre = _nombre(filas[0], dimensiones)
        alcance = f" de {nombre}" if nombre in alcance else f"{alcance}, {nombre}"
    if len(medidas) == 1:
        return f"{metrica}{alcance}{periodo}: {_dato(filas[0], columnas, clave)}."
    datos = _lista([f"{_minuscula(columnas[i].etiqueta)} {_dato(filas[0], columnas, i)}" for i in medidas])
    return f"Resultados{alcance}{periodo}: {datos}."


def _variacion(plan, columnas, filas, alcance, dimensiones, principal) -> str:
    clave = next(i for i, c in enumerate(columnas) if c.nombre == f"{principal}_variacion")
    antes, ahora = clave - 2, clave - 1
    fila, metrica = filas[0], METRICAS[principal].etiqueta
    periodo = f"en {columnas[ahora].nombre[-4:]} frente a {columnas[antes].nombre[-4:]}"
    paso = f"de {_dato(fila, columnas, antes)} a {_dato(fila, columnas, ahora)}"
    if fila[clave] is None:
        return f"{metrica}{alcance}: no hay datos de los dos años para comparar {periodo}."
    if not dimensiones or (len(filas) == 1 and not plan.orden):
        return f"{metrica}{alcance}: {_dato(fila, columnas, clave)} {periodo}, {paso}."
    if _ascendente(plan):
        verbo = "que más cayó en" if fila[clave] < 0 else "que menos creció en"
    else:
        verbo = "que más creció en" if fila[clave] > 0 else "que menos cayó en"
    quien = _primero(plan, verbo, metrica)
    return f"{quien}{alcance} {periodo} es {_nombre(fila, dimensiones)}: {_dato(fila, columnas, clave)}, {paso}."


def _serie(columnas, filas, metrica: str, alcance: str, resto: str, dimensiones: list[int], clave: int) -> str:
    """`resto` son los filtros que la frase no repite al nombrar cada grupo."""
    sujeto = f"{metrica}{alcance}"
    anio = next(i for i in dimensiones if columnas[i].formato == "anio")
    primera, ultima = filas[0], filas[-1]
    if len(dimensiones) > 1:
        otra = next(i for i in dimensiones if i != anio)
        desde, hasta = primera[anio], ultima[anio]
        finales = [f for f in filas if f[anio] == hasta]
        if desde == hasta or len(finales) > 3:
            return f"{sujeto} por {_minuscula(columnas[otra].etiqueta)} y año, de {desde} a {hasta}."
        antes = {f[otra]: _dato(f, columnas, clave) for f in filas if f[anio] == desde}
        datos = [
            f"{f[otra]} {_dato(f, columnas, clave)} (en {desde}, {antes.get(f[otra], 'sin dato')})" for f in finales
        ]
        return f"{metrica}{resto} en {hasta}: {_lista(datos)}."
    if len(filas) == 1:
        return f"{sujeto} en {primera[anio]}: {_dato(primera, columnas, clave)}."
    return (
        f"{sujeto}: de {_dato(primera, columnas, clave)} en {primera[anio]} "
        f"a {_dato(ultima, columnas, clave)} en {ultima[anio]}."
    )


def _primero(plan: Plan, verbo: str, metrica: str) -> str:
    grupos = [d for d in plan.agrupar_por if d != "anio"]
    que = "empresas" if metrica == METRICAS["numero_empresas"].etiqueta else _minuscula(metrica)
    return f"{ARTICULOS[grupos[0]] if len(grupos) == 1 else 'La combinación'} {verbo} {que}"


def _ascendente(plan: Plan) -> bool:
    return plan.orden is not None and plan.orden.direccion == "asc"


def _nombre(fila: tuple, dimensiones: list[int]) -> str:
    return ", ".join(str(fila[i]) for i in dimensiones)


def _dato(fila: tuple, columnas: list[Columna], i: int) -> str:
    return formatear(fila[i], columnas[i].formato)
