"""Especializa un modelo pequeño en convertir preguntas en planes, con LoRA y en un portátil.

    python -m entrenamiento.entrenar --base <carpeta del modelo original> --destino <carpeta>

Solo se entrena sobre el plan: la pregunta y la instrucción no cuentan en la pérdida. Al final se
funden los pesos y se guarda una carpeta que convert_hf_to_gguf.py de llama.cpp acepta tal cual.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import shutil
import time
from pathlib import Path

import torch
from peft import LoraConfig, get_peft_model
from safetensors.torch import load_file, save_file
from transformers import AutoModelForImageTextToText, AutoTokenizer
from transformers.models.qwen3_5 import modeling_qwen3_5

from analista.prompt import compactar, mensajes

SALIDA = Path(__file__).parent / "salida"
IGNORAR = -100


def convolucion_causal(x, pesos, sesgo=None, activation=None, **_) -> torch.Tensor:
    """La convolución por canal del modelo, escrita como suma de desplazamientos.

    Da lo mismo que conv1d. En gráficas AMD, conv1d compila un núcleo por cada largo de secuencia.
    """
    ancho = pesos.shape[-1]
    relleno = torch.nn.functional.pad(x, (ancho - 1, 0))
    salida = sum(relleno[..., k : k + x.shape[-1]] * pesos[:, k, None] for k in range(ancho))
    if sesgo is not None:
        salida = salida + sesgo[:, None]
    return getattr(torch.nn.functional, activation)(salida) if activation else salida


def tokenizar(tok, ejemplo: dict) -> tuple[list[int], int]:
    """Los tokens del ejemplo completo y cuántos son de la pregunta."""
    entrada = tok.apply_chat_template(
        mensajes(ejemplo["pregunta"], especializado=True, anterior=ejemplo.get("anterior")),
        tokenize=False,
        add_generation_prompt=True,
        enable_thinking=False,
    )
    plan = compactar(ejemplo["plan"]) + "<|im_end|>"
    previos = tok(entrada, add_special_tokens=False)["input_ids"]
    return previos + tok(plan, add_special_tokens=False)["input_ids"], len(previos)


def lotes(datos: list[tuple[list[int], int]], tamano: int, azar: random.Random) -> list[list[int]]:
    """Agrupa ejemplos de largo parecido para no gastar cómputo en relleno."""
    indices = list(range(len(datos)))
    azar.shuffle(indices)
    bloque = tamano * 50
    grupos = []
    for i in range(0, len(indices), bloque):
        tramo = sorted(indices[i : i + bloque], key=lambda j: len(datos[j][0]))
        grupos += [tramo[k : k + tamano] for k in range(0, len(tramo), tamano)]
    azar.shuffle(grupos)
    return grupos


def ancho(datos, grupo: list[int]) -> int:
    """Largo del lote en múltiplos de 32: con pocos tamaños distintos se compilan menos núcleos."""
    return -(-max(len(datos[j][0]) for j in grupo) // 32) * 32


def partes(datos, grupo: list[int], tokens: int) -> list[list[int]]:
    """Divide el lote en pasadas que caben en la memoria de la gráfica."""
    n = max(1, tokens // ancho(datos, grupo))
    return [grupo[i : i + n] for i in range(0, len(grupo), n)]


def armar(datos, grupo: list[int], relleno: int, dispositivo: str) -> tuple[torch.Tensor, torch.Tensor]:
    largo = ancho(datos, grupo)
    ids = torch.full((len(grupo), largo), relleno)
    etiquetas = torch.full((len(grupo), largo), IGNORAR)
    for fila, j in enumerate(grupo):
        tokens, previos = datos[j]
        ids[fila, : len(tokens)] = torch.tensor(tokens)
        etiquetas[fila, previos : len(tokens)] = torch.tensor(tokens[previos:])
    return ids.to(dispositivo), etiquetas.to(dispositivo)


class Cabeza:
    """Capa de salida recortada a los tokens que aparecen en los datos y una muestra del resto.

    El vocabulario completo tiene 248.000 entradas y calcularlo cuesta tanto como varias capas.
    """

    def __init__(self, modelo, datos, dispositivo, muestra: int = 8000):
        pesos = modelo.lm_head.weight
        usados = {t for tokens, _ in datos for t in tokens}
        elegidos = sorted(usados | set(torch.randperm(len(pesos))[:muestra].tolist()))
        self.pesos = pesos[torch.tensor(elegidos, device=pesos.device)].detach().to(dispositivo)
        self.posicion = torch.full((len(pesos),), IGNORAR)
        self.posicion[elegidos] = torch.arange(len(elegidos))
        self.posicion = self.posicion.to(dispositivo)

    def perdida(self, modelo, ids, etiquetas) -> torch.Tensor:
        ocultos = modelo.model.language_model(input_ids=ids, use_cache=False).last_hidden_state
        objetivo = etiquetas[:, 1:]
        mascara = objetivo != IGNORAR  # solo donde hay plan
        logits = torch.nn.functional.linear(ocultos[:, :-1][mascara], self.pesos)
        por_token = torch.nn.functional.cross_entropy(
            logits.float(), self.posicion[objetivo[mascara]], reduction="none"
        )
        # Cada ejemplo pesa lo mismo: si no, el plan corto de «fuera de alcance» casi no cuenta.
        reparto = (mascara / mascara.sum(1, keepdim=True))[mascara]
        return (por_token * reparto).sum() / len(ids)


class Avance:
    """Guarda el estado cada tantos pasos para poder seguir donde quedó si la corrida se cae."""

    def __init__(self, archivo: Path, corrida: dict, entrenables, optimizador, tasa):
        self.archivo, self.corrida = archivo, corrida
        self.entrenables, self.optimizador, self.tasa = entrenables, optimizador, tasa

    def guardar(self, paso: int) -> None:
        parcial = self.archivo.with_suffix(".parcial")
        torch.save(
            {
                "corrida": self.corrida,
                "paso": paso,
                "pesos": [p.detach().cpu() for p in self.entrenables],
                "optimizador": self.optimizador.state_dict(),
                "tasa": self.tasa.state_dict(),
            },
            parcial,
        )
        parcial.replace(self.archivo)

    def recuperar(self) -> int:
        if not self.archivo.exists():
            return 0
        estado = torch.load(self.archivo, map_location="cpu", weights_only=True)
        if estado["corrida"] != self.corrida:
            return 0
        for p, guardado in zip(self.entrenables, estado["pesos"], strict=True):
            p.data.copy_(guardado)
        self.optimizador.load_state_dict(estado["optimizador"])
        self.tasa.load_state_dict(estado["tasa"])
        return estado["paso"]


def fundir(modelo, base: Path, destino: Path) -> None:
    """Suma las matrices LoRA a los pesos originales y conserva los nombres del archivo de origen."""
    archivo = next(base.glob("model*.safetensors"))
    pesos = load_file(archivo)
    cambiados = 0
    for nombre, modulo in modelo.named_modules():
        if not hasattr(modulo, "lora_A") or not modulo.lora_A:
            continue
        clave = nombre.removeprefix("base_model.model.") + ".weight"
        delta = modulo.get_delta_weight("default").float().cpu()
        pesos[clave] = (pesos[clave].float() + delta).to(pesos[clave].dtype).contiguous()
        cambiados += 1
    if not cambiados:
        raise RuntimeError("No se fundió ninguna matriz")
    destino.mkdir(parents=True, exist_ok=True)
    save_file(pesos, destino / archivo.name, metadata={"format": "pt"})
    for f in base.iterdir():
        if f.is_file() and f.suffix != ".safetensors":
            shutil.copy(f, destino / f.name)
    print(f"{cambiados} matrices fundidas en {destino}")


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--base", type=Path, required=True)
    a.add_argument("--destino", type=Path, default=SALIDA / "fundido")
    a.add_argument("--lote", type=int, default=16)
    a.add_argument("--tokens", type=int, default=1280, help="tope de tokens por pasada; bajarlo si falta memoria")
    a.add_argument("--desde", type=Path, help="avance.pt de otra corrida: empieza con esos pesos")
    a.add_argument("--epocas", type=float, default=1)
    a.add_argument("--tasa", type=float, default=3e-4)
    a.add_argument("--rango", type=int, default=16)
    a.add_argument("--pasos", type=int, default=0, help="corta antes: sirve para medir cuánto tarda un paso")
    a.add_argument("--semilla", type=int, default=7)
    a.add_argument("--dispositivo", default="cuda" if torch.cuda.is_available() else "cpu")
    args = a.parse_args()

    modeling_qwen3_5.causal_conv1d_fn = convolucion_causal
    torch.manual_seed(args.semilla)
    azar = random.Random(args.semilla)
    tok = AutoTokenizer.from_pretrained(args.base)
    lineas = (SALIDA / "entrenamiento.jsonl").read_text(encoding="utf-8").splitlines()
    datos = [tokenizar(tok, json.loads(linea)) for linea in lineas]
    validacion, datos = datos[:200], datos[200:]
    largos = [len(t) for t, _ in datos]
    print(
        f"{len(datos)} ejemplos, {sum(largos) / len(largos):.0f} tokens en promedio, {max(largos)} el mayor", flush=True
    )

    modelo = AutoModelForImageTextToText.from_pretrained(args.base, dtype=torch.bfloat16).to(args.dispositivo)
    cabeza = Cabeza(modelo, datos + validacion, args.dispositivo)
    modelo = get_peft_model(
        modelo,
        LoraConfig(
            r=args.rango,
            lora_alpha=args.rango * 2,
            lora_dropout=0.0,
            target_modules=r".*language_model\.layers\.\d+\.(self_attn\.(q|k|v|o)_proj|linear_attn\.(in_proj_\w+|out_proj)"
            r"|mlp\.(gate|up|down)_proj)",
        ),
    )
    entrenables = [p for p in modelo.parameters() if p.requires_grad]
    for p in entrenables:
        p.data = p.data.float()  # las matrices LoRA en precisión completa: en bf16 los pasos pequeños se pierden
    print(f"{sum(p.numel() for p in entrenables) / 1e6:.1f} M de parámetros entrenables", flush=True)
    interno, relleno = modelo.base_model.model, tok.pad_token_id or 0

    grupos = []
    while len(grupos) < math.ceil(args.epocas * len(datos) / args.lote):
        grupos += lotes(datos, args.lote, azar)
    grupos = grupos[: args.pasos or math.ceil(args.epocas * len(datos) / args.lote)]
    calentamiento = max(1, len(grupos) // 20)
    optimizador = torch.optim.AdamW(entrenables, lr=args.tasa, weight_decay=0.01)
    plan_tasa = torch.optim.lr_scheduler.LambdaLR(
        optimizador,
        lambda s: min((s + 1) / calentamiento, 0.05 + 0.475 * (1 + math.cos(math.pi * s / len(grupos)))),
    )

    def validar() -> float:
        with torch.no_grad():
            tandas = [armar(validacion, list(range(i, i + 5)), relleno, args.dispositivo) for i in range(0, 200, 5)]
            return sum(cabeza.perdida(interno, *t).item() for t in tandas) / len(tandas)

    corrida = {k: v for k, v in vars(args).items() if k in ("lote", "epocas", "tasa", "rango", "semilla", "pasos")}
    avance = Avance(SALIDA / "avance.pt", corrida | {"ejemplos": len(datos)}, entrenables, optimizador, plan_tasa)
    hechos = avance.recuperar()
    if args.desde and not hechos:
        for p, guardado in zip(
            entrenables, torch.load(args.desde, map_location="cpu", weights_only=True)["pesos"], strict=True
        ):
            p.data.copy_(guardado)
    if hechos:
        print(f"sigue desde el paso {hechos}", flush=True)
    inicio, reciente = time.time(), []
    for paso, grupo in enumerate(grupos[hechos:], hechos + 1):
        valor = 0.0
        for parte in partes(datos, grupo, args.tokens):
            aporte = cabeza.perdida(interno, *armar(datos, parte, relleno, args.dispositivo)) * len(parte) / len(grupo)
            aporte.backward()
            valor += aporte.item()
        torch.nn.utils.clip_grad_norm_(entrenables, 1.0)
        optimizador.step()
        optimizador.zero_grad(set_to_none=True)
        plan_tasa.step()
        reciente = [*reciente[-19:], valor]
        if paso % 10 == 0 or paso == len(grupos):
            por_paso = (time.time() - inicio) / (paso - hechos)
            falta = por_paso * (len(grupos) - paso) / 60
            print(
                f"paso {paso}/{len(grupos)}  pérdida {sum(reciente) / len(reciente):.4f}  {por_paso:.1f} s/paso  "
                f"faltan {falta:.0f} min",
                flush=True,
            )
        if paso % 20 == 0 and not args.pasos:
            avance.guardar(paso)
        if paso % 100 == 0:
            print(f"  validación {validar():.4f}", flush=True)
    if args.pasos:
        return
    print(f"validación final {validar():.4f}", flush=True)
    modelo.save_pretrained(SALIDA / "adaptador")
    fundir(modelo, args.base, args.destino)
    avance.archivo.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
