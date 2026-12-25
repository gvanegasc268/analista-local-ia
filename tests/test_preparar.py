import hashlib

import httpx
import pytest

from analista import cli, preparar


@pytest.fixture
def servir(monkeypatch):
    """Reemplaza la red por un contenido fijo."""

    def con(contenido: bytes | None):
        def responder(peticion):
            if contenido is None:
                raise httpx.ConnectError("sin red")
            return httpx.Response(200, content=contenido)

        cliente = httpx.Client(transport=httpx.MockTransport(responder))
        monkeypatch.setattr(preparar.httpx, "stream", lambda metodo, url, **_: cliente.stream(metodo, url))

    return con


def test_guarda_el_archivo_si_la_huella_coincide(servir, tmp_path):
    servir(b"modelo")
    destino = tmp_path / "m" / "modelo.gguf"
    preparar.descargar("https://ejemplo.test/m", destino, hashlib.sha256(b"modelo").hexdigest(), avisar=str)
    assert destino.read_bytes() == b"modelo"


def test_descarta_un_archivo_alterado(servir, tmp_path):
    servir(b"otra cosa")
    destino = tmp_path / "modelo.gguf"
    with pytest.raises(RuntimeError, match="huella"):
        preparar.descargar("https://ejemplo.test/m", destino, hashlib.sha256(b"modelo").hexdigest(), avisar=str)
    assert list(tmp_path.iterdir()) == []


def test_sin_red_explica_que_hacer(servir, tmp_path, monkeypatch, capsys):
    servir(None)
    monkeypatch.setattr(preparar, "motor", lambda: None)
    monkeypatch.setattr(preparar, "MODELO", tmp_path / "modelo.gguf")
    monkeypatch.setattr("sys.argv", ["analista", "preparar"])
    assert cli.main() == 1
    assert "Repite la orden" in capsys.readouterr().err
