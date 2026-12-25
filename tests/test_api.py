from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from analista.api import _celda, crear_app
from analista.motor import Medicion, MotorNoDisponible
from analista.plan import Plan
from analista.servicio import NO_SE, Analista

PLANES = {
    "ingresos de Quindío": {
        "alcance": "consulta",
        "metricas": ["ingresos"],
        "filtros": [{"campo": "departamento", "valores": ["Quindío"]}],
    },
    "empresa inventada": {
        "alcance": "consulta",
        "metricas": ["ingresos"],
        "filtros": [{"campo": "empresa", "valores": ["Zyxw"]}],
    },
    "el clima": {"alcance": "fuera_de_alcance"},
}


class MotorGrabado:
    """Devuelve planes ya conocidos: estas pruebas miran la API, no el modelo."""

    modelo = Path("grabado.gguf")

    def planear(self, pregunta, anterior=None):
        if pregunta == "¿y en 2023?":
            return anterior.model_copy(update={"anios": [2023]}), Medicion(12.0, 30, 40, 80.0)
        if pregunta not in PLANES:
            raise MotorNoDisponible("apagado")
        return Plan.model_validate(PLANES[pregunta]), Medicion(12.0, 30, 40, 80.0)


@pytest.fixture(scope="module")
def cliente(almacen):
    @contextmanager
    def abrir():
        yield Analista(MotorGrabado(), almacen)

    with TestClient(crear_app(abrir), base_url="http://127.0.0.1") as c:
        yield c


def test_responde_con_dato_sql_y_supuestos(cliente):
    r = cliente.post("/api/preguntar", json={"pregunta": "ingresos de Quindío"}).json()
    assert r["estado"] == "ok"
    assert r["filas"] == [[577_970_961_000]]
    assert r["texto"] == [["$577,97 mil millones"]]
    assert r["sql"].startswith("SELECT SUM(ingresos)")
    assert r["supuestos"] == ["No se indicó el año: se usó 2025, el más reciente."]


def test_continua_la_pregunta_anterior(cliente):
    primera = cliente.post("/api/preguntar", json={"pregunta": "ingresos de Quindío"}).json()
    r = cliente.post("/api/preguntar", json={"pregunta": "¿y en 2023?", "anterior": primera["plan"]}).json()
    assert r["plan"] == {**primera["plan"], "anios": [2023]}
    assert "2023" in r["respuesta"]


def test_rechaza_un_plan_anterior_alterado(cliente):
    alterado = {"alcance": "consulta", "metricas": ["ingresos; DROP TABLE estados"]}
    r = cliente.post("/api/preguntar", json={"pregunta": "¿y en 2023?", "anterior": alterado})
    assert r.status_code == 422


def test_dice_no_se_en_vez_de_inventar(cliente):
    r = cliente.post("/api/preguntar", json={"pregunta": "el clima"}).json()
    assert (r["estado"], r["respuesta"], r["filas"]) == ("sin_respuesta", NO_SE, [])


def test_empresa_desconocida(cliente):
    r = cliente.post("/api/preguntar", json={"pregunta": "empresa inventada"}).json()
    assert r["respuesta"] == "No encontré ninguna empresa llamada «Zyxw»."


def test_motor_apagado_no_filtra_detalles(cliente):
    r = cliente.post("/api/preguntar", json={"pregunta": "otra cosa"})
    assert (r.status_code, r.json()["detail"]) == (503, "El modelo local no está disponible.")


def test_exporta_para_excel_en_espanol(cliente):
    r = cliente.post("/api/exportar", json=PLANES["ingresos de Quindío"])
    assert r.content.decode("utf-8-sig") == "Ingresos\r\n577970961000\r\n"


@pytest.mark.parametrize(("valor", "celda"), [("=SUM(A1)", "'=SUM(A1)"), (0.0425, "0,0425"), (None, ""), (-5, "-5")])
def test_celdas_seguras(valor, celda):
    assert _celda(valor) == celda


def test_solo_atiende_al_propio_equipo(cliente):
    assert cliente.get("/api/estado", headers={"Host": "sitio-ajeno.com"}).status_code == 400
    assert "default-src 'self'" in cliente.get("/").headers["content-security-policy"]


def test_rechaza_un_umbral_infinito(cliente):
    cuerpo = '{"alcance":"consulta","metricas":["ingresos"],"umbrales":[{"metrica":"ingresos","operador":">",'
    cuerpo += '"valor":1e999,"unidad":"pesos"}]}'
    r = cliente.post("/api/exportar", content=cuerpo, headers={"Content-Type": "application/json"})
    assert r.status_code == 422


def test_estado_y_pantalla(cliente):
    assert cliente.get("/api/estado").json()["empresas"] == 9
    assert "Analista local" in cliente.get("/").text
