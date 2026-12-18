"""OW-A6: the collector accepts only the fixed allowlist and rejects everything else."""

from __future__ import annotations

import pytest
from opswatch.config import (
    ConfigError,
    load_targets,
    parse_targets,
    validate_target_url,
)

VALID_TARGET = {
    "id": "service-a",
    "service": "service-a",
    "url": "http://service-a:8080/health",
}


def test_valid_target_is_accepted():
    targets = parse_targets({"targets": [VALID_TARGET]})
    assert targets[0].id == "service-a"
    assert targets[0].url == "http://service-a:8080/health"


@pytest.mark.parametrize(
    "url",
    [
        "http://evil.example.com/health",
        "http://169.254.169.254/latest/meta-data/",
        "http://service-a:9090/health",
        "http://service-a:8080/admin",
        "http://service-a:8080/health?target=http://example.com",
        "https://service-a:8080/health",
        "http://user:pass@service-a:8080/health",
        "http://localhost:8080/health",
        "http://service-a.evil.com:8080/health",
        "file:///etc/passwd",
        "",
    ],
)
def test_non_allowlisted_urls_are_rejected(url):
    with pytest.raises(ConfigError):
        validate_target_url(url)


def test_unknown_service_is_rejected():
    with pytest.raises(ConfigError):
        parse_targets(
            {
                "targets": [
                    {
                        "id": "x",
                        "service": "internet",
                        "url": "http://service-a:8080/health",
                    }
                ]
            }
        )


def test_service_and_url_host_must_match():
    with pytest.raises(ConfigError):
        parse_targets(
            {
                "targets": [
                    {
                        "id": "a",
                        "service": "service-b",
                        "url": "http://service-a:8080/health",
                    }
                ]
            }
        )


def test_duplicate_target_ids_are_rejected():
    with pytest.raises(ConfigError):
        parse_targets({"targets": [VALID_TARGET, VALID_TARGET]})


def test_unexpected_keys_are_rejected():
    with pytest.raises(ConfigError):
        parse_targets({"targets": [{**VALID_TARGET, "timeout": 1}]})


def test_target_limit_is_enforced():
    with pytest.raises(ConfigError):
        parse_targets({"targets": [dict(VALID_TARGET, id=f"t{i}") for i in range(9)]})


def test_repository_targets_file_is_valid():
    targets = load_targets("collector/config/targets.yaml")
    assert [target.id for target in targets] == ["service-a", "service-b"]
    assert all(target.url.endswith(":8080/health") for target in targets)
