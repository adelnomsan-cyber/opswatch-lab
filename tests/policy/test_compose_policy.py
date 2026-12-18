"""OW-A6: infrastructure policy checks on compose.yaml, rules and dashboards."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((REPO_ROOT / "compose.yaml").read_text(encoding="utf-8"))


def test_expected_services_exist():
    assert set(COMPOSE["services"]) == {
        "service-a",
        "service-b",
        "collector",
        "prometheus",
        "alertmanager",
        "alert-receiver",
        "grafana",
        "nginx",
    }


def test_no_privileged_containers_and_no_docker_socket():
    text = (REPO_ROOT / "compose.yaml").read_text(encoding="utf-8")
    assert "privileged: true" not in text
    assert "docker.sock" not in text
    assert "/var/run/docker.sock" not in text
    for name, service in COMPOSE["services"].items():
        assert service.get("privileged") is not True, name
        assert service.get("security_opt") == ["no-new-privileges:true"], name
        assert service.get("cap_drop") == ["ALL"], name
        assert service.get("read_only") is True, name


def test_only_localhost_ports_are_published():
    published = []
    for name, service in COMPOSE["services"].items():
        for mapping in service.get("ports", []):
            published.append((name, str(mapping)))
    assert published, "at least the dashboard port is published for the operator"
    for name, mapping in published:
        assert mapping.startswith("127.0.0.1:"), f"{name} publishes {mapping} beyond localhost"


def test_collector_publishes_no_port():
    collector = COMPOSE["services"]["collector"]
    assert "ports" not in collector
    assert collector["expose"] == ["9101"]


def test_images_are_pinned():
    for name, service in COMPOSE["services"].items():
        image = service.get("image")
        if image is None:
            continue
        assert ":" in image, f"{name} image {image} has no tag"
        tag = image.rsplit(":", 1)[1]
        assert tag not in {"latest", "stable", "main"}, f"{name} uses a floating tag {tag}"


def test_probe_network_is_internal():
    """The probe plane has no route out. The UI plane is a bridge so Docker can
    publish the dashboard and inspection ports on 127.0.0.1."""
    assert COMPOSE["networks"]["monitor_net"].get("internal") is True
    assert COMPOSE["networks"]["ui_net"].get("internal") is not True
    for name in ("service-a", "service-b", "collector", "alert-receiver"):
        assert COMPOSE["services"][name]["networks"] == ["monitor_net"], name


def test_no_default_credentials_in_compose():
    text = (REPO_ROOT / "compose.yaml").read_text(encoding="utf-8")
    assert "GF_SECURITY_ADMIN_PASSWORD: ${GRAFANA_ADMIN_PASSWORD:?" in text
    assert "admin:admin" not in text
    assert "password123" not in text


def test_env_example_has_no_real_secret():
    example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "GRAFANA_ADMIN_PASSWORD=replace-me-with-a-random-value" in example


def test_prometheus_alert_rules():
    rules = yaml.safe_load((REPO_ROOT / "prometheus" / "rules" / "opswatch.rules.yml").read_text(encoding="utf-8"))
    alerts = {rule["alert"]: rule for group in rules["groups"] for rule in group["rules"] if "alert" in rule}
    assert {
        "OpsWatchTargetDown",
        "OpsWatchIncidentOpen",
        "OpsWatchCollectorDown",
    } <= set(alerts)
    assert alerts["OpsWatchTargetDown"]["expr"].strip() == "opswatch_target_up == 0"
    assert alerts["OpsWatchTargetDown"]["for"] == "30s"
    assert 'up{job="opswatch-collector"} == 0' in alerts["OpsWatchCollectorDown"]["expr"]


def test_alertmanager_routes_to_local_receiver():
    config = yaml.safe_load((REPO_ROOT / "alertmanager" / "alertmanager.yml").read_text(encoding="utf-8"))
    assert config["route"]["receiver"] == "local-receiver"
    assert "service" in config["route"]["group_by"]
    receiver = config["receivers"][0]
    assert receiver["name"] == "local-receiver"
    webhook = receiver["webhook_configs"][0]
    assert webhook["url"].startswith("http://alert-receiver:8085/")
    assert webhook["send_resolved"] is True


def test_grafana_dashboard_covers_required_panels():
    dashboard = json.loads(
        (REPO_ROOT / "grafana" / "dashboards" / "opswatch-overview.json").read_text(encoding="utf-8")
    )
    exprs = " ".join(target["expr"] for panel in dashboard["panels"] for target in panel.get("targets", []))
    for metric in (
        "opswatch_target_up",
        "opswatch_probe_duration_seconds_bucket",
        "opswatch_checks_total",
        "opswatch_incident_open",
        "opswatch_last_check_timestamp_seconds",
    ):
        assert metric in exprs, metric


def test_grafana_datasource_points_at_prometheus():
    datasource = yaml.safe_load(
        (REPO_ROOT / "grafana" / "provisioning" / "datasources" / "prometheus.yml").read_text(encoding="utf-8")
    )
    assert datasource["datasources"][0]["url"] == "http://prometheus:9090"


def test_collector_has_no_runtime_url_input():
    """SSRF guard: no environment variable can introduce a target URL."""
    config_source = (REPO_ROOT / "collector" / "opswatch" / "config.py").read_text(encoding="utf-8")
    main_source = (REPO_ROOT / "collector" / "opswatch" / "__main__.py").read_text(encoding="utf-8")
    assert "OPSWATCH_TARGETS_FILE" in main_source, "the targets file path is the only target input"
    for forbidden in ("OPSWATCH_TARGET_URL", "OPSWATCH_URL", "OPSWATCH_TARGETS="):
        assert forbidden not in config_source
        assert forbidden not in main_source
    compose_text = (REPO_ROOT / "compose.yaml").read_text(encoding="utf-8")
    assert "http://service-a:8080/health" not in compose_text, "targets live in one read-only file"
