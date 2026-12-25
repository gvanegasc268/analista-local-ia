"""Con cuánta certeza hay que aceptar un rechazo.

    python -m evaluacion.calibrar --modelo modelos/analista-0.8b-q4_k_m.gguf

Mide la ventaja de «fuera de alcance» sobre «consulta» en preguntas nuevas del generador, unas que se
pueden responder y otras que no, y muestra cuántas se equivocan con cada umbral. Usa una semilla distinta
a la del entrenamiento y descarta las preguntas que estén en él. No toca el conjunto de prueba.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from analista import rutas
from analista.almacen import Almacen
from analista.motor import CERTEZA_RECHAZO, Motor
from analista.prompt import mensajes
from entrenamiento.generar import SALIDA, Generador, _contraer

UMBRALES = (0, 1, 2, 3, 4, 5, 6, 8, 10)


def preguntas(generador: Generador, intenciones: tuple, cantidad: int, vistas: set[str]) -> list[str]:
    elegidas: list[str] = []
    while len(elegidas) < cantidad:
        _, texto = generador.uno(intenciones)()
        texto = generador._ensuciar(_contraer(texto))
        if texto not in vistas:
            elegidas.append(texto)
    return elegidas


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--modelo", type=Path, required=True)
    a.add_argument("--cantidad", type=int, default=150, help="preguntas de cada clase")
    a.add_argument("--semilla", type=int, default=991)
    args = a.parse_args()

    g = Generador(Almacen(rutas.BASE), args.semilla)
    ejemplos = SALIDA / "entrenamiento.jsonl"
    lineas = ejemplos.read_text(encoding="utf-8").splitlines() if ejemplos.exists() else []
    vistas = {json.loads(linea)["pregunta"] for linea in lineas}
    validas = preguntas(g, (g.directa, g.gemela, g.total, g.ranking, g.empresa), args.cantidad, vistas)
    ajenas = preguntas(g, (g.fuera,), args.cantidad, vistas)
    with Motor(args.modelo) as motor:
        en_validas, en_ajenas = (
            [motor.certeza_rechazo(mensajes(p, especializado=True)) for p in grupo] for grupo in (validas, ajenas)
        )
    print("umbral  rechazos sin razón  ajenas aceptadas")
    for umbral in UMBRALES:
        malos, colados = sum(c >= umbral for c in en_validas), sum(c < umbral for c in en_ajenas)
        actual = "  <- en uso" if umbral == CERTEZA_RECHAZO else ""
        print(f"{umbral:>6}  {malos:>9} de {len(validas):<5}  {colados:>8} de {len(ajenas)}{actual}")


if __name__ == "__main__":
    main()
