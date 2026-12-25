from analista import base

BIOMAX = "830136799"
DS_SERVICIOS = "900959736"


def ingresos(almacen, nit, anio):
    return almacen.consultar("SELECT ingresos FROM estados WHERE nit = ? AND anio = ?", [nit, anio])[0][0]


def test_una_fila_por_empresa_y_anio_aunque_la_fuente_repita(almacen, muestra):
    repetidas = [r for r in muestra if (r["columna"], r["anio"], r["nit"]) == ("ingresos", "2022", BIOMAX)]
    assert len(repetidas) == 4
    assert almacen.consultar("SELECT COUNT(*) FROM estados WHERE nit = ? AND anio = 2022", [BIOMAX]) == [(1,)]


def test_descarta_el_consolidado_aunque_sea_el_ultimo_radicado(almacen):
    # Separado: 3.048.131.389 miles. Consolidado, radicado después: 3.353.924.390 miles.
    assert ingresos(almacen, BIOMAX, 2022) == 3_048_131_389_000


def test_los_valores_quedan_en_pesos(almacen):
    assert ingresos(almacen, BIOMAX, 2023) == 3_722_023_435_000


def test_corrige_el_estado_radicado_en_pesos(almacen):
    # Radicó 47.038.341.816 como si fueran miles; el reporte siguiente confirma que eran pesos.
    assert ingresos(almacen, DS_SERVICIOS, 2023) == 47_038_341_816
    assert ingresos(almacen, DS_SERVICIOS, 2024) == 49_582_193_000


def test_registra_cada_correccion(almacen):
    assert almacen.consultar("SELECT anio, estado FROM correcciones WHERE nit = ? ORDER BY ALL", [DS_SERVICIOS]) == [
        (2023, "balance"),
        (2023, "resultado"),
    ]


def test_un_crecimiento_normal_no_se_toca():
    filas = {
        2024: {"1": {"activos": 10_000, "ingresos": 5_000}},
        2025: {"1": {"activos": 90_000, "ingresos": 40_000, "activos_previo": 10_000, "ingresos_previo": 5_000}},
    }
    assert base.corregir_unidades(filas) == []
    assert filas[2025]["1"]["activos"] == 90_000


def test_repara_nombres_ciudades_y_sectores(almacen):
    consulta = "SELECT razon_social, ciudad, departamento, sector, actividad FROM empresas WHERE nit = ?"
    assert almacen.consultar(consulta, ["800000276"]) == [
        ("AVICOLA EL MADROÑO SA", "Bucaramanga", "Santander", "Agropecuario", "A0145 - Cría de aves de corral")
    ]


def test_nombre_de_la_ciudad():
    assert base._ciudad("SANTA-MARTA-MAGDALENA") == "Santa Marta"
    assert base._ciudad("SANTA-ROSA-DE-CABAL-RISARALDA") == "Santa Rosa de Cabal"
    assert base._ciudad("LA-CALERA-CUNDINAMARCA") == "La Calera"
    assert base._ciudad("BOGOTA D.C.") == "Bogotá D. C."


def test_los_controles_de_calidad_pasan(ruta_base):
    controles = base.verificar(ruta_base)
    assert controles.pop("Estados en pesos que se pasaron a miles") >= 2
    assert set(controles.values()) == {0}


def test_los_controles_detectan_un_balance_descuadrado(ruta_base, tmp_path):
    import shutil

    import duckdb

    copia = tmp_path / "copia.duckdb"
    shutil.copy(ruta_base, copia)
    with duckdb.connect(str(copia)) as con:
        con.execute("UPDATE estados SET pasivos = pasivos * 2 WHERE nit = ? AND anio = 2025", [BIOMAX])
    assert base.verificar(copia)["Activo distinto de pasivo más patrimonio (más de 0,1 %)"] == 1
