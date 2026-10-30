import pytest

from botsolana.core.solana import b58encode, validate_address, validate_signature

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


def test_b58encode_matches_known_addresses() -> None:
    assert b58encode(bytes(32)) == "1" * 32  # chave padrão (System Program)
    raw = bytes.fromhex("069b8857feab8184fb687f634618c035dac439dc1aeb3b5598a0f00000000001")
    assert b58encode(raw) == VALID_MINT
