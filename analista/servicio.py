"""Une las piezas: pregunta, plan, SQL, resultado y respuesta."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass

from .almacen import Almacen, ConsultaLenta, NombreNoEncontrado
from .compilador import Columna, PlanFueraDeAlcance, compilar
from .motor import Motor
from .plan import Plan
from .respuesta import formatear, redactar

NO_SE = (
    "No puedo responder eso con estos datos. Tengo los estados financieros de 2021 a 2025 de las empresas "
    "vigiladas por Supersociedades: ingresos, utilidades, activos, deudas, márgenes y otros indicadores."
)


@dataclass
class Resultado:
    pregunta: str
    estado: str  # ok, sin_respuesta o error
    respuesta: str
    columnas: list[dict]
    filas: list[list]
    texto: list[list[str]]
    sql: str = ""
    parametros: list | None = None
    plan: dict | None = None
    supuestos: list[str] | None = None
    tiempos: dict | None = None


def ejecutar(almacen: Almacen, plan: Plan) -> tuple[list[Columna], list[tuple], dict]:
    """Resuelve nombres, compila y consulta. Es la ruta que comparten la aplicación y la evaluación."""
    resuelto, avisos = almacen.resolver(plan)
    consulta = compilar(resuelto)
    filas = almacen.consultar(consulta.sql, consulta.parametros)
    corte = [f"Hay más resultados: se muestran los primeros {len(filas)}."] if len(filas) == consulta.tope else []
    nombres = {}
    for antes, despues in zip(plan.filtros, resuelto.filtros, strict=True):
        if antes.campo == "empresa":
            for escrito, nit in zip(antes.valores, despues.valores, strict=True):
                nombres[escrito] = almacen.consultar("SELECT razon_social FROM empresas WHERE nit = ?", [nit])[0][0]
    return (
        consulta.columnas,
        filas,
        {
            "sql": consulta.sql,
            "parametros": consulta.parametros,
            "supuestos": [*avisos, *consulta.supuestos, *corte],
            "nombres": nombres,
        },
    )


class Analista:
    def __init__(self, motor: Motor, almacen: Almacen):
        self.motor = motor
        self.almacen = almacen

    def responder(self, pregunta: str, anterior: Plan | None = None) -> Resultado:
        plan, medicion = self.motor.planear(pregunta, anterior)
        tiempos = {"modelo_ms": round(medicion.milisegundos)}
        detalle = plan.compacto()
        inicio = time.perf_counter()
        try:
            columnas, filas, extra = ejecutar(self.almacen, plan)
        except PlanFueraDeAlcance as e:
            texto = NO_SE if plan.alcance == "fuera_de_alcance" else str(e)
            return Resultado(pregunta, "sin_respuesta", texto, [], [], [], plan=detalle, tiempos=tiempos)
        except (NombreNoEncontrado, ConsultaLenta) as e:
            return Resultado(pregunta, "sin_respuesta", str(e), [], [], [], plan=detalle, tiempos=tiempos)
        tiempos["consulta_ms"] = round((time.perf_counter() - inicio) * 1000)
        return Resultado(
            pregunta=pregunta,
            estado="ok",
            respuesta=redactar(plan, columnas, filas, extra["nombres"]),
            columnas=[asdict(c) for c in columnas],
            filas=[list(f) for f in filas],
            texto=[[formatear(v, c.formato) for v, c in zip(f, columnas, strict=True)] for f in filas],
            sql=extra["sql"],
            parametros=extra["parametros"],
            plan=detalle,
            supuestos=extra["supuestos"],
            tiempos=tiempos,
        )
