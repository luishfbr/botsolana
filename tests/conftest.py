from collections.abc import Iterator

import pytest
import structlog


@pytest.fixture(autouse=True)
def _reset_logging() -> Iterator[None]:
    """Cada teste começa e termina com a configuração padrão do structlog."""
    structlog.reset_defaults()
    yield
    structlog.reset_defaults()
