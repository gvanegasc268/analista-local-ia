"""API HTTP y pantalla web. Escucha solo en el equipo, salvo que se pida lo contrario."""

from __future__ import annotations

import csv
import io
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractContextManager, asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .almacen import ConsultaLenta
from .motor import MotorNoDisponible, PlanInvalido
from .plan import Plan
from .semantica import ANIO_MAX, ANIO_MIN, DIMENSIONES, METRICAS
from .servicio import Analista, ejecutar

WEB = Path(__file__).parent / "web"
CABECERAS = {
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'",  # nada externo, ni por error
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


class Pregunta(BaseModel):
    pregunta: Annotated[str, Field(min_length=3, max_length=400)]
    anterior: Plan | None = None  # el plan de la respuesta que está en pantalla


def crear_app(abrir: Callable[[], AbstractContextManager[Analista]]) -> FastAPI:
    @asynccontextmanager
    async def vida(app: FastAPI) -> AsyncIterator[None]:
        with abrir() as analista:
            app.state.analista = analista
            yield

    app = FastAPI(title="Analista local", docs_url=None, redoc_url=None, lifespan=vida)
    # Sin esto, una página abierta en el navegador podría leer la API haciendo que su dominio apunte a 127.0.0.1.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    turno = threading.Lock()  # el motor atiende una pregunta a la vez

    @app.middleware("http")
    async def proteger(peticion: Request, seguir) -> Response:
        respuesta = await seguir(peticion)
        respuesta.headers.update(CABECERAS)
        return respuesta

    @app.exception_handler(RequestValidationError)
    async def solicitud_invalida(*_) -> Response:
        # La respuesta por defecto repite lo recibido y falla con números que JSON no admite.
        return JSONResponse({"detail": "La solicitud no es válida."}, status_code=422)

    @app.get("/api/estado")
    def estado() -> dict:
        analista: Analista = app.state.analista
        empresas, reportes = analista.almacen.consultar(
            "SELECT (SELECT COUNT(*) FROM empresas), (SELECT COUNT(*) FROM estados)"
        )[0]
        return {
            "modelo": analista.motor.modelo.stem,
            "empresas": empresas,
            "reportes": reportes,
            "desde": ANIO_MIN,
            "hasta": ANIO_MAX,
        }

    @app.get("/api/catalogo")
    def catalogo() -> dict:
        return {
            "metricas": [
                {"nombre": m.nombre, "etiqueta": m.etiqueta, "definicion": m.definicion} for m in METRICAS.values()
            ],
            "dimensiones": [
                {"nombre": d.nombre, "etiqueta": d.etiqueta, "valores": d.valores} for d in DIMENSIONES.values()
            ],
        }

    @app.post("/api/preguntar")
    def preguntar(cuerpo: Pregunta) -> dict:
        with turno:
            try:
                return asdict(app.state.analista.responder(cuerpo.pregunta, cuerpo.anterior))
            except MotorNoDisponible as e:
                raise HTTPException(503, "El modelo local no está disponible.") from e
            except PlanInvalido as e:
                raise HTTPException(422, "No logré interpretar la pregunta. Intenta escribirla de otra forma.") from e

    @app.post("/api/exportar")
    def exportar(plan: Plan) -> Response:
        """Exporta el plan ya calculado, sin volver a pasar por el modelo."""
        try:
            columnas, filas, _ = ejecutar(app.state.analista.almacen, plan)
        except (ValueError, ConsultaLenta) as e:
            raise HTTPException(422, str(e)) from e
        salida = io.StringIO()
        hoja = csv.writer(salida, delimiter=";", lineterminator="\r\n")
        hoja.writerow([c.etiqueta for c in columnas])
        hoja.writerows([_celda(v) for v in fila] for fila in filas)
        return Response(
            "\ufeff" + salida.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="analisis.csv"'},
        )

    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
    return app


def _celda(valor) -> str:
    """Decimales con coma para Excel en español, y sin fórmulas que vengan de los datos."""
    if valor is None:
        return ""
    if isinstance(valor, float):
        return f"{valor:.6f}".rstrip("0").rstrip(".").replace(".", ",")
    texto = str(valor)
    return "'" + texto if isinstance(valor, str) and texto[:1] in "=+-@\t\r" else texto
