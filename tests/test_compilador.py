import pytest

from analista.compilador import PlanFueraDeAlcance, compilar
from analista.plan import Plan
from analista.servicio import ejecutar


def plan(*metricas, **campos) -> Plan:
    return Plan(alcance="consulta", metricas=list(metricas), **campos)


def filtro(campo, *valores, excluir=False):
    return {"campo": campo, "valores": list(valores), "excluir": excluir}


def filas(almacen, p):
    return ejecutar(almacen, p)[1]


def test_sin_anio_usa_el_mas_reciente_y_lo_dice():
    consulta = compilar(plan("ingresos"))
    assert "anio IN (2025)" in consulta.sql
    assert any("2025" in s for s in consulta.supuestos)


def test_total_igual_a_la_suma_de_la_fuente(almacen, muestra):
    # Ninguna empresa de la muestra radicó consolidado ni duplicado en 2025.
    esperado = sum(int(r["valor"]) for r in muestra if (r["columna"], r["anio"]) == ("ingresos", "2025")) * 1000
    assert filas(almacen, plan("ingresos", anios=[2025])) == [(esperado,)]


def test_varios_anios_nunca_se_suman(almacen):
    resultado = filas(almacen, plan("activos", anios=[2024, 2025]))
    assert [f[0] for f in resultado] == [2024, 2025]


def test_ranking_con_limite(almacen):
    p = plan("ingresos", agrupar_por=["empresa"], anios=[2025], limite=2, orden={"metrica": "ingresos"})
    assert [f[0] for f in filas(almacen, p)] == ["BIOMAX BIOCOMBUSTIBLES S.A.", "CENCOSUD COLOMBIA S.A"]


def test_la_razon_es_cociente_de_sumas_y_no_promedio(almacen):
    margen = filas(almacen, plan("margen_neto", filtros=[filtro("sector", "Agropecuario")], anios=[2025]))[0][0]
    assert margen == pytest.approx((25_053_843 + 187_129_567) / (749_399_235 + 1_563_035_825))


def test_variacion_solo_con_empresas_en_los_dos_anios(almacen):
    # Grandelca no reportó 2025: no puede contar como caída.
    industria = [filtro("sector", "Industria manufacturera")]
    antes, despues, cambio = filas(almacen, plan("ingresos", filtros=industria, anios=[2025], variacion=True))[0]
    assert (antes, despues) == (601_496_121_000, 577_970_961_000)
    assert cambio == pytest.approx(577_970_961 / 601_496_121 - 1)


def test_variacion_de_un_porcentaje_va_en_puntos(almacen):
    p = plan("endeudamiento", filtros=[filtro("empresa", "Don Pollo")], anios=[2025], variacion=True)
    antes, despues, cambio = filas(almacen, p)[0]
    assert cambio == pytest.approx(despues - antes)


def test_variacion_desde_el_primer_anio_no_existe():
    with pytest.raises(PlanFueraDeAlcance, match="2021"):
        compilar(plan("ingresos", anios=[2021], variacion=True))


def test_contar_empresas_aplica_el_umbral_a_cada_una(almacen):
    umbral = [{"metrica": "ingresos", "operador": ">", "valor": 1, "unidad": "billones"}]
    assert filas(almacen, plan("numero_empresas", anios=[2025], umbrales=umbral)) == [(4,)]


def test_umbral_sobre_el_grupo(almacen):
    umbral = [{"metrica": "ingresos", "operador": ">", "valor": 700, "unidad": "miles_de_millones"}]
    p = plan("ingresos", agrupar_por=["departamento"], anios=[2025], umbrales=umbral)
    assert [f[0] for f in filas(almacen, p)] == ["Bogotá D. C.", "Valle del Cauca", "Santander"]


def test_excluir(almacen):
    p = plan("numero_empresas", filtros=[filtro("departamento", "Bogotá D. C.", excluir=True)], anios=[2025])
    assert filas(almacen, p) == [(3,)]


def test_los_valores_van_como_parametros():
    consulta = compilar(plan("ingresos", filtros=[filtro("actividad", "x' OR 1=1 --")]))
    assert "OR 1=1" not in consulta.sql
    assert consulta.parametros == ["%X OR 1 1%"]


def test_empresas_con_el_mismo_nombre_no_se_mezclan():
    assert "GROUP BY nit" in compilar(plan("ingresos", agrupar_por=["empresa"])).sql


def test_avisa_cuando_el_tope_corta_el_resultado(almacen, monkeypatch):
    p = plan("ingresos", agrupar_por=["empresa"], anios=[2025])
    assert not any("Hay más" in s for s in ejecutar(almacen, p)[2]["supuestos"])
    monkeypatch.setattr("analista.compilador.LIMITE_POR_DEFECTO", 3)
    assert "Hay más resultados: se muestran los primeros 3." in ejecutar(almacen, p)[2]["supuestos"]


def test_un_grupo_por_anio_no_se_corta(almacen):
    assert compilar(plan("ingresos", agrupar_por=["sector", "anio"])).tope >= 21 * 5


def test_umbral_en_la_variacion_de_un_total(almacen):
    umbral = [{"metrica": "ingresos", "operador": ">", "valor": 1000, "unidad": "billones"}]
    assert filas(almacen, plan("ingresos", anios=[2025], variacion=True, umbrales=umbral)) == []
