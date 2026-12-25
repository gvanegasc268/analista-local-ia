"""Acceso a la base: solo lectura, sin red ni archivos, con tope de tiempo."""

from __future__ import annotations

import threading
from pathlib import Path

import duckdb

from .plan import Plan
from .texto import normalizar

SEGUNDOS_MAXIMOS = 15
CANDIDATAS = 5
PALABRAS_VACIAS = {"SA", "S", "A", "SAS", "LTDA", "Y", "DE", "LA", "EL", "LOS", "DEL", "CIA", "EN", "LIQUIDACION"}


class NombreNoEncontrado(ValueError):
    """Ninguna empresa o ciudad coincide con el nombre de la pregunta."""


class ConsultaLenta(RuntimeError):
    """La consulta superó el tiempo permitido."""


class Almacen:
    def __init__(self, ruta: Path):
        if not ruta.exists():
            raise FileNotFoundError(f"No existe {ruta}. Ejecuta primero: python -m analista preparar")
        self._con = duckdb.connect(str(ruta), read_only=True)
        # La base no puede leer archivos del equipo ni salir a la red, y eso no se puede revertir.
        self._con.execute("SET enable_external_access = false")
        self._con.execute("SET lock_configuration = true")

    def consultar(self, sql: str, parametros: list | None = None) -> list[tuple]:
        cursor = self._con.cursor()
        reloj = threading.Timer(SEGUNDOS_MAXIMOS, cursor.interrupt)
        reloj.start()
        try:
            return cursor.execute(sql, parametros or []).fetchall()
        except duckdb.InterruptException as e:
            raise ConsultaLenta(f"La consulta superó {SEGUNDOS_MAXIMOS} segundos.") from e
        finally:
            reloj.cancel()
            cursor.close()

    def buscar_empresa(self, nombre: str) -> list[tuple[str, str]]:
        """Empresas que contienen todas las palabras del nombre, de mayor a menor en ingresos."""
        palabras = [p for p in normalizar(nombre).split() if p not in PALABRAS_VACIAS] or normalizar(nombre).split()
        if not palabras:
            return []
        if len(palabras) == 1 and palabras[0].isdigit():
            return self.consultar("SELECT nit, razon_social FROM empresas WHERE nit = ?", palabras)
        condicion = " AND ".join(["(' ' || nombre_busqueda || ' ') LIKE ?"] * len(palabras))
        return self.consultar(
            f"""SELECT e.nit, e.razon_social
                FROM empresas e LEFT JOIN estados s USING (nit)
                WHERE {condicion}
                GROUP BY ALL
                ORDER BY MAX(s.ingresos) DESC NULLS LAST, e.nit
                LIMIT {CANDIDATAS}""",
            [f"% {p}%" for p in palabras],
        )

    def buscar_ciudad(self, nombre: str) -> list[str]:
        """La ciudad con ese nombre exacto o, si no hay, las que lo contienen como palabra completa.

        Buscar por fragmento sumaría California y Calima a «Cali».
        """
        buscada = normalizar(nombre)
        ciudades = {c: normalizar(c) for (c,) in self.consultar("SELECT DISTINCT ciudad FROM empresas ORDER BY 1")}
        exactas = [c for c, forma in ciudades.items() if forma == buscada]
        return exactas or [c for c, forma in ciudades.items() if buscada and f" {buscada} " in f" {forma} "]

    def resolver(self, plan: Plan) -> tuple[Plan, list[str]]:
        """Cambia los nombres de empresa por su NIT y los de ciudad por el de la base, y dice qué se eligió."""
        avisos, filtros = [], []
        for f in plan.filtros:
            if f.campo == "ciudad":
                ciudades = []
                for nombre in f.valores:
                    halladas = self.buscar_ciudad(nombre)
                    if not halladas:
                        raise NombreNoEncontrado(f"No encontré empresas en una ciudad llamada «{nombre}».")
                    if len(halladas) > 1:
                        avisos.append(f"«{nombre}» incluye " + ", ".join(halladas) + ".")
                    ciudades += halladas
                filtros.append(f.model_copy(update={"valores": list(dict.fromkeys(ciudades))}))
                continue
            if f.campo != "empresa":
                filtros.append(f)
                continue
            nits = []
            for nombre in f.valores:
                candidatas = self.buscar_empresa(nombre)
                if not candidatas:
                    raise NombreNoEncontrado(f"No encontré ninguna empresa llamada «{nombre}».")
                nit, razon = candidatas[0]
                nits.append(nit)
                aviso = f"«{nombre}» se tomó como {razon} (NIT {nit})."
                if len(candidatas) > 1:
                    aviso += " También coinciden: " + "; ".join(r for _, r in candidatas[1:4]) + "."
                avisos.append(aviso)
            filtros.append(f.model_copy(update={"valores": nits}))
        return plan.model_copy(update={"filtros": filtros}), avisos
