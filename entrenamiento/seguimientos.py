"""Preguntas que continúan la anterior: «¿y en 2023?», «ahora por sector», «solo los 5 primeros».

Cada función recibe el plan anterior y devuelve el plan completo que resulta y cómo se pediría, o
None si ese cambio no tiene sentido sobre ese plan.
"""

from __future__ import annotations

import copy
import re

from analista.semantica import ANIO_MAX, ANIO_MIN

from .frases import ACTIVIDADES, AJENOS, LEJOS, MOMENTOS, NUMEROS, SECTORES

LUGAR = ("departamento", "ciudad")
RUBRO = ("sector", "actividad")


def _sin(plan: dict, campos: tuple[str, ...]) -> list[dict]:
    return [f for f in plan.get("filtros", []) if f["campo"] not in campos]


def _tiene(plan: dict, campos: tuple[str, ...]) -> bool:
    return any(f["campo"] in campos for f in plan.get("filtros", []))


def _sin_serie(plan: dict) -> None:
    """Pasa de una evolución a un año puntual."""
    plan["agrupar_por"] = [d for d in plan.get("agrupar_por", []) if d != "anio"]


def otro_anio(g, plan):
    actual = max(plan.get("anios") or [ANIO_MAX])
    minimo = ANIO_MIN + 1 if plan.get("variacion") else ANIO_MIN
    if len(plan.get("anios", [])) <= 1 and "anio" not in plan.get("agrupar_por", []) and g.si(0.2):
        if actual - 1 < minimo:
            return None
        plan["anios"] = [actual - 1]
        return plan, g.uno(
            "¿y el año anterior?", "¿y un año antes?", "y el año previo", "lo mismo pero del año anterior"
        )
    a = g.uno([x for x in range(minimo, ANIO_MAX + 1) if x != actual])
    plan["anios"] = [a]
    _sin_serie(plan)
    return plan, g.uno(
        f"¿y en {a}?", f"¿y en {a}?", f"y en el {a}", f"¿y para {a}?", f"ahora en {a}", f"lo mismo para {a}",
        f"¿cómo fue en {a}?", f"y {a}?", f"pero en {a}", f"muéstrame {a}", f"cambia el año a {a}", f"¿cuánto fue en {a}?",
    )  # fmt: skip


def otro_lugar(g, plan):
    if any(d in LUGAR for d in plan.get("agrupar_por", [])) or _tiene(plan, ("empresa",)):
        return None
    filtro, donde = g.lugar()
    if filtro in plan.get("filtros", []):
        return None
    lugar = re.sub(r"^(de|en|del) ", "", donde)
    plan["filtros"] = [*_sin(plan, LUGAR), filtro]
    return plan, g.uno(
        f"¿y en {lugar}?", f"¿y en {lugar}?", f"¿y las de {lugar}?", f"ahora en {lugar}", f"¿y {lugar}?", f"solo {lugar}",
        f"lo mismo para {lugar}", f"solo las de {lugar}", f"pero en {lugar}", f"y para {lugar}", f"cambia a {lugar}",
    )  # fmt: skip


def otro_rubro(g, plan):
    if any(d in RUBRO for d in plan.get("agrupar_por", [])) or _tiene(plan, ("empresa",)):
        return None
    if g.si(0.8):
        s = g.uno(list(SECTORES))
        filtro = {"campo": "sector", "valores": [s]}
        quien = f"las {g.uno(SECTORES[s][0])}" if g.si(0.45) else g.uno(SECTORES[s][1])
    else:
        a = g.uno(list(ACTIVIDADES))
        filtro, quien = {"campo": "actividad", "valores": [a]}, f"las {g.uno(ACTIVIDADES[a])}"
    if filtro in plan.get("filtros", []):
        return None
    plan["filtros"] = [*_sin(plan, RUBRO), filtro]
    return plan, g.uno(
        f"¿y {quien}?", f"¿y {quien}?", f"¿y en {quien}?", f"ahora {quien}", f"lo mismo para {quien}", f"solo {quien}",
        f"y para {quien}", f"¿y qué tal {quien}?", f"cambia a {quien}", f"¿cómo está {quien}?",
    )  # fmt: skip


def otra_empresa(g, plan):
    propias = [f for f in plan.get("filtros", []) if f["campo"] == "empresa"]
    if not propias or len(propias[0]["valores"]) != 1:
        return None
    e = g.uno(g.empresas)
    if e == propias[0]["valores"][0]:
        return None
    if g.si(0.45):
        propias[0]["valores"] = [propias[0]["valores"][0], e]
        plan["agrupar_por"] = ["empresa", *[d for d in plan.get("agrupar_por", []) if d == "anio"]]
        return plan, g.uno(
            f"compárala con {e}", f"compáralo con {e}", f"¿y frente a {e}?", f"agrega a {e}", f"ponla al lado de {e}",
            f"compara con {e}", f"súmale {e} para comparar",
        )  # fmt: skip
    propias[0]["valores"] = [e]
    return plan, g.uno(f"¿y {e}?", f"¿y {e}?", f"¿y la de {e}?", f"ahora {e}", f"lo mismo para {e}", f"y para {e}")


def otra_metrica(g, plan):
    if plan.get("umbrales"):
        return None
    m = g.metrica(0.35)
    if m in plan["metricas"]:
        return None
    nombre = g.nombre(m)
    if g.si(0.3) and len(plan["metricas"]) < 3 and "numero_empresas" not in plan["metricas"]:
        plan["metricas"] = [*plan["metricas"], m]
        return plan, g.uno(
            f"agrega {nombre}",
            f"y también {nombre}",
            f"súmale {nombre}",
            f"incluye {nombre}",
            f"ponle {nombre} al lado",
        )
    plan["metricas"] = [m]
    if plan.get("orden"):
        plan["orden"]["metrica"] = m
    return plan, g.uno(
        f"¿y {nombre}?", f"¿y {nombre}?", f"¿y en {nombre}?", f"ahora {nombre}", f"lo mismo con {nombre}", f"¿y qué hay de {nombre}?",
        f"cámbialo por {nombre}", f"mejor {nombre}", f"pero con {nombre}",
    )  # fmt: skip


def abrir(g, plan):
    dim = g.uno("sector", "departamento", "ciudad", "empresa", "grupo_niif", "anio", "anio", "anio")
    if dim in plan.get("agrupar_por", []) or len(plan.get("agrupar_por", [])) > 1:
        return None
    if dim == "anio":
        if len(plan.get("agrupar_por", [])) == 1 and plan["agrupar_por"] != ["empresa"]:
            return None
        if plan.get("limite") or plan.get("umbrales") or (plan.get("agrupar_por") and not _tiene(plan, ("empresa",))):
            return None
        for campo in ("anios", "variacion", "orden"):
            plan.pop(campo, None)
        plan["agrupar_por"] = [*plan.get("agrupar_por", []), "anio"]
        return plan, g.uno(
            "¿cómo ha evolucionado?", "muéstralo por año", "¿y año a año?", "ábrelo por año", "¿y la evolución?", "¿y en todos los años?",
            "¿cómo ha cambiado con los años?", "quiero ver el histórico", "¿cuál ha sido la tendencia?", "por año",
        )  # fmt: skip
    if _tiene(plan, ("empresa", dim)) or "anio" in plan.get("agrupar_por", []) or plan.get("umbrales"):
        return None
    nombre = {"grupo_niif": "grupo NIIF"}.get(dim, dim)
    plan["agrupar_por"] = [dim]
    return plan, g.uno(
        f"¿y por {nombre}?", f"ábrelo por {nombre}", f"por {nombre}", f"sepáralo por {nombre}", f"muéstralo por {nombre}",
        f"ahora por {nombre}", f"divídelo por {nombre}", f"¿cómo se reparte por {nombre}?",
    )  # fmt: skip


def otro_limite(g, plan):
    grupos = plan.get("agrupar_por", [])
    if not grupos or "anio" in grupos:
        return None
    n = g.uno([x for x in (3, 5, 10, 15, 20, 30) if x != plan.get("limite")])
    plan["limite"] = n
    plan.setdefault("orden", {"metrica": plan["metricas"][0], "direccion": "desc"})
    cifra = NUMEROS.get(n, str(n)) if g.si(0.35) else str(n)
    return plan, g.uno(
        f"solo los {cifra} primeros", f"muéstrame {cifra}", f"dame los primeros {cifra}", f"solo {cifra}", f"quiero ver {cifra}",
        f"deja solo los {cifra} primeros", f"mejor un top {n}",
    )  # fmt: skip


def invertir(g, plan):
    if not plan.get("orden"):
        return None
    baja = plan["orden"]["direccion"] == "desc"
    plan["orden"]["direccion"] = "asc" if baja else "desc"
    if baja:
        return plan, g.uno(
            "¿y los que menos?",
            "¿y las que menos?",
            "ahora al revés",
            "de menor a mayor",
            "¿y los más bajos?",
            "¿y los últimos?",
        )
    return plan, g.uno(
        "¿y los que más?",
        "¿y las que más?",
        "ahora al revés",
        "de mayor a menor",
        "¿y los más altos?",
        "¿y los primeros?",
    )


def excluir(g, plan):
    if _tiene(plan, ("empresa",)):
        return None
    filtro, donde = g.exclusion()
    if _tiene(plan, (filtro["campo"],)):
        return None
    plan["filtros"] = [*plan.get("filtros", []), filtro]
    nombre = re.sub(
        r"^(sin contar|fuera de|excepto|sin incluir|excluyendo|por fuera de|sin|fuera del|por fuera del) ", "", donde
    )
    return plan, g.uno(donde, donde, f"quita {nombre}", f"¿y {donde}?", f"pero {donde}", f"sácale {nombre}")


def quitar_filtro(g, plan):
    if _tiene(plan, LUGAR) and g.si(0.55):
        plan["filtros"] = _sin(plan, LUGAR)
        return plan, g.uno(
            "¿y en todo el país?",
            "ahora en todo el país",
            "¿y a nivel nacional?",
            "para toda Colombia",
            "quita el filtro de lugar",
        )
    if _tiene(plan, RUBRO):
        plan["filtros"] = _sin(plan, RUBRO)
        return plan, g.uno(
            "¿y en todos los sectores?",
            "para todos los sectores",
            "sin filtrar por sector",
            "quita el sector",
            "¿y sin importar el sector?",
        )
    return None


def crecimiento(g, plan):
    grupos, anios = plan.get("agrupar_por", []), plan.get("anios", [])
    if plan.get("variacion") or plan.get("umbrales") or anios == [ANIO_MIN]:
        return None
    if "anio" in grupos and (len(grupos) > 1 or not anios):
        return None
    _sin_serie(plan)
    plan["variacion"] = True
    if len(anios) > 1:
        plan["anios"] = [min(anios), max(anios)] if max(anios) - min(anios) > 1 else [max(anios)]
    return plan, g.uno(
        "¿cuánto cambió frente al año anterior?", "¿y cuánto creció?", "¿cuánto creció?", "¿y frente al año anterior?", "compáralo con el año anterior",
        "¿subió o bajó?", "¿cuál fue la variación?", "¿y el crecimiento?", "¿cuánto varió?",
    ) if len(anios) < 2 else g.uno("¿cuánto cambió en ese periodo?", "¿y cuánto creció en total?", "¿cuál fue la variación entre esos años?")  # fmt: skip


def imposible(g, plan):
    texto = g.uno(
        "¿por qué?", "¿a qué se debe?", "¿por qué bajó?", "¿por qué creció tanto?", "¿cuál es la causa?", "explícame las razones",
        f"¿y en {g.uno(2015, 2017, 2018, 2019, 2020)}?", f"¿y en {g.uno(2026, 2027, 2028, 2030)}?", f"¿y en {g.uno(LEJOS)}?", f"¿y {g.uno(MOMENTOS)}?", f"¿y {g.uno(AJENOS)}?", f"ahora {g.uno(AJENOS)}", f"compáralo con {g.uno(LEJOS)}",
        "¿y cuántos empleados?", "¿y cuánto pagaron de impuestos?", "¿y el próximo año?", "¿y este mes?", "¿y qué me recomiendas?", "¿y en dólares?",
        "mándalo por correo", "gracias", "¿quién es el gerente?",
    )  # fmt: skip
    return None, texto


CAMBIOS = (
    (otro_anio, 20), (otro_lugar, 14), (otro_rubro, 14), (otra_empresa, 12), (otra_metrica, 16), (abrir, 16), (otro_limite, 6),
    (invertir, 5), (excluir, 6), (quitar_filtro, 6), (crecimiento, 9), (imposible, 13),
)  # fmt: skip


def continuar(g, anterior: dict) -> tuple[dict | None, str]:
    """Aplica un cambio al azar que tenga sentido sobre el plan anterior."""
    funciones, pesos = zip(*CAMBIOS, strict=True)
    while True:
        resultado = g.r.choices(funciones, pesos)[0](g, copy.deepcopy(anterior))
        if resultado is not None:
            return resultado
