"""El plan de consulta: lo único que el modelo de lenguaje puede producir.

El modelo no escribe SQL. Llena este formulario, y el servidor de inferencia le impide
salirse del esquema. Un plan inválido no llega a la base de datos.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .semantica import ANIO_MAX, ANIO_MIN, DIMENSIONES, METRICAS, UNIDADES

NombreMetrica = Literal[tuple(METRICAS)]
NombreDimension = Literal[tuple(DIMENSIONES)]
CampoFiltro = Literal[tuple(d for d in DIMENSIONES if d != "anio")]
Anio = Annotated[int, Field(ge=ANIO_MIN, le=ANIO_MAX)]


class _Estricto(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Filtro(_Estricto):
    campo: CampoFiltro
    valores: Annotated[list[str], Field(min_length=1, max_length=6)]
    excluir: bool = False

    @model_validator(mode="after")
    def _valores_del_catalogo(self) -> Filtro:
        permitidos = DIMENSIONES[self.campo].valores
        ajenos = [v for v in self.valores if permitidos and v not in permitidos]
        if ajenos:
            raise ValueError(f"{self.campo}: {', '.join(ajenos)} no está en el catálogo")
        return self


class Umbral(_Estricto):
    """Condición sobre el resultado de una métrica: ingresos mayores a 500 mil millones."""

    metrica: NombreMetrica
    operador: Literal[">", ">=", "<", "<="]
    valor: Annotated[float, Field(allow_inf_nan=False)]
    unidad: Literal[(*UNIDADES, "porcentaje", "veces", "conteo")]


class Orden(_Estricto):
    metrica: NombreMetrica
    direccion: Literal["desc", "asc"] = "desc"


class Plan(_Estricto):
    alcance: Literal["consulta", "fuera_de_alcance"]
    metricas: Annotated[list[NombreMetrica], Field(max_length=4)] = []
    agrupar_por: Annotated[list[NombreDimension], Field(max_length=2)] = []
    filtros: Annotated[list[Filtro], Field(max_length=4)] = []
    anios: Annotated[list[Anio], Field(max_length=5)] = []
    umbrales: Annotated[list[Umbral], Field(max_length=2)] = []
    variacion: bool = False
    orden: Orden | None = None
    limite: Annotated[int, Field(ge=1, le=100)] | None = None

    @model_validator(mode="after")
    def _coherente(self) -> Plan:
        if self.alcance == "consulta" and not self.metricas:
            raise ValueError("una consulta necesita al menos una métrica")
        if self.variacion and "anio" in self.agrupar_por:
            raise ValueError("la variación ya compara contra el año anterior; no se agrupa por año")
        return self

    def compacto(self) -> dict:
        """Solo los campos que dicen algo, siempre en el mismo orden."""
        limpio = self.model_dump(exclude_defaults=True, mode="json")
        if self.orden:
            limpio["orden"] = {"metrica": self.orden.metrica, "direccion": self.orden.direccion}
        for u in limpio.get("umbrales", []):
            u["valor"] = int(u["valor"]) if float(u["valor"]).is_integer() else u["valor"]
        return {k: limpio[k] for k in type(self).model_fields if k in limpio}
