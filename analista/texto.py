"""Texto: normalización para comparar y reparación de los caracteres dañados de la fuente."""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from pathlib import Path

DANADO = "\ufffd"
VOCABULARIO = Path(__file__).with_name("vocabulario.txt")


def sin_tildes(texto: str) -> str:
    """Quita tildes y diéresis; la eñe pasa a ene."""
    return "".join(c for c in unicodedata.normalize("NFD", texto) if not unicodedata.combining(c))


def normalizar(texto: str) -> str:
    """Forma para comparar: mayúsculas, sin tildes, sin puntuación y con espacios simples."""
    limpio = re.sub(r"[^A-Z0-9&]+", " ", sin_tildes(texto).upper())
    return " ".join(limpio.split())


def _indice(palabras: list[str]) -> dict[str, str | None]:
    """Mapa de palabra dañada (cada letra especial cambiada por U+FFFD) a palabra correcta."""
    indice: dict[str, str | None] = {}
    for palabra in dict.fromkeys(palabras):
        danada = re.sub(r"[^a-z]", DANADO, palabra)
        if danada != palabra:
            indice[danada] = palabra if danada not in indice else None  # ambigua: no se repara
    return indice


@lru_cache(maxsize=1)
def _reparaciones() -> dict[str, str | None]:
    lineas = VOCABULARIO.read_text(encoding="utf-8").splitlines()
    return _indice([p for linea in lineas if not linea.startswith("#") for p in linea.split()])


def _como(correcta: str, original: str) -> str:
    """Aplica a la palabra correcta las mayúsculas de la original."""
    letras = original.replace(DANADO, "")
    if letras.isupper():
        return correcta.upper()
    return correcta.capitalize() if letras[:1].isupper() and original[:1] != DANADO else correcta


def reparar(texto: str) -> str:
    """Repara las palabras conocidas y retira el carácter dañado de las demás.

    Nunca adivina: si una palabra dañada no está en el vocabulario, o encaja con dos, el
    carácter se cambia por un punto medio para que se note que la fuente lo perdió.
    """

    def cambiar(m: re.Match[str]) -> str:
        palabra = m.group(0)
        correcta = _reparaciones().get(palabra.lower())
        return _como(correcta, palabra) if correcta else palabra.replace(DANADO, "·")

    if DANADO in texto:
        texto = re.sub(rf"[\w{DANADO}]*{DANADO}[\w{DANADO}]*", cambiar, texto)
    return " ".join(texto.split())
