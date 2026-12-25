"""Genera pares pregunta-plan para especializar un modelo pequeño.

    python -m entrenamiento.generar --cantidad 9000

Cada plan se arma primero y la pregunta se redacta después, así que la etiqueta es correcta por
construcción. Empresas, ciudades, departamentos y sectores salen de la base real. Las preguntas
del banco de evaluación se excluyen.
"""

from __future__ import annotations

import argparse
import json
import random
import re
from pathlib import Path

from analista import rutas
from analista.almacen import Almacen
from analista.catalogos import DEPARTAMENTOS
from analista.plan import Plan
from analista.semantica import ANIO_MAX, ANIO_MIN
from analista.texto import normalizar, sin_tildes

from .frases import (
    ACTIVIDADES,
    APODOS,
    FRECUENTES,
    FUERA,
    MONTOS,
    NOMBRES,
    NUMEROS,
    PESO_DEPARTAMENTO,
    PLURAL,
    RAZONES,
    RELLENO,
    SECTORES,
    SINGULAR,
    SUPERLATIVOS,
    VERBOS,
)
from .seguimientos import continuar

AQUI = Path(__file__).parent
SALIDA = AQUI / "salida"

SOCIETARIO = (
    r"\b(S\.? ?A\.? ?S?\.?|S\.? ?EN ?C\.?( ?S)?|LTDA\.?|LIMITED|LTD|BIC|C\.? ?I\.?|& ?CIA|E\.?S\.?P\.?)"
    r"(?=[ .,]|$)"
)
# «Qué sectores con más de…» se dice «qué sectores tienen más de…»
PREGUNTA_CON = (
    r"^((?:qué|cuáles|cuántas) .*?) con (?=.*(?:más|menos|mayor|menor|superior|inferior|encima|debajo"
    r"|negativ|pérdid|mínimo|máximo|al menos|ganancias))"
)


def _comparar(texto: str, preposicion: str) -> str:
    """«más de 5» → «mayor al 5» o «mayor a 5»."""
    return texto.replace("más de", f"mayor {preposicion}").replace("menos de", f"menor {preposicion}")


class Generador:
    def __init__(self, almacen: Almacen, semilla: int):
        self.r = random.Random(semilla)
        filas = almacen.consultar(
            """SELECT razon_social FROM reportes WHERE anio = ? AND NOT contains(razon_social, '·')
               ORDER BY ingresos DESC NULLS LAST, nit LIMIT 1500""",
            [ANIO_MAX],
        )
        self.empresas = [n for n in (self._corto(f[0]) for f in filas) if n and almacen.buscar_empresa(n)]
        self.ciudades = [
            f[0]
            for f in almacen.consultar(
                "SELECT ciudad FROM empresas GROUP BY ciudad HAVING COUNT(*) >= 40 ORDER BY COUNT(*) DESC, ciudad"
            )
            if normalizar(f[0]) != "BOGOTA D C"
        ]
        self.municipios = [
            f[0]
            for f in almacen.consultar(
                "SELECT ciudad FROM empresas WHERE NOT contains(ciudad, '·') GROUP BY ciudad HAVING COUNT(*) >= 8"
                " ORDER BY ciudad"
            )
            if normalizar(f[0]) not in {normalizar(d) for d in DEPARTAMENTOS.values()}  # «Arauca» es ambiguo
        ]

    @staticmethod
    def _corto(razon: str) -> str | None:
        """El nombre como lo diría una persona: sin el tipo societario."""
        limpio = re.sub(SOCIETARIO, " ", razon.upper())
        limpio = " ".join(re.sub(r"[^\wÁÉÍÓÚÑ& ]", " ", limpio).split()[:4])
        limpio = re.sub(r"( (DE|DEL|LA|Y|EN|LOS|&))+$", "", limpio)
        return limpio.title() if len(limpio) >= 3 else None

    def uno(self, *opciones):
        return self.r.choice(opciones[0] if len(opciones) == 1 else opciones)

    def si(self, probabilidad: float) -> bool:
        return self.r.random() < probabilidad

    # --- piezas ---------------------------------------------------------------------------------

    def metrica(self, razones: float = 0.3) -> str:
        if self.si(razones):
            return self.uno(RAZONES)
        return self.uno(FRECUENTES) if self.si(0.55) else self.uno(MONTOS)

    def nombre(self, m: str, articulo: bool = True) -> str:
        texto = self.uno(NOMBRES[m])
        return texto if articulo else texto.split(" ", 1)[1]

    def _departamento(self) -> tuple[str, str]:
        nombres = list(DEPARTAMENTOS.values())
        d = self.r.choices(nombres, [PESO_DEPARTAMENTO.get(n, 1) for n in nombres])[0]
        return d, self.uno(APODOS.get(d, [d]))

    def lugar(self) -> tuple[dict, str]:
        """Un filtro de departamento o ciudad y su texto con preposición."""
        if self.si(0.3):
            c = self.uno(self.ciudades[:60])
            return {"campo": "ciudad", "valores": [c]}, f"{self.uno('de', 'en')} {c}"
        d, texto = self._departamento()
        valores = [d]
        if self.si(0.1):
            otro, texto2 = self._departamento()
            if otro != d:
                valores, texto = [d, otro], f"{texto} y {texto2}"
        return {"campo": "departamento", "valores": valores}, _contraer(f"{self.uno('de', 'de', 'en')} {texto}")

    def exclusion(self) -> tuple[dict, str]:
        if self.si(0.7):
            d, texto = self._departamento()
            campo, valores = "departamento", [d]
            if self.si(0.25):
                otro, texto2 = self._departamento()
                if otro != d:
                    valores, texto = [d, otro], f"{texto} y {texto2}"
        else:
            s = self.uno(list(SECTORES))
            campo, valores, texto = "sector", [s], self.uno(SECTORES[s][1])
        forma = self.uno(
            "sin contar {}", "fuera de {}", "excepto {}", "sin incluir {}", "excluyendo {}", "por fuera de {}", "sin {}"
        )
        return {"campo": campo, "valores": valores, "excluir": True}, _contraer(forma.format(texto))

    def grupo(self) -> tuple[list[dict], str]:
        """Quiénes: «las constructoras de Bolívar», «el comercio en Cali», «las empresas del Huila»."""
        filtros, azar = [], self.r.random()
        if azar < 0.42:
            s = self.uno(list(SECTORES))
            filtros.append({"campo": "sector", "valores": [s]})
            texto = f"las {self.uno(SECTORES[s][0])}" if self.si(0.55) else self.uno(SECTORES[s][1])
            texto = texto.replace("las hoteles", "los hoteles").replace("las comercios", "los comercios")
        elif azar < 0.52:
            a = self.uno(list(ACTIVIDADES))
            filtros.append({"campo": "actividad", "valores": [a]})
            texto = f"las {self.uno(ACTIVIDADES[a])}"
        elif azar < 0.58:
            g = self.uno("Plenas", "Pymes")
            filtros.append({"campo": "grupo_niif", "valores": [g]})
            texto = self.uno(
                {
                    "Plenas": [
                        "las empresas NIIF plenas",
                        "las empresas de NIIF plenas",
                        "las empresas grandes de NIIF plenas",
                    ],
                    "Pymes": ["las pymes", "las empresas pymes", "las empresas NIIF pymes"],
                }[g]
            )
        else:
            texto = self.uno("las empresas", "las compañías", "las sociedades", "las empresas")
        if not filtros or self.si(0.35):
            f, donde = self.lugar()
            filtros.append(f)
            texto += f" {donde}"
        if self.si(0.06):
            f, donde = self.exclusion()
            if f["campo"] not in {x["campo"] for x in filtros}:
                filtros.append(f)
                texto += f" {donde}"
        return filtros, texto

    def anio(self, probabilidad: float = 0.6, minimo: int = ANIO_MIN) -> tuple[list[int], str]:
        if not self.si(probabilidad):
            return [], self.uno("", "", "", "", "actualmente", "en el último año")
        a = self.r.randint(minimo, ANIO_MAX)
        return [a], self.uno(
            "en {}",
            "en {}",
            "en {}",
            "en el {}",
            "del {}",
            "durante {}",
            "para {}",
            "al cierre de {}",
            "en el año {}",
            "{}",
        ).format(a)

    # --- intenciones ----------------------------------------------------------------------------

    def total(self):
        filtros, quien = (
            self.grupo()
            if self.si(0.8)
            else ([], self.uno("todas las empresas", "las empresas", "el país", "las empresas del país"))
        )
        anios, cuando = self.anio()
        if self.si(0.18):
            m = "numero_empresas"
            que = quien.removeprefix("las ").removeprefix("los ").removeprefix("todas las ")
            if quien.startswith("el ") or quien.startswith("la "):
                que = f"empresas de {quien}"
            texto = self.uno(
                f"cuántas {que} hay {cuando}",
                f"cuántas {que} reportaron {cuando}",
                f"número de {que} {cuando}",
                f"cuántas {que} existen {cuando}",
                f"cantidad de {que} {cuando}",
                f"cuántas {que} presentaron estados financieros {cuando}",
            )
            return {"metricas": [m], "filtros": filtros, "anios": anios}, texto
        metricas = [self.metrica()]
        if self.si(0.15):
            metricas = list(dict.fromkeys([*metricas, self.metrica(), *([self.metrica()] if self.si(0.4) else [])]))
        m = metricas[0]
        if len(metricas) == 1 and m in VERBOS and self.si(0.45):
            texto = f"{self.uno(VERBOS[m])} {quien} {cuando}"
        else:
            nombres = [self.nombre(x) for x in metricas]
            lista = _enumerar(nombres)
            sin_articulo = _enumerar([nombres[0].split(" ", 1)[1], *nombres[1:]])
            texto = self.uno(
                f"cuál {'es' if self.si(0.6) else 'fue'} {lista} de {quien} {cuando}",
                f"{sin_articulo} de {quien} {cuando}",
                f"{sin_articulo} de {quien} {cuando}",
                f"dame {lista} de {quien} {cuando}",
                f"a cuánto {self.uno('ascienden', 'ascendieron', 'llegaron')} {lista} de {quien} {cuando}",
                f"cuánto suman {lista} de {quien} {cuando}",
                f"quiero saber {lista} de {quien} {cuando}",
                f"muéstrame {lista} {cuando} de {quien}",
                f"{sin_articulo} {cuando} {quien}" if self.si(0.2) else f"total de {sin_articulo} de {quien} {cuando}",
            )
        return {"metricas": metricas, "filtros": filtros, "anios": anios}, texto

    def ranking(self):
        dim = self.uno("empresa", "empresa", "empresa", "sector", "departamento", "departamento", "ciudad")
        filtros, quien = [], ""
        if self.si(0.65):
            filtros, quien = self._filtro_para(dim)
        anios, cuando = self.anio(0.5)
        m, direccion, formas = self.uno(SUPERLATIVOS)
        if self.si(0.35):
            m, direccion = self.metrica(0.35), self.uno("desc", "desc", "desc", "asc")
            formas = [f"con {self._extremo(m, direccion)}"]
        if dim != "empresa" and self.si(0.12):
            m, direccion, formas = "numero_empresas", "desc", ["con más empresas", "con mayor número de empresas"]
        como = _genero(self.uno(formas), dim)
        plan = {
            "agrupar_por": [dim],
            "metricas": [m],
            "filtros": filtros,
            "anios": anios,
            "orden": {"metrica": m, "direccion": direccion},
        }
        plural, singular = self.uno(PLURAL[dim]), self.uno(SINGULAR[dim])
        articulo = "las" if (dim in ("empresa", "ciudad") and plural != "municipios") or plural == "regiones" else "los"
        if self.si(0.28):
            plan["limite"] = 1
            verbo = _singular(como)
            texto = self.uno(
                f"cuál es {'la' if articulo == 'las' else 'el'} {singular} {verbo} {quien} {cuando}",
                f"qué {singular} {quien} {verbo.removeprefix('que ')} {cuando}"
                if verbo.startswith("que ")
                else f"qué {singular} {quien} tiene {self._extremo(m, direccion)} {cuando}",
                f"dime {'la' if articulo == 'las' else 'el'} {singular} {verbo} {quien} {cuando}",
            )
        elif self.si(0.8):
            n = self.uno(3, 4, 5, 5, 6, 7, 8, 10, 10, 10, 12, 15, 20, 25)
            plan["limite"] = n
            cifra = NUMEROS.get(n, str(n)) if self.si(0.3) else str(n)
            texto = self.uno(
                f"top {n} de {plural} {quien} {como} {cuando}",
                f"{articulo} {cifra} {plural} {quien} {como} {cuando}",
                f"cuáles son {articulo} {cifra} {plural} {quien} {como} {cuando}",
                f"top {n} {plural} {quien} por {self.nombre(m, False)} {cuando}"
                if direccion == "desc"
                else f"{articulo} {cifra} {plural} {quien} {como} {cuando}",
                f"dame {articulo} {cifra} {plural} {como} {quien} {cuando}",
                f"muéstrame {articulo} primer{articulo[1:]} {cifra} {plural} {quien} {como} {cuando}",
            )
        else:
            sentido = "de mayor a menor" if direccion == "desc" else "de menor a mayor"
            texto = self.uno(
                f"cuáles son {articulo} {plural} {como} {quien} {cuando}",
                f"qué {plural} {quien} son {articulo} {como} {cuando}"
                if not como.startswith(("que", "con", "a "))
                else f"{plural} {quien} {como} {cuando}",
                f"ranking de {plural} {quien} por {self.nombre(m, False)} {cuando}"
                if direccion == "desc"
                else f"{plural} {quien} por {self.nombre(m, False)} de menor a mayor {cuando}",
                f"ordena {articulo} {plural} {quien} por {self.nombre(m, False)} {sentido} {cuando}",
            )
        return plan, texto

    def _extremo(self, m: str, direccion: str) -> str:
        nombre = self.nombre(m)
        articulo, resto = nombre.split(" ", 1)
        plural = articulo in ("los", "las")
        palabra = {"desc": self.uno("mayor", "más"), "asc": self.uno("menor", "menos")}[direccion]
        if palabra in ("más", "menos"):
            return f"{palabra} {resto}"
        return f"{articulo} {palabra}{'es' if plural else ''} {resto}"

    def _filtro_para(self, dim: str) -> tuple[list[dict], str]:
        """Filtros compatibles con la dimensión: «empresas de construcción del Tolima»."""
        filtros, partes = [], []
        if dim != "sector" and self.si(0.6):
            s = self.uno(list(SECTORES))
            filtros.append({"campo": "sector", "valores": [s]})
            solo = self.uno(SECTORES[s][1])
            partes.append(
                _contraer(
                    self.uno(
                        f"de {solo}",
                        f"del sector {_sin_articulo(solo)}"
                        if not _sin_articulo(solo).startswith("sector")
                        else f"de {solo}",
                        f"en {solo}",
                    )
                )
            )
        if dim not in ("departamento", "ciudad") and (not filtros or self.si(0.4)):
            f, donde = self.lugar()
            filtros.append(f)
            partes.append(donde)
        if (self.si(0.12) and dim != "sector") or not filtros:
            f, donde = self.exclusion()
            if f["campo"] not in {x["campo"] for x in filtros}:
                filtros.append(f)
                partes.append(donde)
        return filtros, " ".join(partes)

    def por_dimension(self):
        dims = [self.uno("sector", "sector", "departamento", "departamento", "ciudad", "grupo_niif")]
        if self.si(0.12):
            dims = self.uno([["departamento", "sector"], ["sector", "grupo_niif"], ["sector", "departamento"]])
        filtros, quien = self._filtro_para(dims[0]) if self.si(0.5) and len(dims) == 1 else ([], "")
        anios, cuando = self.anio(0.5)
        metricas = ["numero_empresas"] if self.si(0.15) else [self.metrica()]
        if self.si(0.3):
            metricas = list(dict.fromkeys([*metricas, self.metrica(), *([self.metrica()] if self.si(0.3) else [])]))
        nombres = [self.nombre(m) for m in metricas]
        lista = _enumerar([nombres[0].split(" ", 1)[1], *[n.split(" ", 1)[1] for n in nombres[1:]]])
        por = _enumerar([self.uno(SINGULAR[d][:1]) for d in dims])
        texto = self.uno(
            f"{lista} por {por} {quien} {cuando}",
            f"{lista} por {por} {cuando} {quien}",
            f"dame {_enumerar(nombres)} por {por} {quien} {cuando}",
            f"cuál es {_enumerar(nombres)} de cada {por} {quien} {cuando}"
            if len(dims) == 1
            else f"{lista} por {por} {cuando}",
            f"muéstrame {_enumerar(nombres)} {quien} {cuando} por {por}",
            f"{lista} {quien} {cuando} abierto por {por}",
            f"compara {_enumerar(nombres)} entre {self.uno(PLURAL[dims[0]])} {quien} {cuando}"
            if len(dims) == 1
            else f"{lista} por {por}",
        )
        return {"metricas": metricas, "agrupar_por": dims, "filtros": filtros, "anios": anios}, texto

    def evolucion(self):
        metricas = ["numero_empresas"] if self.si(0.1) else [self.metrica()]
        if self.si(0.15):
            metricas = list(dict.fromkeys([*metricas, self.metrica(), *([self.metrica()] if self.si(0.4) else [])]))
        plan = {"metricas": metricas, "agrupar_por": ["anio"]}
        azar = self.r.random()
        if azar < 0.3:
            e = self.uno(self.empresas)
            plan["filtros"], quien = [{"campo": "empresa", "valores": [e]}], e
        elif azar < 0.5:
            campo = self.uno("sector", "sector", "departamento")
            if campo == "sector":
                valores = self.r.sample(list(SECTORES), self.uno(2, 2, 3))
                textos = [self.uno(SECTORES[v][1]) for v in valores]
            else:
                valores, textos = map(
                    list,
                    zip(
                        *{d: (d, t) for d, t in (self._departamento() for _ in range(self.uno(2, 3, 4)))}.values(),
                        strict=True,
                    ),
                )
            if len(valores) > 1:
                plan["agrupar_por"] = [campo, "anio"]
            plan["filtros"], quien = [{"campo": campo, "valores": valores}], _enumerar(textos)
        elif azar < 0.92:
            plan["filtros"], quien = self.grupo()
        else:
            quien = self.uno("todas las empresas", "las empresas del país")
        lista = _enumerar([self.nombre(m) for m in metricas])
        corta = _enumerar([_sin_articulo(self.nombre(m)) for m in metricas])
        rango = self.uno("", "", "", "", "tramo", "desde", "ultimos", "todos")
        if rango == "tramo":
            a, b = sorted(self.r.sample(range(ANIO_MIN, ANIO_MAX + 1), 2))
            plan["anios"] = list(range(a, b + 1))
            periodo = self.uno(f"entre {a} y {b}", f"de {a} a {b}", f"desde {a} hasta {b}")
            if b - a <= 2 and self.si(0.3):
                periodo = "en " + _enumerar([str(x) for x in plan["anios"]])
        elif rango == "desde":
            a = self.r.randint(ANIO_MIN, ANIO_MAX - 1)
            plan["anios"] = list(range(a, ANIO_MAX + 1)) if a > ANIO_MIN else []
            periodo = self.uno(f"desde {a}", f"a partir de {a}", f"de {a} en adelante")
        elif rango == "ultimos":
            n = self.uno(2, 3, 4)
            plan["anios"] = list(range(ANIO_MAX - n + 1, ANIO_MAX + 1))
            periodo = f"en los últimos {self.uno(NUMEROS[n], str(n))} años"
        elif rango == "todos":
            periodo = self.uno(
                "en los últimos cinco años", "en todos los años", "en los últimos 5 años", "en todo el periodo"
            )
        else:
            periodo = ""
        cada = self.uno("por año", "año a año", "cada año", "año por año", "anual", "por año")
        texto = self.uno(
            f"cómo {'han' if self.si(0.5) else 'ha'} evolucionado {lista} de {quien} {periodo}",
            f"evolución de {lista} de {quien} {periodo}",
            f"histórico de {corta} de {quien} {periodo}",
            f"{corta} de {quien} {cada} {periodo}",
            f"{corta} {cada} de {quien} {periodo}",
            f"muéstrame {lista} de {quien} {cada} {periodo}",
            f"tendencia de {lista} de {quien} {periodo}",
            f"serie de {corta} de {quien} {periodo or cada}",
            f"cómo se {'han' if self.si(0.5) else 'ha'} comportado {lista} de {quien} {periodo or cada}",
            f"cómo le ha ido a {quien} en {corta} {periodo or cada}",
            f"cómo ha cambiado {lista} de {quien} {periodo or 'con los años'}",
            f"compara {lista} de {quien} {periodo or cada}"
            if len(plan["agrupar_por"]) == 2
            else f"comportamiento de {lista} de {quien} {periodo}",
        )
        return plan, texto

    def variacion(self):
        m = "numero_empresas" if self.si(0.08) else self.metrica(0.2)
        plan = {"metricas": [m], "variacion": True}
        lista = self.nombre(m)
        contra = self.uno(
            "",
            "",
            "frente al año anterior",
            "respecto al año anterior",
            "contra el año pasado",
            "frente al año pasado",
            "comparado con el año previo",
        )
        if self.si(0.72):
            a = self.r.randint(ANIO_MIN + 1, ANIO_MAX)
            plan["anios"] = [a]
            cuando = f"{self.uno('en', 'en', 'en el', 'para', 'durante')} {a} {contra}"
            if self.si(0.25):
                cuando = self.uno(
                    f"en {a} frente a {a - 1}",
                    f"de {a - 1} a {a}",
                    f"en {a} vs {a - 1}",
                    f"entre {a - 1} y {a}",
                    f"en {a} comparado con {a - 1}",
                )
        else:
            cuando = contra or self.uno("en el último año", "frente al año anterior")
        if self.si(0.15):
            a, b = sorted(self.r.sample(range(ANIO_MIN, ANIO_MAX + 1), 2))
            plan["anios"] = [a, b] if b - a > 1 else [b]
            cuando = self.uno(f"entre {a} y {b}", f"de {a} a {b}", f"desde {a} hasta {b}")

        if self.si(0.5):  # un solo grupo
            if self.si(0.3):
                e = self.uno(self.empresas)
                plan["filtros"], quien = [{"campo": "empresa", "valores": [e]}], e
            elif self.si(0.85):
                plan["filtros"], quien = self.grupo()
            else:
                quien = self.uno("las empresas", "todas las empresas")
            texto = self.uno(
                f"cuánto crecieron {lista} de {quien} {cuando}",
                f"cuánto creció {lista} de {quien} {cuando}",
                f"cuánto cambió {lista} de {quien} {cuando}",
                f"cuánto cambiaron {lista} de {quien} {cuando}",
                f"variación de {lista} de {quien} {cuando}",
                f"crecimiento de {lista} de {quien} {cuando}",
                f"{self.uno('subieron', 'bajaron', 'aumentaron', 'cayeron')} {lista} de {quien} {cuando}",
                f"cuánto cayeron {lista} de {quien} {cuando}",
                f"cómo variaron {lista} de {quien} {cuando}",
                f"cuánto creció {quien} en {_sin_articulo(lista)} {cuando}",
                f"qué tanto aumentó {lista} de {quien} {cuando}",
                f"en qué porcentaje cambió {lista} de {quien} {cuando}",
            )
            return plan, texto

        dim = self.uno("sector", "sector", "departamento", "departamento", "empresa", "empresa", "ciudad")
        plan["agrupar_por"] = [dim]
        quien = ""
        if self.si(0.45) or dim == "empresa":
            plan["filtros"], quien = self._filtro_para(dim)
        plural = self.uno(PLURAL[dim])
        if dim != "empresa" and self.si(0.35):
            texto = self.uno(
                f"variación de {lista} por {SINGULAR[dim][0]} {quien} {cuando}",
                f"crecimiento de {lista} por {SINGULAR[dim][0]} {quien} {cuando}",
                f"cuánto cambió {lista} por {SINGULAR[dim][0]} {quien} {cuando}",
                f"cambio en {lista} de cada {SINGULAR[dim][0]} {quien} {cuando}",
            )
            return plan, texto
        sube = self.si(0.65)
        plan["orden"] = {"metrica": m, "direccion": "desc" if sube else "asc"}
        verbo = (
            self.uno("crecieron", "aumentaron", "subieron")
            if sube
            else self.uno("cayeron", "bajaron", "disminuyeron", "se redujeron")
        )
        corta = _sin_articulo(lista)
        limite = ""
        if self.si(0.45):
            n = self.uno(3, 5, 5, 8, 10, 10, 15)
            plan["limite"] = n
            limite = self.uno(NUMEROS.get(n, str(n)), str(n))
        articulo = "las" if (dim in ("empresa", "ciudad") and plural != "municipios") or plural == "regiones" else "los"
        if limite:
            texto = self.uno(
                f"{articulo} {limite} {plural} {quien} que más {verbo} en {corta} {cuando}",
                f"cuáles son {articulo} {limite} {plural} {quien} que más {verbo} en {corta} {cuando}",
                f"top {plan['limite']} de {plural} {quien} que más {verbo} en {corta} {cuando}",
                f"qué {plural} {quien} {verbo} más en {corta} {cuando}, solo {limite}",
            )
        else:
            texto = self.uno(
                f"qué {plural} {quien} {verbo} más en {corta} {cuando}",
                f"cuáles {plural} {quien} {verbo} más en {corta} {cuando}",
                f"{plural} {quien} que más {verbo} en {corta} {cuando}",
                f"en qué {plural} {quien} {verbo} más {lista} {cuando}",
                f"{plural} {quien} con mayor {'crecimiento' if sube else 'caída'} en {corta} {cuando}",
            )
        return plan, texto

    def umbral(self):
        anios, cuando = self.anio(0.5)
        caso = self.r.random()
        if caso < 0.45 or caso >= 0.72:  # sobre empresas: contarlas o listarlas
            filtros, quien = self.grupo() if self.si(0.75) else ([], "las empresas")
            quien = quien.removeprefix("las ").removeprefix("los ")
            if quien.startswith(("el ", "la ")):
                quien = _contraer(f"empresas de {quien}")
            u, condicion = self._condicion()
            plan = {"filtros": filtros, "anios": anios, "umbrales": [u]}
            if caso < 0.45:
                plan["metricas"] = ["numero_empresas"]
                libres = [d for d in ("sector", "departamento", "ciudad") if d not in {f["campo"] for f in filtros}]
                if libres and self.si(0.2):
                    dim = self.uno(libres)
                    plan["agrupar_por"] = [dim]
                    return plan, self.uno(
                        f"cuántas {quien} {condicion} por {dim} {cuando}",
                        f"número de {quien} {condicion} por {dim} {cuando}",
                        f"cantidad de {quien} por {dim} {condicion} {cuando}",
                    )
                return plan, self.uno(
                    f"cuántas {quien} {condicion} {cuando}",
                    f"cuántas {quien} {cuando} {condicion}",
                    f"número de {quien} {condicion} {cuando}",
                    f"cuántas {quien} hay {condicion} {cuando}",
                    f"cuántas {quien} {condicion.removeprefix('que ')} {cuando}",
                )
            plan |= {"metricas": [u["metrica"]], "agrupar_por": ["empresa"]}
            return plan, self.uno(
                f"{quien} {condicion} {cuando}",
                f"qué {quien} {condicion.removeprefix('que ')} {cuando}",
                f"lista de {quien} {condicion} {cuando}",
                f"cuáles {quien} {condicion.removeprefix('que ')} {cuando}",
                f"muéstrame {self.uno('las', 'las')} {quien} {condicion} {cuando}",
            )
        dim = self.uno("sector", "departamento", "departamento", "ciudad")
        filtros, quien = self._filtro_para(dim) if self.si(0.3) else ([], "")
        u, condicion = self._condicion(grupo=True)
        plural = self.uno(PLURAL[dim][:1])
        plan = {"metricas": [u["metrica"]], "agrupar_por": [dim], "filtros": filtros, "anios": anios, "umbrales": [u]}
        return plan, self.uno(
            f"{plural} {quien} {condicion} {cuando}",
            f"qué {plural} {quien} {condicion.removeprefix('que ')} {cuando}",
            f"cuáles {plural} {quien} {condicion.removeprefix('que ')} {cuando}",
        )

    def _condicion(self, grupo: bool = False) -> tuple[dict, str]:
        if not grupo and self.si(0.2):
            return (
                {"metrica": "utilidad_neta", "operador": "<", "valor": 0, "unidad": "pesos"},
                self.uno(
                    "con pérdidas",
                    "que dieron pérdidas",
                    "que perdieron plata",
                    "que tuvieron pérdidas",
                    "en rojo",
                    "que perdieron dinero",
                    "con utilidad neta negativa",
                    "que reportaron pérdidas",
                ),
            )
        if not grupo and self.si(0.08):
            return (
                {"metrica": "patrimonio", "operador": "<", "valor": 0, "unidad": "pesos"},
                self.uno("con patrimonio negativo", "que tienen patrimonio negativo", "con el patrimonio en negativo"),
            )
        if not grupo and self.si(0.08):
            return (
                {"metrica": "utilidad_neta", "operador": ">", "valor": 0, "unidad": "pesos"},
                self.uno("que dieron utilidades", "con ganancias", "que ganaron plata", "con utilidad positiva"),
            )
        if grupo and self.si(0.2):
            n = self.uno(10, 20, 50, 100, 200, 500, 1000)
            operador, texto = self._operador()
            return {
                "metrica": "numero_empresas",
                "operador": operador,
                "valor": n,
                "unidad": "conteo",
            }, f"con {texto} {n} empresas"
        if self.si(0.28):
            m = self.uno([r for r in RAZONES if r != "razon_corriente"])
            operador, texto = self._operador()
            v = self.uno(1, 2, 3, 5, 8, 10, 12, 15, 20, 25, 30, 40, 50, 60, 70, 80, 90)
            limite = f"{_comparar(texto, 'al')} {v}{self.uno('%', ' %', ' por ciento')}"
            return (
                {"metrica": m, "operador": operador, "valor": v, "unidad": "porcentaje"},
                f"{self.uno('con', 'con', 'que tienen')} {self.nombre(m, False)} {limite}",
            )
        if self.si(0.08):
            operador, texto = self._operador()
            v = self.uno(1, 1.5, 2, 3)
            return (
                {"metrica": "razon_corriente", "operador": operador, "valor": v, "unidad": "veces"},
                f"con razón corriente {_comparar(texto, 'a')} {str(v).replace('.', ',')}",
            )
        m = self.uno(FRECUENTES) if self.si(0.75) else self.uno(MONTOS)
        operador, texto = self._operador()
        if grupo or self.si(0.12):
            v, unidad, monto = self._billones()
        else:
            unidad = self.uno("miles_de_millones", "miles_de_millones", "miles_de_millones", "millones")
            v = self.uno(1, 2, 5, 10, 20, 30, 40, 50, 80, 100, 150, 200, 250, 300, 400, 500, 600, 800)
            monto = f"{v} mil millones" if unidad == "miles_de_millones" else f"{v} millones"
            if v == 1:
                monto = "mil millones" if unidad == "miles_de_millones" else "un millón"
            if unidad == "miles_de_millones" and v > 1 and self.si(0.2):
                unidad, v, monto = "millones", v * 1000, f"{v}.000 millones"
        if self.si(0.35):
            monto += (
                self.uno(" de pesos", " de pesos", " COP")
                if not monto.endswith(("millones", "billones", "millón", "billón")) or self.si(0.8)
                else ""
            )
        verbo = {
            "ingresos": ["que venden", "que facturan", "que vendieron", "que facturaron"],
            "utilidad_neta": ["que ganan", "que ganaron"],
            "pasivos": ["que deben"],
        }.get(m)
        if verbo and self.si(0.45):
            return {
                "metrica": m,
                "operador": operador,
                "valor": v,
                "unidad": unidad,
            }, f"{self.uno(verbo)} {texto} {monto}"
        nombre = self.nombre(m, False)
        ligado = self.uno(
            f"de {texto}",
            texto.replace("más de", "superiores a").replace("menos de", "inferiores a"),
            texto.replace("más de", "mayor a").replace("menos de", "menor a"),
            texto.replace("más de", "por encima de").replace("menos de", "por debajo de"),
        )
        return (
            {"metrica": m, "operador": operador, "valor": v, "unidad": unidad},
            self.uno(
                f"con {nombre} {ligado} {monto}",
                f"con {texto} {monto} en {nombre}",
                f"que tienen {nombre} {ligado} {monto}",
            ),
        )

    def _operador(self) -> tuple[str, str]:
        return self.uno(
            (">", "más de"),
            (">", "más de"),
            (">", "más de"),
            ("<", "menos de"),
            ("<", "menos de"),
            (">=", "al menos"),
            ("<=", "máximo"),
            (">=", "mínimo"),
        )

    def _billones(self) -> tuple[float, str, str]:
        v = self.uno(1, 1, 2, 3, 5, 10, 20, 50, 100, 0.5, 1.5)
        if v == 0.5:
            return 500, "miles_de_millones", "medio billón"
        return v, "billones", "un billón" if v == 1 else f"{str(v).replace('.', ',')} billones"

    def empresa(self):
        anios, cuando = self.anio(0.6)
        if self.si(0.35):
            a, b = self.r.sample(self.empresas, 2)
            m = self.metrica()
            plan = {
                "metricas": [m],
                "agrupar_por": ["empresa"],
                "filtros": [{"campo": "empresa", "valores": [a, b]}],
                "anios": anios,
            }
            if self.si(0.4):
                plan["orden"] = {"metrica": m, "direccion": "desc"}
                verbo = {"ingresos": "vendió más", "utilidad_neta": "ganó más", "pasivos": "debe más"}.get(m)
                texto = (
                    f"quién {verbo} {cuando}, {a} o {b}"
                    if verbo and self.si(0.7)
                    else f"quién tiene {self._extremo(m, 'desc')} {cuando}, {a} o {b}"
                )
                return plan, texto
            return plan, self.uno(
                f"compara {self.nombre(m)} de {a} y {b} {cuando}",
                f"{self.nombre(m, False)} de {a} vs {b} {cuando}",
                f"{a} contra {b} en {self.nombre(m, False)} {cuando}",
                f"compara a {a} con {b} en {self.nombre(m, False)} {cuando}",
            )
        e = self.uno(self.empresas)
        metricas = [self.metrica()]
        if self.si(0.35):
            metricas = list(dict.fromkeys([*metricas, self.metrica(), *([self.metrica()] if self.si(0.5) else [])]))
        plan = {"metricas": metricas, "filtros": [{"campo": "empresa", "valores": [e]}], "anios": anios}
        lista, corta = (
            _enumerar([self.nombre(m) for m in metricas]),
            _enumerar([_sin_articulo(self.nombre(m)) for m in metricas]),
        )
        singular = [v for v in VERBOS.get(metricas[0], []) if v.endswith(("ó", "ía")) or "ó " in v or "ía " in v]
        if len(metricas) == 1 and singular and self.si(0.45):
            return plan, f"{self.uno(singular)} {e} {cuando}"
        return plan, self.uno(
            f"{corta} de {e} {cuando}",
            f"cuál es {lista} de {e} {cuando}",
            f"cuál fue {lista} de {e} {cuando}",
            f"dame {lista} de {e} {cuando}",
            f"cómo está {e} en {corta} {cuando}",
            f"qué {_sin_articulo(self.nombre(metricas[0]))} tiene {e} {cuando}"
            if len(metricas) == 1
            else f"{corta} de {e} {cuando}",
        )

    def directa(self):
        """Preguntas cortas con un nombre propio.

        Son el par de «cuántas empresas hay en Perú» o «cuánto vendió X en 2015»: la misma forma, con lugares,
        empresas y años que sí están. Sin ellas el modelo rechaza los municipios que vio poco.
        """
        anios, cuando = self.anio(0.5)
        azar = self.r.random()
        if azar < 0.36:
            e, m = self.uno(self.empresas), self.uno("ingresos", "ingresos", "ingresos", "utilidad_neta", "pasivos", "")
            m = m or self.metrica()
            verbo = {"ingresos": self.uno("vendió", "facturó"), "utilidad_neta": "ganó", "pasivos": "debe"}.get(m)
            texto = (
                f"cuánto {verbo} {e} {cuando}" if verbo and self.si(0.7) else f"{self.nombre(m, False)} de {e} {cuando}"
            )
            return {"metricas": [m], "filtros": [{"campo": "empresa", "valores": [e]}], "anios": anios}, texto
        if self.si(0.75):
            lugar = self.uno(self.municipios)
            filtros = [{"campo": "ciudad", "valores": [lugar]}]
        else:
            d, lugar = self._departamento()
            filtros = [{"campo": "departamento", "valores": [d]}]
        en, de = f"en {lugar}", self.uno(f"de {lugar}", f"en {lugar}")
        if azar < 0.6:
            texto = self.uno(
                f"cuántas empresas hay {en} {cuando}",
                f"cuántas empresas hay {en} {cuando}",
                f"cuántas empresas reportaron {en} {cuando}",
                f"cuántas empresas son {de} {cuando}",
                f"número de empresas {de} {cuando}",
                f"cantidad de empresas {de} {cuando}",
            )
            return {"metricas": ["numero_empresas"], "filtros": filtros, "anios": anios}, texto
        if azar < 0.9:
            una = azar >= 0.82
            n = 1 if una else self.uno(3, 5, 5, 5, 10, 10, 10, 15, 20)
            formas = (
                (f"qué empresa vendió más {en}", f"cuál es la empresa que más vende {de}", f"quién vende más {en}")
                if una
                else (
                    f"top {n} de empresas {de}",
                    f"top {n} empresas {de}",
                    f"top {n} {de}",
                    f"las {n} empresas {de} que más venden",
                    f"top {n} de empresas {de} por ingresos",
                )
            )
            orden = {"metrica": "ingresos", "direccion": "desc"}
            plan = {"metricas": ["ingresos"], "agrupar_por": ["empresa"], "orden": orden, "limite": n}
            return plan | {"filtros": filtros, "anios": anios}, f"{self.uno(formas)} {cuando}"
        m = self.uno("ingresos", "ingresos", "utilidad_neta", "activos")
        texto = self.uno(
            f"{self.nombre(m, False)} {de} {cuando}",
            f"{self.nombre(m, False)} de las empresas {de} {cuando}",
            f"cuánto vendieron las empresas {de} {cuando}"
            if m == "ingresos"
            else f"total de {self.nombre(m, False)} {de} {cuando}",
        )
        return {"metricas": [m], "filtros": filtros, "anios": anios}, texto

    def gemela(self):
        """Las formas con que se pide un dato ajeno en `fuera`, pero con una métrica que sí existe.

        «Cuál es la inflación del comercio» no se responde y «cuál es el endeudamiento del comercio» sí: lo que
        decide es la métrica. No entra en el entrenamiento: con estas preguntas se calibra el rechazo.
        """
        anios, cuando = self.anio(0.4)
        m = self.uno(RAZONES) if self.si(0.5) else self.uno(FRECUENTES, MONTOS)
        m = self.uno(m) if isinstance(m, list | tuple) else m
        corta = self.nombre(m, False)
        if self.si(0.14):
            una = self.si(0.5)
            plan = {
                "metricas": [m],
                "agrupar_por": ["empresa"],
                "anios": anios,
                "orden": {"metrica": m, "direccion": "desc"},
                "limite": 1 if una else 10,
            }
            return plan, f"qué empresa tiene {self._extremo(m, 'desc')} {cuando}" if una else (
                f"top 10 de empresas por {corta} {cuando}"
            )
        azar = self.r.random()
        if azar < 0.55:
            s = self.uno(list(SECTORES))
            campo, valor, quien = "sector", s, self.uno(SECTORES[s][1])
        elif azar < 0.75:
            valor = quien = self.uno(self.empresas)
            campo = "empresa"
        elif azar < 0.88:
            campo, (valor, quien) = "departamento", self._departamento()
        else:
            valor = quien = self.uno(self.municipios)
            campo = "ciudad"
        texto = self.uno(
            f"cuál es {self.nombre(m)} de {quien} {cuando}",
            f"cuál es {self.nombre(m)} de {quien} {cuando}",
            f"cuál fue {self.nombre(m)} de {quien} {cuando}",
            f"{corta} de {quien} {cuando}",
            f"dame {self.nombre(m)} de {quien} {cuando}",
            f"muéstrame {self.nombre(m)} de {quien} {cuando}",
            f"qué {corta} tiene {quien} {cuando}",
        )
        return {"metricas": [m], "filtros": [{"campo": campo, "valores": [valor]}], "anios": anios}, texto

    def fuera(self):
        datos = {k: self.uno(v) for k, v in RELLENO.items()}
        datos |= {
            "empresa": self.uno(self.empresas),
            "empresa2": self.uno(self.empresas),
            "ciudad": self.uno(self.ciudades),
            "sector": self.uno(SECTORES[self.uno(list(SECTORES))][1]),
            "departamento": self._departamento()[1],
            "metrica": self.nombre(self.metrica()),
            "anio": self.r.randint(ANIO_MIN, ANIO_MAX),
        }
        return None, self.uno(FUERA[self.uno(list(FUERA))]).format(**datos)

    # --- armado ---------------------------------------------------------------------------------

    INTENCIONES = (
        ("total", 20),
        ("ranking", 20),
        ("por_dimension", 11),
        ("evolucion", 14),
        ("variacion", 14),
        ("umbral", 14),
        ("empresa", 9),
        ("directa", 34),
        ("fuera", 26),
    )

    def ejemplo(self) -> tuple[str, dict]:
        nombres, pesos = zip(*self.INTENCIONES, strict=True)
        plan, texto = getattr(self, self.r.choices(nombres, pesos)[0])()
        plan = {"alcance": "fuera_de_alcance"} if plan is None else {"alcance": "consulta", **plan}
        if self.si(0.8) and " hay " not in texto:
            texto = re.sub(PREGUNTA_CON, r"\1 tienen ", texto)
        return self._ensuciar(_contraer(texto)), compacto(plan)

    def con_contexto(self) -> tuple[dict, str, dict]:
        """El plan anterior, la pregunta que sigue y el plan que resulta."""
        anterior = {"alcance": "fuera_de_alcance"}
        while anterior["alcance"] != "consulta":
            _, anterior = self.ejemplo()
        if self.si(0.22):  # una pregunta nueva después de otra: el plan anterior no cuenta
            return anterior, *self.ejemplo()
        plan, texto = continuar(self, anterior)
        texto = _contraer(texto)
        if self.si(0.35):
            texto = texto.replace("¿", "").removesuffix("?" if self.si(0.5) else "")
        return anterior, self._ensuciar(texto), compacto(plan or {"alcance": "fuera_de_alcance"})

    def _ensuciar(self, texto: str) -> str:
        """Escribe como la gente: sin signos, sin tildes, en minúsculas o con un dedazo."""
        texto = " ".join(texto.replace(" ,", ",").split())
        pregunta = re.match(r"(cuánt|cuál|qué|quién|cómo|en qué|a cuánt|dónde|a cómo)", texto) is not None
        texto = texto[0].upper() + texto[1:]
        if pregunta and self.si(0.75):
            texto = f"¿{texto}?"
        elif pregunta and self.si(0.5):
            texto += "?"
        if self.si(0.22):
            texto = texto.lower()
        if self.si(0.2):
            texto = sin_tildes(texto.replace("ñ", "\0")).replace("\0", "ñ")
        if self.si(0.07):
            i = self.r.randrange(1, len(texto) - 1)
            if texto[i - 1 : i + 2].isalpha():
                invertidas = "" if self.si(0.5) else texto[i + 1] + texto[i]  # falta una letra o van al revés
                texto = texto[:i] + (invertidas + texto[i + 2 :] if invertidas else texto[i + 1 :])
        return texto


def compacto(plan: dict) -> dict:
    """Valida el plan y lo deja como lo escribiría la aplicación."""
    return Plan.model_validate({k: v for k, v in plan.items() if v}).compacto()


def _enumerar(partes: list[str]) -> str:
    return partes[0] if len(partes) == 1 else f"{', '.join(partes[:-1])} y {partes[-1]}"


def _sin_articulo(texto: str) -> str:
    return re.sub(r"^(el|la|los|las) ", "", texto)


def _contraer(texto: str) -> str:
    texto = re.sub(r"\bde el\b", "del", texto)
    texto = re.sub(r"\ba el\b", "al", texto)
    return " ".join(texto.split())


def _genero(como: str, dim: str) -> str:
    if dim in ("sector", "departamento"):
        como = (
            como.replace("endeudadas", "endeudados")
            .replace("sólidas", "sólidos")
            .replace("líquidas", "líquidos")
            .replace("a las que", "a los que")
        )
    return como


def _singular(como: str) -> str:
    cambios = {
        "venden": "vende",
        "facturan": "factura",
        "ganan": "gana",
        "pierden": "pierde",
        "perdieron": "perdió",
        "deben": "debe",
        "grandes": "grande",
        "rentables": "rentable",
        "endeudadas": "endeudada",
        "endeudados": "endeudado",
        "sólidas": "sólida",
        "sólidos": "sólido",
        "líquidas": "líquida",
        "líquidos": "líquido",
        "a la que más le debe": "a la que más le deben",
    }
    for a, b in cambios.items():
        como = re.sub(rf"\b{a}\b", b, como)
    return (
        como.replace("a las que más les", "a la que más le")
        .replace("a los que más les", "al que más le")
        .replace("le debe", "le deben")
    )


def llave(ejemplo: dict) -> str:
    """Dos ejemplos son el mismo si coinciden la pregunta y el plan que la precede."""
    return normalizar(ejemplo["pregunta"]) + json.dumps(ejemplo.get("anterior"), sort_keys=True)


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--cantidad", type=int, default=5600)
    a.add_argument("--con-contexto", type=float, default=0.38, help="parte de los ejemplos que siguen a otra pregunta")
    a.add_argument("--semilla", type=int, default=7)
    args = a.parse_args()

    banco = (AQUI.parent / "evaluacion" / "preguntas.jsonl").read_text(encoding="utf-8").splitlines()
    vistas = {llave(json.loads(linea)) for linea in banco}
    generador = Generador(Almacen(rutas.BASE), args.semilla)
    SALIDA.mkdir(exist_ok=True)
    with (SALIDA / "entrenamiento.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        escritos = 0
        while escritos < args.cantidad:
            ejemplo = {}
            if generador.si(args.con_contexto):
                ejemplo["anterior"], ejemplo["pregunta"], ejemplo["plan"] = generador.con_contexto()
            else:
                ejemplo["pregunta"], ejemplo["plan"] = generador.ejemplo()
            clave = llave(ejemplo)
            if clave in vistas:
                continue
            vistas.add(clave)
            f.write(json.dumps(ejemplo, ensure_ascii=False) + "\n")
            escritos += 1
    print(f"{escritos} ejemplos en {SALIDA / 'entrenamiento.jsonl'}")


if __name__ == "__main__":
    main()
