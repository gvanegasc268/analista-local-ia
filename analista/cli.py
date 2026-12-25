"""Línea de comandos: preparar el equipo, abrir la aplicación o preguntar desde la terminal."""

from __future__ import annotations

import argparse
import sys
import webbrowser
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Timer

import httpx

from . import __version__, preparar, rutas
from .almacen import Almacen
from .motor import Motor
from .plan import Plan
from .servicio import Analista


@contextmanager
def abrir(modelo: Path, capas_gpu: int = 99) -> Iterator[Analista]:
    almacen = Almacen(rutas.BASE)
    with Motor(modelo, capas_gpu=capas_gpu) as motor:
        yield Analista(motor, almacen)


def _imprimir(resultado) -> None:
    print(f"\n{resultado.respuesta}")
    for supuesto in resultado.supuestos or []:
        print(f"  Nota: {supuesto}")
    if resultado.filas:
        titulos = [c["etiqueta"] for c in resultado.columnas]
        anchos = [max(len(t), *(len(f[i]) for f in resultado.texto)) for i, t in enumerate(titulos)]
        print("\n" + "  ".join(t.ljust(a) for t, a in zip(titulos, anchos, strict=True)))
        for fila in resultado.texto:
            print("  ".join(v.ljust(a) for v, a in zip(fila, anchos, strict=True)))
    if resultado.sql:
        print(f"\n{resultado.sql}")


def _argumentos() -> argparse.ArgumentParser:
    a = argparse.ArgumentParser(prog="analista", description="Analista de datos que se ejecuta en tu equipo.")
    a.add_argument("--version", action="version", version=__version__)
    comunes = argparse.ArgumentParser(add_help=False)
    comunes.add_argument("--modelo", type=Path, default=preparar.MODELO, help="archivo GGUF")
    comunes.add_argument("--capas-gpu", type=int, default=99, help="0 para usar solo el procesador")

    ordenes = a.add_subparsers(dest="orden", required=True)
    ordenes.add_parser("preparar", help="descarga el motor, el modelo y los datos")
    abrir_ = ordenes.add_parser("abrir", parents=[comunes], help="abre la aplicación en el navegador")
    abrir_.add_argument("--puerto", type=int, default=8080)
    abrir_.add_argument("--sin-navegador", action="store_true")
    preguntar = ordenes.add_parser("preguntar", parents=[comunes], help="responde en la terminal")
    preguntar.add_argument("preguntas", nargs="+", help="cada una puede continuar la anterior")
    ordenes.add_parser("verificar", help="corre los controles de calidad de la base")
    return a


def main(argumentos: list[str] | None = None) -> int:
    for salida in (sys.stdout, sys.stderr):
        salida.reconfigure(encoding="utf-8", errors="replace")
    args = _argumentos().parse_args(argumentos)
    try:
        if args.orden == "preparar":
            preparar.motor()
            preparar.modelo()
            preparar.datos()
            print("\nListo. Abre la aplicación con: python -m analista abrir")
        elif args.orden == "verificar":
            from .base import verificar

            for control, casos in verificar(rutas.BASE).items():
                print(f"{casos:>8}  {control}")
        elif args.orden == "preguntar":
            with abrir(args.modelo, args.capas_gpu) as analista:
                anterior = None
                for pregunta in args.preguntas:
                    r = analista.responder(pregunta, anterior)
                    _imprimir(r)
                    if r.estado == "ok":
                        anterior = Plan.model_validate(r.plan)
        else:
            import uvicorn

            from .api import crear_app

            app = crear_app(lambda: abrir(args.modelo, args.capas_gpu))
            if not args.sin_navegador:
                Timer(4, webbrowser.open, [f"http://127.0.0.1:{args.puerto}"]).start()
            print(f"Analista local en http://127.0.0.1:{args.puerto}  (Ctrl+C para cerrar)")
            uvicorn.run(app, host="127.0.0.1", port=args.puerto, log_level="warning")
    except httpx.HTTPError as e:
        print(f"Error: se cortó la descarga ({e}). Repite la orden: sigue desde el último archivo.", file=sys.stderr)
        return 1
    except (FileNotFoundError, RuntimeError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0
