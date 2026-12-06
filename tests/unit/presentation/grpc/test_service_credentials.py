import pytest

from src.domain.security.errors import (
    UnauthenticatedError,
)
from src.presentation.grpc.interceptors.context import (
    extract_service_token,
)


def test_extract_service_token():
    """Извлекает единственный Bearer Token."""
    token = extract_service_token(
        (
            (
                "authorization",
                "Bearer test-token",
            ),
        )
    )

    assert token == "test-token"


@pytest.mark.parametrize(
    "metadata",
    [
        (),
        None,
        (("authorization", ""),),
        (("authorization", "Bearer"),),
        (("authorization", "Bearer "),),
        (("authorization", "Bearer  token"),),
        (("authorization", "Basic token"),),
        (("authorization", "Bearer token extra"),),
        (("authorization", b"Bearer token"),),
        (
            ("authorization", "Bearer token-01"),
            ("authorization", "Bearer token-02"),
        ),
    ],
)
def test_invalid_service_credentials(metadata):
    """Отклоняет отсутствующие и неоднозначные credentials."""
    with pytest.raises(UnauthenticatedError):
        extract_service_token(metadata)
