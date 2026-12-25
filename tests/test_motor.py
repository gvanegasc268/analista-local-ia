import json

import pytest

from analista.motor import Medicion, Motor, MotorNoDisponible, PlanInvalido
from analista.plan import Plan

AJENO = json.dumps({"alcance": "fuera_de_alcance"})
BUENO = json.dumps({"alcance": "consulta", "metricas": ["ingresos"]})
INCOHERENTE = json.dumps({"alcance": "consulta", "metricas": ["ingresos"], "agrupar_por": ["anio"], "variacion": True})


@pytest.fixture
def motor(tmp_path, monkeypatch):
    """Un motor sin servidor: las respuestas se dictan desde la prueba."""
    gguf = tmp_path / "analista-prueba.gguf"
    gguf.touch()
    m = Motor(gguf)
    m.pedidos = []

    def dictar(*respuestas):
        pendientes = list(respuestas)

        def completar(conversacion, formato=None):
            m.pedidos.append([dict(x) for x in conversacion])
            return pendientes.pop(0), Medicion(1, 1, 1, 1)

        monkeypatch.setattr(m, "completar", completar)

    m.dictar = dictar
    return m


def test_reintenta_una_vez_con_el_motivo(motor):
    motor.dictar(INCOHERENTE, BUENO)
    plan, _ = motor.planear("ingresos")
    assert plan.metricas == ["ingresos"]
    assert "ya compara" in motor.pedidos[1][-1]["content"]


def test_se_rinde_despues_del_segundo_intento(motor):
    motor.dictar('{"alcance": ', INCOHERENTE)
    with pytest.raises(PlanInvalido):
        motor.planear("ingresos")


def test_el_modelo_especializado_usa_el_prompt_corto(motor):
    motor.dictar(BUENO)
    motor.planear("ingresos")
    assert motor.pedidos == [[{"role": "user", "content": "Pregunta: ingresos"}]]


def _token(**logaritmos):
    return {"top_logprobs": [{"token": t, "logprob": p} for t, p in logaritmos.items()]}


@pytest.mark.parametrize(
    ("logaritmos", "esperado"),
    [
        ({"fuera": -0.01, "cons": -4.61}, 4.6),
        ({"cons": -0.1, "fu": -2.4, "otra": -3.0}, -2.3),
        ({"fuera": -0.001}, 29.999),
    ],
)
def test_mide_la_certeza_donde_se_decide_el_alcance(motor, monkeypatch, logaritmos, esperado):
    contenido = [_token(alcance=-0.1), _token(**logaritmos), _token(era=-0.1, consulta=-9)]
    monkeypatch.setattr(motor, "_pedir", lambda *_, **__: {"choices": [{"logprobs": {"content": contenido}}]})
    assert motor.certeza_rechazo([]) == pytest.approx(esperado)


@pytest.mark.parametrize(("certeza", "alcance"), [(9.0, "fuera_de_alcance"), (1.5, "consulta")])
def test_solo_rechaza_con_certeza(motor, monkeypatch, certeza, alcance):
    motor.dictar(AJENO, BUENO)
    monkeypatch.setattr(motor, "certeza_rechazo", lambda _: certeza)
    plan, medicion = motor.planear("Top 5 de empresas de Neiva")
    assert plan.alcance == alcance
    assert medicion.milisegundos == len(motor.pedidos)


def test_la_pregunta_anterior_viaja_como_plan_compacto(motor):
    motor.dictar(BUENO)
    motor.planear("¿y en 2023?", Plan(alcance="consulta", metricas=["ingresos"], anios=[2025]))
    assert motor.pedidos[0][0]["content"] == (
        'Anterior: {"alcance":"consulta","metricas":["ingresos"],"anios":[2025]}\nPregunta: ¿y en 2023?'
    )


def test_modelo_ausente(tmp_path):
    with pytest.raises(MotorNoDisponible, match="preparar"):
        Motor(tmp_path / "nada.gguf")
