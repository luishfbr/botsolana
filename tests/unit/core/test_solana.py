import pytest

from botsolana.core.solana import validate_address, validate_signature

VALID_MINT = "So11111111111111111111111111111111111111112"


def test_valid_address() -> None:
    assert validate_address(VALID_MINT) == VALID_MINT


@pytest.mark.parametrize(
    "value",
    [
        "",
        "short",
        "So1111111111111111111111111111111111111111O",  # 'O' não existe em base58
        "0" * 44,  # '0' não existe em base58
        "1" * 45,
        "'; DROP TABLE tokens; --",
    ],
)
def test_invalid_address(value: str) -> None:
    with pytest.raises(ValueError, match="inválido"):
        validate_address(value)


def test_signature_length() -> None:
    assert validate_signature("5" * 88)
    with pytest.raises(ValueError, match="inválida"):
        validate_signature("5" * 20)
