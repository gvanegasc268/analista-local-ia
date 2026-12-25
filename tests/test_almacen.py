import duckdb
import pytest

from analista import almacen as modulo
from analista.almacen import Almacen, ConsultaLenta, NombreNoEncontrado
from analista.plan import Plan


def test_no_permite_escribir_ni_leer_archivos(almacen, tmp_path):
    secreto = tmp_path / "secreto.csv"
    secreto.write_text("a\n1\n")
    for sql in (
        "DROP TABLE estados",
        "UPDATE estados SET ingresos = 0",
        f"SELECT * FROM read_csv('{secreto.as_posix()}')",
        f"COPY estados TO '{(tmp_path / 'fuga.csv').as_posix()}'",
        "SET enable_external_access = true",
    ):
        with pytest.raises(duckdb.Error):
            almacen.consultar(sql)
    assert not (tmp_path / "fuga.csv").exists()


def test_corta_las_consultas_lentas(almacen, monkeypatch):
    monkeypatch.setattr(modulo, "SEGUNDOS_MAXIMOS", 0.2)
    with pytest.raises(ConsultaLenta):
        almacen.consultar("SELECT COUNT(*) FROM range(100000000) a, range(100000) b WHERE a.range % 7 = b.range % 11")


def test_busca_sin_tildes_y_prefiere_la_empresa_mas_grande(almacen):
    assert almacen.buscar_empresa("cencosud")[0][1] == "CENCOSUD COLOMBIA S.A"
    assert almacen.buscar_empresa("Avícola el Madroño")[0][0] == "800000276"
    assert almacen.buscar_empresa("830136799")[0][1] == "BIOMAX BIOCOMBUSTIBLES S.A."


def test_avisa_que_empresa_eligio_y_cuales_mas_coinciden(almacen):
    plan = Plan(alcance="consulta", metricas=["ingresos"], filtros=[{"campo": "empresa", "valores": ["Cencosud"]}])
    resuelto, avisos = almacen.resolver(plan)
    assert resuelto.filtros[0].valores == ["900155107"]
    assert "CENCOSUD COL SHOPPING" in avisos[0]


def test_empresa_inexistente(almacen):
    plan = Plan(alcance="consulta", metricas=["ingresos"], filtros=[{"campo": "empresa", "valores": ["Zyxw"]}])
    with pytest.raises(NombreNoEncontrado, match="Zyxw"):
        almacen.resolver(plan)


def test_la_ciudad_se_busca_por_nombre_y_no_por_fragmento(almacen, monkeypatch):
    nombres = ["Bogotá D. C.", "Buga", "Bugalagrande", "Cali", "California", "Calima", "Santa Rosa de Cabal"]
    monkeypatch.setattr(almacen, "consultar", lambda sql, parametros=None: [(n,) for n in nombres])
    assert almacen.buscar_ciudad("cali") == ["Cali"]
    assert almacen.buscar_ciudad("BUGA") == ["Buga"]
    assert almacen.buscar_ciudad("bogota") == ["Bogotá D. C."]
    assert almacen.buscar_ciudad("Santa Rosa") == ["Santa Rosa de Cabal"]
    assert almacen.buscar_ciudad("") == []


def test_ciudad_sin_empresas(almacen):
    plan = Plan(alcance="consulta", metricas=["ingresos"], filtros=[{"campo": "ciudad", "valores": ["Macondo"]}])
    with pytest.raises(NombreNoEncontrado, match="Macondo"):
        almacen.resolver(plan)


def test_base_ausente(tmp_path):
    with pytest.raises(FileNotFoundError, match="preparar"):
        Almacen(tmp_path / "nada.duckdb")
