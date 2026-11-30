"""Tests unitarios de app.services.normalizer.clean_text."""

import pytest

from app.services.normalizer import clean_text

pytestmark = pytest.mark.unit


# --- Casos basicos ---
def test_vacio_y_none():
    assert clean_text("") == ""
    assert clean_text(None) == ""
    assert clean_text(123) == ""  # no-string


def test_mayusculas_y_espacios():
    assert clean_text("  hola mundo  ") == "HOLA MUNDO"


def test_acentos_removidos():
    assert clean_text("José Muñoz") == "JOSE MUNOZ"
    assert clean_text("Asociación Cultural") == "ASOCIACION CULTURAL"


def test_sufijos_legales_removidos():
    # Orden de sufijos: C.V. se quita antes que "DE C.V.", por eso
    # queda "DE" suelto. LTDA no esta en la lista de sufijos (solo LTD).
    # Comportamiento actual documentado.
    assert clean_text("EMPRESA DEMO S.A. DE C.V.") == "EMPRESA DEMO DE"
    assert clean_text("OTRA EMPRESA LTDA") == "OTRA EMPRESA LTDA"
    assert clean_text("SOCIEDAD ANONIMA") == ""


def test_caracteres_especiales_eliminados_sin_espacio():
    # Regresión conocida: ':' y '.' se fusionan palabras
    # (BAC parser los reemplaza por espacio ANTES de llamar clean_text)
    assert clean_text("DE:CLAUDIA") == "DECLAUDIA"
    assert clean_text("DEP.RAPIBAC") == "DEPRAPIBAC"


def test_espacios_multiples_colapsados():
    assert clean_text("A   B    C") == "A B C"


def test_numeros_conservados():
    assert clean_text("FAC 12345") == "FAC 12345"


def test_numeros_con_digitos_en_token():
    # tokenizar descarta tokens con digitos; clean_text los conserva
    assert clean_text("PAGO 16687") == "PAGO 16687"


def test_enye_convierte_a_n():
    """Ñ -> N: 'MUÑOZ' del banco matchea con 'MUNOZ' del ERP."""
    assert clean_text("MUÑOZ") == "MUNOZ"
    assert clean_text("MUÑOZ") == clean_text("MUNOZ")


def test_mojibake_hash_convierte_a_n():
    # '#' -> Ñ (paso 2), luego Ñ -> N (paso 3): "ESP#AÑA" -> "ESPNANA"
    assert clean_text("ESP#AÑA") == "ESPNANA"
