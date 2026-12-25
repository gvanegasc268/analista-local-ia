"""Deja el equipo listo: motor, modelo y base de datos. Cada paso se omite si ya está hecho."""

from __future__ import annotations

import hashlib
import platform
import tarfile
import zipfile
from pathlib import Path

import httpx

from . import base, fuente, rutas

VERSION_LLAMA = "b13710"
URL_LLAMA = "https://github.com/ggml-org/llama.cpp/releases/download/{v}/{archivo}"
PAQUETES = {  # archivo y huella publicada
    ("Windows", "AMD64"): (
        "llama-{v}-bin-win-vulkan-x64.zip",
        "0fc304dd213c509effb10065311497023d1e708f69e0a7aee3a666812d4fd0e4",
    ),
    ("Linux", "x86_64"): (
        "llama-{v}-bin-ubuntu-vulkan-x64.tar.gz",
        "1dd42dd0b69bb98b264485ddcdd2b4c800de9323a975dc24252cf1055b9cc411",
    ),
    ("Darwin", "arm64"): (
        "llama-{v}-bin-macos-arm64.tar.gz",
        "b7230e12bf630c17c6a152aed77c5c9f9e2e154203013c0e54d5c1be7febb55d",
    ),
}

MODELO = rutas.MODELOS / "analista-0.8b-q4_k_m.gguf"
URL_MODELO = f"https://github.com/gvanegasc268/analista-local-ia/releases/download/modelo-v1.0.0/{MODELO.name}"
SHA256_MODELO = "a53f7cab5d04569ca0323b09bcc20cd4e9324ce47ecf1120facfd61f9f9b4869"


def descargar(url: str, destino: Path, sha256: str | None = None, avisar=print) -> Path:
    """Descarga con archivo parcial y verifica la huella antes de dejarlo en su sitio."""
    if destino.exists():
        return destino
    destino.parent.mkdir(parents=True, exist_ok=True)
    parcial = destino.with_name(destino.name + ".parcial")
    huella = hashlib.sha256()
    with httpx.stream("GET", url, follow_redirects=True, timeout=httpx.Timeout(120, connect=30)) as r:
        r.raise_for_status()
        total, hecho, aviso = int(r.headers.get("content-length", 0)), 0, 0
        with parcial.open("wb") as f:
            for bloque in r.iter_bytes(1 << 20):
                f.write(bloque)
                huella.update(bloque)
                hecho += len(bloque)
                if total and hecho * 10 // total > aviso:
                    aviso = hecho * 10 // total
                    avisar(f"  {destino.name}: {aviso * 10} %")
    if sha256 and huella.hexdigest() != sha256:
        parcial.unlink()
        raise RuntimeError(f"{destino.name}: la huella no coincide, se descartó la descarga")
    parcial.replace(destino)
    return destino


def motor(avisar=print) -> None:
    if any(rutas.HERRAMIENTAS.rglob("llama-server*")):
        avisar("Motor: ya está instalado.")
        return
    paquete_conocido = PAQUETES.get((platform.system(), platform.machine()))
    if paquete_conocido is None:
        raise RuntimeError("No hay binario para este sistema: instala llama.cpp y define ANALISTA_LLAMA_SERVER")
    plantilla, sha256 = paquete_conocido
    archivo = plantilla.format(v=VERSION_LLAMA)
    avisar(f"Motor: llama.cpp {VERSION_LLAMA}")
    paquete = descargar(
        URL_LLAMA.format(v=VERSION_LLAMA, archivo=archivo), rutas.HERRAMIENTAS / archivo, sha256, avisar
    )
    destino = rutas.HERRAMIENTAS / "llama"
    if archivo.endswith(".zip"):
        with zipfile.ZipFile(paquete) as z:
            z.extractall(destino)
    else:
        with tarfile.open(paquete) as t:
            t.extractall(destino, filter="data")
    paquete.unlink()


def modelo(avisar=print) -> None:
    if MODELO.exists():
        avisar("Modelo: ya está descargado.")
        return
    avisar(f"Modelo: {MODELO.name}")
    descargar(URL_MODELO, MODELO, SHA256_MODELO, avisar)


def datos(avisar=print) -> None:
    if rutas.BASE.exists():
        avisar("Datos: la base ya existe. Bórrala para reconstruirla.")
        return
    avisar("Datos: estados financieros de Supersociedades")
    filas = fuente.descargar(rutas.CRUDO, avisar=avisar)
    avisar(f"  {filas:,} filas descargadas".replace(",", "."))
    for anio, empresas in base.construir(rutas.CRUDO, rutas.BASE).items():
        avisar(f"  {anio}: {empresas:,} empresas".replace(",", "."))
    for control, casos in base.verificar(rutas.BASE).items():
        avisar(f"  {control}: {casos:,}".replace(",", "."))
