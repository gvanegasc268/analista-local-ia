"""Motor de lenguaje local: arranca llama-server y le pide planes de consulta."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, replace
from pathlib import Path

import httpx
from pydantic import ValidationError

from . import rutas
from .plan import Plan
from .prompt import esquema, mensajes

PREFIJO_ESPECIALIZADO = "analista-"  # modelos entrenados con entrenamiento/entrenar.py
CONTEXTO = 4096
MAX_TOKENS = 400
ESPERA_ARRANQUE = 120
# Ventaja mínima, en logaritmo, de «fuera de alcance» sobre «consulta» para aceptar un rechazo: 95 % de certeza.
# Un modelo pequeño duda con los nombres que no conoce. El valor sale de evaluacion/calibrar.py.
CERTEZA_RECHAZO = 3.0


class MotorNoDisponible(RuntimeError):
    """Falta el modelo, falta llama-server o no responde."""


class PlanInvalido(ValueError):
    """El modelo no produjo un plan coherente ni en el segundo intento."""


@dataclass(frozen=True)
class Medicion:
    milisegundos: float
    tokens_prompt: int
    tokens_salida: int
    tokens_por_segundo: float


def ubicar_servidor() -> Path:
    indicado = os.environ.get("ANALISTA_LLAMA_SERVER")
    candidatos = [Path(indicado)] if indicado else sorted(rutas.HERRAMIENTAS.rglob("llama-server*"))
    for c in candidatos:
        if c.is_file() and c.suffix in ("", ".exe"):
            return c
    if en_path := shutil.which("llama-server"):
        return Path(en_path)
    raise MotorNoDisponible("No encontré llama-server. Ejecuta: python -m analista preparar")


def _puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Motor:
    """Servidor de inferencia propio, atado a 127.0.0.1 y cerrado al terminar."""

    def __init__(self, modelo: Path, capas_gpu: int = 99, hilos: int | None = None):
        if not modelo.exists():
            raise MotorNoDisponible(f"No existe el modelo {modelo}. Ejecuta: python -m analista preparar")
        self.modelo = modelo
        self.especializado = modelo.name.startswith(PREFIJO_ESPECIALIZADO)
        self.capas_gpu = capas_gpu
        self.hilos = hilos
        self._proceso: subprocess.Popen | None = None
        self._cliente: httpx.Client | None = None

    def __enter__(self) -> Motor:
        puerto = _puerto_libre()
        orden = [
            str(ubicar_servidor()),
            "--model",
            str(self.modelo),
            "--host",
            "127.0.0.1",
            "--port",
            str(puerto),
            "--ctx-size",
            str(CONTEXTO),
            "--parallel",
            "1",
            "--n-gpu-layers",
            str(self.capas_gpu),
            "--jinja",
            "--reasoning-budget",
            "0",
        ]
        if self.hilos:
            orden += ["--threads", str(self.hilos)]
        ventana = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        self._proceso = subprocess.Popen(
            orden, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=ventana
        )
        self._cliente = httpx.Client(base_url=f"http://127.0.0.1:{puerto}", timeout=180, trust_env=False)
        try:
            self._esperar()
        except BaseException:
            self.cerrar()
            raise
        return self

    def __exit__(self, *_) -> None:
        self.cerrar()

    def cerrar(self) -> None:
        if self._cliente:
            self._cliente.close()
        if self._proceso and self._proceso.poll() is None:
            self._proceso.terminate()
            try:
                self._proceso.wait(10)
            except subprocess.TimeoutExpired:
                self._proceso.kill()

    def _esperar(self) -> None:
        limite = time.monotonic() + ESPERA_ARRANQUE
        while time.monotonic() < limite:
            if self._proceso.poll() is not None:
                raise MotorNoDisponible(f"llama-server terminó con código {self._proceso.returncode}")
            try:
                if self._cliente.get("/health").status_code == 200:
                    return
            except httpx.TransportError:
                pass
            time.sleep(0.3)
        raise MotorNoDisponible("llama-server no respondió a tiempo")

    def _pedir(self, conversacion: list[dict], formato: dict | None, **opciones) -> dict:
        cuerpo = {
            "messages": conversacion,
            "temperature": 0,
            "max_tokens": MAX_TOKENS,
            "cache_prompt": True,
            "chat_template_kwargs": {"enable_thinking": False},
            **opciones,
        }
        if formato:
            cuerpo["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "plan", "strict": True, "schema": formato},
            }
        try:
            r = self._cliente.post("/v1/chat/completions", json=cuerpo)
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise MotorNoDisponible(f"El motor de lenguaje falló: {e}") from e
        return r.json()

    def completar(self, conversacion: list[dict], formato: dict | None = None) -> tuple[str, Medicion]:
        inicio = time.perf_counter()
        datos = self._pedir(conversacion, formato)
        tiempos = datos.get("timings", {})
        return datos["choices"][0]["message"]["content"], Medicion(
            milisegundos=(time.perf_counter() - inicio) * 1000,
            tokens_prompt=tiempos.get("prompt_n", 0),
            tokens_salida=tiempos.get("predicted_n", 0),
            tokens_por_segundo=tiempos.get("predicted_per_second", 0.0),
        )

    def _rechazo_dudoso(self, plan: Plan, conversacion: list[dict]) -> bool:
        if not self.especializado or plan.alcance == "consulta":
            return False
        return self.certeza_rechazo(conversacion) < CERTEZA_RECHAZO

    def certeza_rechazo(self, conversacion: list[dict]) -> float:
        """Cuánto prefiere el modelo «fuera de alcance» sobre «consulta», en el punto en que lo decide."""
        datos = self._pedir(conversacion, esquema(), max_tokens=8, logprobs=True, top_logprobs=12)
        for token in datos["choices"][0]["logprobs"]["content"]:
            opciones = [(o["token"].strip('"'), o["logprob"]) for o in token["top_logprobs"]]
            fuera, consulta = (
                [p for t, p in opciones if t and valor.startswith(t)] for valor in ("fuera_de_alcance", "consulta")
            )
            if fuera or consulta:
                return max(fuera, default=-30.0) - max(consulta, default=-30.0)
        return 0.0

    def planear(self, pregunta: str, anterior: Plan | None = None) -> tuple[Plan, Medicion]:
        """Convierte una pregunta en un plan. Si el plan es incoherente, reintenta una vez con el motivo.

        `anterior` es el plan de la pregunta previa, para entender «¿y en 2023?».
        """
        conversacion = mensajes(pregunta, self.especializado, anterior.compacto() if anterior else None)
        formato = esquema()
        for _ in range(2):
            texto, medicion = self.completar(conversacion, formato)
            try:
                plan = Plan.model_validate(json.loads(texto))
                if not self._rechazo_dudoso(plan, conversacion):
                    return plan, medicion
                formato = esquema(puede_rechazar=False)
                texto, segunda = self.completar(conversacion, formato)
                total = medicion.milisegundos + segunda.milisegundos
                return Plan.model_validate(json.loads(texto)), replace(segunda, milisegundos=total)
            except ValidationError as e:
                motivo = e.errors()[0]["msg"]
            except json.JSONDecodeError:
                motivo = "el JSON quedó incompleto"
            conversacion += [
                {"role": "assistant", "content": texto},
                {"role": "user", "content": f"Ese plan no es válido: {motivo}. Corrígelo."},
            ]
        raise PlanInvalido(motivo)
