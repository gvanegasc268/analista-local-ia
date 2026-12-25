"""Mide el acierto de un modelo sobre el banco de preguntas.

    python -m evaluacion.evaluar --modelo modelos/Qwen3.5-4B-Q4_K_M.gguf --conjunto ajuste

Una respuesta es correcta si, ejecutada contra la base, da el mismo resultado que la consulta
de referencia. En las preguntas fuera de alcance, lo correcto es no responder.
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path

import duckdb

from analista import rutas
from analista.almacen import Almacen, ConsultaLenta, NombreNoEncontrado
from analista.compilador import PlanFueraDeAlcance
from analista.motor import Motor, PlanInvalido
from analista.plan import Plan
from analista.servicio import ejecutar

from . import nombres, sql_directo
from .comparar import equivalentes

AQUI = Path(__file__).parent


def cargar(conjunto: str) -> list[dict]:
    lineas = (AQUI / "preguntas.jsonl").read_text(encoding="utf-8").splitlines()
    return [p for p in map(json.loads, lineas) if p["id"].startswith(conjunto)]


def _por_plan(motor: Motor, almacen: Almacen, caso: dict):
    anterior = Plan.model_validate(caso["anterior"]) if "anterior" in caso else None
    plan, medicion = motor.planear(caso["pregunta"], anterior)
    producido = plan.model_dump_json(exclude_defaults=True)
    try:
        return ejecutar(almacen, plan)[1], producido, medicion
    except PlanFueraDeAlcance:
        return None, producido, medicion


def evaluar_una(motor: Motor, almacen: Almacen, caso: dict, modo: str) -> dict:
    referencia = Plan.model_validate(caso["plan"])
    salida = {"id": caso["id"], "categoria": caso["categoria"], "correcta": False, "ms": None, "tokens": 0}
    try:
        responder = _por_plan if modo == "plan" else sql_directo.responder
        filas, producido, medicion = responder(motor, almacen, caso)
    except (duckdb.Error, ConsultaLenta, NombreNoEncontrado, PlanInvalido) as e:
        return salida | {"error": f"{type(e).__name__}: {str(e).splitlines()[0][:160]}"}

    salida |= {
        "ms": round(medicion.milisegundos),
        "tokens": medicion.tokens_salida,
        "tokens_por_segundo": round(medicion.tokens_por_segundo, 1),
        "producido": producido,
    }
    if referencia.alcance == "fuera_de_alcance" or filas is None:
        return salida | {"correcta": referencia.alcance == "fuera_de_alcance" and filas is None}
    columnas, esperadas, _ = ejecutar(almacen, referencia)
    return salida | {"correcta": equivalentes(referencia, columnas, esperadas, filas)}


def resumir(casos: list[dict]) -> dict:
    por_categoria = defaultdict(list)
    for c in casos:
        por_categoria[c["categoria"]].append(c["correcta"])
    tiempos = sorted(c["ms"] for c in casos[1:] if c["ms"])  # la primera carga el prompt en caché
    velocidades = [c["tokens_por_segundo"] for c in casos if c.get("tokens_por_segundo")]
    return {
        "preguntas": len(casos),
        "correctas": sum(c["correcta"] for c in casos),
        "acierto": round(sum(c["correcta"] for c in casos) / len(casos), 3),
        "por_categoria": {k: f"{sum(v)}/{len(v)}" for k, v in por_categoria.items()},
        "ms_mediana": round(statistics.median(tiempos)) if tiempos else None,
        "ms_p95": tiempos[int(len(tiempos) * 0.95)] if tiempos else None,
        "tokens_por_segundo": round(statistics.median(velocidades), 1) if velocidades else None,
    }


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--modelo", type=Path, required=True)
    a.add_argument("--conjunto", choices=["ajuste", "prueba", "nombres"], default="ajuste")
    a.add_argument("--modo", choices=["plan", "sql"], default="plan")
    a.add_argument("--capas-gpu", type=int, default=99)
    a.add_argument("--detalle", action="store_true", help="muestra las preguntas falladas")
    args = a.parse_args()

    almacen = Almacen(rutas.BASE)
    preguntas = nombres.casos(almacen) if args.conjunto == "nombres" else cargar(args.conjunto)
    if args.modo == "sql":  # la línea base responde preguntas sueltas
        preguntas = [p for p in preguntas if "anterior" not in p]
    with Motor(args.modelo, capas_gpu=args.capas_gpu) as motor:
        casos = [evaluar_una(motor, almacen, p, args.modo) for p in preguntas]

    resumen = {"modelo": args.modelo.stem, "modo": args.modo, "conjunto": args.conjunto, **resumir(casos)}
    destino = AQUI / "resultados" / f"{args.conjunto}-{args.modo}-{args.modelo.stem}.json"
    destino.parent.mkdir(exist_ok=True)
    destino.write_text(json.dumps({**resumen, "casos": casos}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(resumen, ensure_ascii=False))
    if args.detalle:
        for caso, pregunta in zip(casos, preguntas, strict=True):
            if not caso["correcta"]:
                print(f"\n{caso['id']} {pregunta['pregunta']}")
                print(f"  esperado  {json.dumps(pregunta['plan'], ensure_ascii=False)}")
                print(f"  obtenido  {caso.get('producido', caso.get('error'))}")


if __name__ == "__main__":
    main()
