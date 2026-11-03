import io
import json
import logging

import pytest
from pydantic import SecretStr

from botsolana.core.logging import REDACTED, configure_logging, get_logger


def test_logs_are_json_with_service_and_redaction(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(service="test", cache=False)
    get_logger("t").info(
        "decision",
        mint="So11111111111111111111111111111111111111112",
        db_password="nope",  # noqa: S106 - valor falso para testar a redação
        api_key="nope",
        nested={"telegram_token": "nope", "ok": 1},
        wrapped=SecretStr("nope"),
        token_amount="1000",  # noqa: S106 - quantidade do ativo, não credencial
    )
    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert line["msg"] == "decision"
    assert line["service"] == "test"
    assert line["level"] == "info"
    assert line["ts"].endswith("Z")
    assert line["db_password"] == REDACTED
    assert line["api_key"] == REDACTED
    assert line["wrapped"] == REDACTED
    assert line["nested"] == {"telegram_token": REDACTED, "ok": 1}
    assert "nope" not in json.dumps(line)
    assert line["token_amount"] == "1000"  # noqa: S105 - "token" do domínio não é credencial


def test_invalid_level() -> None:
    with pytest.raises(ValueError, match="nível"):
        configure_logging(service="test", level="LOUD")


def test_http_client_request_logs_are_silenced(capsys: pytest.CaptureFixture[str]) -> None:
    # O httpx registra a URL completa, que pode conter chave de API (Helius).
    configure_logging(service="test", level="DEBUG", cache=False)
    logging.getLogger("httpx").info("HTTP Request: POST https://x.test/?api-key=secret")
    logging.getLogger("httpcore").debug("send_request_headers secret")
    assert "secret" not in capsys.readouterr().out


def test_logs_can_go_to_another_stream(capsys: pytest.CaptureFixture[str]) -> None:
    out = io.StringIO()
    configure_logging(service="lab", cache=False, stream=out)
    get_logger("t").info("lab_buy", mint="x")
    assert json.loads(out.getvalue().strip())["msg"] == "lab_buy"
    assert capsys.readouterr().out == ""
