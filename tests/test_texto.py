import pytest

from analista.texto import normalizar, reparar


@pytest.mark.parametrize(
    ("danado", "reparado"),
    [
        ("COMPA\ufffdIA DE ALIMENTOS SAS", "COMPAÑIA DE ALIMENTOS SAS"),
        ("F4111 - Construcci\ufffdn de edificios", "F4111 - Construcción de edificios"),
        ("Cr\ufffda de aves de corral", "Cría de aves de corral"),
        ("SOCIEDAD AN\ufffdNIMA", "SOCIEDAD ANÓNIMA"),
        ("SIN  DA\ufffdOS   EN ESPACIOS", "SIN DAÑOS EN ESPACIOS"),
    ],
)
def test_repara_palabras_conocidas(danado, reparado):
    assert reparar(danado) == reparado


def test_no_adivina_palabras_desconocidas():
    assert reparar("GRUPO XQ\ufffdZ SAS") == "GRUPO XQ·Z SAS"


def test_normalizar_iguala_tildes_puntuacion_y_mayusculas():
    assert normalizar("  Compañía  Eléctrica, S.A.S. ") == "COMPANIA ELECTRICA S A S"
