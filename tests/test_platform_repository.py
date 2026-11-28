import pytest
from core.platform.contracts import PlatformValidationError
from core.platform.repository import validate_environment_url

def test_environment_url_requires_https_and_allowlisted_host():
    assert validate_environment_url(
        "https://erp.example.test/api", ["erp.example.test"]
    ) == "https://erp.example.test/api"
    with pytest.raises(PlatformValidationError):
        validate_environment_url("http://erp.example.test", ["erp.example.test"])
    with pytest.raises(PlatformValidationError):
        validate_environment_url("https://other.example.test", ["erp.example.test"])

def test_environment_url_rejects_embedded_credentials_and_local_http_is_allowed():
    with pytest.raises(PlatformValidationError):
        validate_environment_url("https://user:password@erp.example.test", ["erp.example.test"])
    assert validate_environment_url("http://127.0.0.1:8080", ["127.0.0.1"]) == "http://127.0.0.1:8080"
