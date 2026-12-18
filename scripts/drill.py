#!/usr/bin/env python3
"""Controlled outage drill for the OpsWatch lab (acceptance tests OW-A1..OW-A5).

Stops demo service A, waits for the incident to open, checks that service B is
unaffected, restores service A, waits for the incident to close, then verifies
that a backup can be restored and still contains the same incident history.

Everything it prints is also written to the artifacts directory so the drill
output can be attached to the test report.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ["docker", "compose"]
PROMETHEUS_URL = "http://127.0.0.1:9090"
ALERTMANAGER_URL = "http://127.0.0.1:9093"


class Drill:
    def __init__(self, artifacts: Path, target: str = "service-a", peer: str = "service-b") -> None:
        self.artifacts = artifacts
        self.artifacts.mkdir(parents=True, exist_ok=True)
        self.target = target
        self.peer = peer
        self.transcript = self.artifacts / "drill.log"
        self.results: list[dict] = []

    # ------------------------------------------------------------- utilities
    def log(self, message: str) -> None:
        line = f"[{datetime.now(timezone.utc).strftime('%H:%M:%SZ')}] {message}"
        print(line, flush=True)
        with self.transcript.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    def record(self, check: str, passed: bool, detail: str = "") -> None:
        self.results.append({"check": check, "passed": passed, "detail": detail})
        self.log(f"{'PASS' if passed else 'FAIL'} {check}" + (f" :: {detail}" if detail else ""))

    def run(self, command: list[str], check: bool = True, timeout: int = 180) -> subprocess.CompletedProcess:
        completed = subprocess.run(
            command,
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if check and completed.returncode != 0:
            raise RuntimeError(
                f"command failed ({completed.returncode}): {' '.join(command)}\n"
                f"stdout: {completed.stdout[-2000:]}\nstderr: {completed.stderr[-2000:]}"
            )
        return completed

    def compose(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        return self.run([*COMPOSE, *args], check=check)

    def collector_cli(self, *args: str) -> subprocess.CompletedProcess:
        return self.compose(
            "exec",
            "-T",
            "collector",
            "python",
            "-m",
            "opswatch.cli",
            *args,
            check=False,
        )

    def incidents(self) -> list[dict]:
        completed = self.collector_cli("incidents", "--json", "--limit", "20")
        if completed.returncode != 0:
            return []
        start = completed.stdout.find("[")
        if start < 0:
            return []
        try:
            return json.loads(completed.stdout[start:])
        except json.JSONDecodeError:
            return []

    def open_incidents(self, target: str | None = None) -> list[dict]:
        rows = [row for row in self.incidents() if row["state"] == "open"]
        if target:
            return [row for row in rows if row["target_id"] == target]
        return rows

    def status_text(self) -> str:
        completed = self.collector_cli("status")
        return completed.stdout + completed.stderr

    def http_json(self, url: str) -> dict:
        with urllib.request.urlopen(url, timeout=5) as response:
            return json.loads(response.read().decode("utf-8"))

    def prometheus(self, query: str) -> list[dict]:
        payload = self.http_json(f"{PROMETHEUS_URL}/api/v1/query?query={urllib.parse.quote(query)}")
        return payload.get("data", {}).get("result", [])

    def alerts_firing(self, matcher: str) -> bool:
        """True when a series of ALERTS{<matcher>} has alertstate=firing."""
        try:
            series = self.prometheus(f"ALERTS{{{matcher}}}")
        except Exception:  # noqa: BLE001 - transient while the stack restarts
            return False
        return any(item["metric"].get("alertstate") == "firing" for item in series)

    def wait_for(self, predicate, timeout: float, interval: float = 2.0, what: str = "") -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                if predicate():
                    return True
            except Exception as exc:  # noqa: BLE001 - transient during restarts
                self.log(f"  (waiting for {what}: {type(exc).__name__})")
            time.sleep(interval)
        return False

    # ----------------------------------------------------------------- steps
    def step_baseline(self) -> None:
        self.log("== OW-A1: lab is healthy and both targets are monitored")
        healthy = self.wait_for(
            lambda: all(
                line.split()[2] == "HEALTHY"
                for line in self.status_text().splitlines()
                if line.startswith(("service-a", "service-b"))
            ),
            timeout=180,
            interval=5,
            what="both targets healthy",
        )
        status = self.status_text()
        (self.artifacts / "status-baseline.txt").write_text(status, encoding="utf-8")
        self.log(status.rstrip())
        # Prometheus needs a scrape cycle after the containers report healthy.
        self.wait_for(
            lambda: len(self.prometheus("opswatch_target_up")) == 2,
            timeout=90,
            interval=3,
            what="both targets scraped",
        )
        up = {
            item["metric"].get("service"): item["value"][1]
            for item in self.prometheus("opswatch_target_up")
        }
        self.record(
            "OW-A1 both targets report up",
            healthy and up.get("service-a") == "1" and up.get("service-b") == "1",
            json.dumps(up),
        )

    def step_outage(self) -> dict:
        self.log(f"== OW-A2: stop {self.target} and wait for the incident")
        before = len(self.open_incidents(self.target))
        self.compose("stop", self.target)
        stopped_at = time.time()

        def opened() -> bool:
            return len(self.open_incidents(self.target)) == 1

        if not self.wait_for(opened, timeout=180, interval=3, what="incident open"):
            self.record("OW-A2 incident opened", False, "no open incident after 180s")
            return {}
        elapsed = round(time.time() - stopped_at, 1)
        incident = self.open_incidents(self.target)[0]
        self.log(json.dumps(incident, indent=2))
        self.record(
            "OW-A2 exactly one incident opened for the target",
            before == 0 and incident["state"] == "open",
            f"opened_at={incident['opened_at']} failure_count={incident['failure_count']} after {elapsed}s",
        )
        self.record(
            "OW-A2 incident opened on the third consecutive failure",
            incident["failure_count"] == 3,
            f"failure_count={incident['failure_count']}",
        )
        peer_open = self.open_incidents(self.peer)
        peer_up = {item["metric"].get("service"): item["value"][1] for item in self.prometheus("opswatch_target_up")}
        self.record(
            "OW-A2 peer target unaffected",
            not peer_open and peer_up.get(self.peer) == "1",
            f"peer_open_incidents={len(peer_open)} peer_up={peer_up.get(self.peer)}",
        )
        return incident

    def step_alerts(self) -> None:
        self.log("== Alerting: Prometheus rule fires and Alertmanager delivers to the local receiver")
        fired = self.wait_for(
            lambda: self.alerts_firing('alertname="OpsWatchTargetDown"'),
            timeout=120,
            interval=3,
            what="OpsWatchTargetDown firing",
        )
        alerts = self.prometheus('ALERTS{alertname="OpsWatchTargetDown"}')
        self.record(
            "Alert OpsWatchTargetDown is firing",
            fired,
            json.dumps([a["metric"] for a in alerts]),
        )
        try:
            am_alerts = self.http_json(f"{ALERTMANAGER_URL}/api/v2/alerts")
        except (urllib.error.URLError, TimeoutError) as exc:
            am_alerts = []
            self.log(f"  alertmanager unreachable: {exc}")
        (self.artifacts / "alertmanager-alerts.json").write_text(json.dumps(am_alerts, indent=2), encoding="utf-8")
        delivered = self.wait_for(
            lambda: bool(
                self.compose(
                    "exec",
                    "-T",
                    "alert-receiver",
                    "sh",
                    "-c",
                    "test -s /data/notifications.jsonl && grep -q OpsWatchTargetDown /data/notifications.jsonl",
                    check=False,
                ).returncode
                == 0
            ),
            timeout=120,
            interval=3,
            what="webhook notification",
        )
        notifications = self.compose(
            "exec",
            "-T",
            "alert-receiver",
            "cat",
            "/data/notifications.jsonl",
            check=False,
        ).stdout
        (self.artifacts / "receiver-notifications.jsonl").write_text(notifications, encoding="utf-8")
        self.record(
            "Alertmanager delivered the notification to the local receiver",
            delivered,
            f"{len(notifications.splitlines())} notification line(s)",
        )

    def step_recovery(self) -> None:
        self.log(f"== OW-A3: restore {self.target} and wait for the incident to close")
        self.compose("start", self.target)
        started_at = time.time()

        def resolved() -> bool:
            rows = self.incidents()
            return any(row["state"] == "resolved" and row["target_id"] == self.target for row in rows)

        if not self.wait_for(resolved, timeout=240, interval=3, what="incident resolved"):
            self.record("OW-A3 incident resolved", False, "incident still open after 240s")
            return
        resolved_row = next(
            row for row in self.incidents() if row["target_id"] == self.target and row["state"] == "resolved"
        )
        self.log(json.dumps(resolved_row, indent=2))
        self.record(
            "OW-A3 incident resolved after recovery",
            resolved_row["resolved_at"] is not None and (resolved_row["duration_seconds"] or 0) > 0,
            f"duration={resolved_row['duration_seconds']}s recovery_wait={round(time.time() - started_at, 1)}s",
        )
        self.record(
            "OW-A3 no duplicate open incident for the target",
            len(self.open_incidents(self.target)) == 0,
            f"open={len(self.open_incidents(self.target))}",
        )
        status = self.status_text()
        (self.artifacts / "status-after-recovery.txt").write_text(status, encoding="utf-8")
        self.log(status.rstrip())

    def step_collector_outage(self) -> None:
        self.log("== OW-A4: stop the collector and check that absence is visible")
        self.compose("stop", "collector")

        def scrape_down() -> bool:
            try:
                return any(item["value"][1] == "0" for item in self.prometheus('up{job="opswatch-collector"}'))
            except (urllib.error.URLError, TimeoutError):
                return False

        down = self.wait_for(scrape_down, timeout=120, interval=3, what="collector scrape failing")
        self.record(
            "OW-A4 Prometheus reports the collector as down",
            down,
            "up{job=opswatch-collector} == 0",
        )
        alerting = self.wait_for(
            lambda: self.alerts_firing('alertname=~"OpsWatchCollector.*"'),
            timeout=120,
            interval=3,
            what="collector alert",
        )
        self.record(
            "OW-A4 collector absence has its own alert",
            alerting,
            "OpsWatchCollectorDown firing",
        )
        age = self.prometheus("time() - opswatch_last_check_timestamp_seconds")
        (self.artifacts / "collector-outage-age.json").write_text(json.dumps(age, indent=2), encoding="utf-8")
        self.log("  probe age while the collector is down: " + json.dumps([a["value"][1] for a in age]))
        self.compose("start", "collector")
        back = self.wait_for(
            lambda: any(item["value"][1] == "1" for item in self.prometheus('up{job="opswatch-collector"}')),
            timeout=120,
            interval=3,
            what="collector back",
        )
        self.record(
            "OW-A4 collector recovers and is scraped again",
            back,
            "up == 1 after restart",
        )

    def step_backup_restore(self) -> None:
        self.log("== OW-A5: back up the incident history and restore it")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_name = f"/data/backups/drill-{stamp}.db"
        backup = self.collector_cli("backup", "--out", backup_name)
        self.log(backup.stdout.strip() or backup.stderr.strip())
        if backup.returncode != 0:
            self.record("OW-A5 backup created", False, backup.stderr.strip()[:400])
            return
        backup_json = json.loads(backup.stdout)
        self.record(
            "OW-A5 backup created with a passing integrity check",
            backup_json.get("integrity_check") == "ok",
            f"incidents={backup_json.get('incidents')} checks={backup_json.get('check_results')}",
        )
        local_copy = self.artifacts / "opswatch-backup.db"
        self.compose("cp", f"collector:{backup_name}", str(local_copy))
        restore = self.collector_cli("restore", "--source", backup_name, "--db", "/tmp/restored.db")
        self.log(restore.stdout.strip() or restore.stderr.strip())
        if restore.returncode != 0:
            self.record("OW-A5 backup restored", False, restore.stderr.strip()[:400])
            return
        restored_json = json.loads(restore.stdout)
        verify = self.collector_cli("verify", "--db", "/tmp/restored.db")
        verified = json.loads(verify.stdout) if verify.returncode == 0 else {}
        (self.artifacts / "restore-verify.json").write_text(json.dumps(verified, indent=2), encoding="utf-8")
        self.record(
            "OW-A5 restored copy has the same incident history",
            restored_json.get("incidents") == backup_json.get("incidents")
            and restored_json.get("check_results") == backup_json.get("check_results"),
            f"backup={backup_json.get('incidents')}/{backup_json.get('check_results')} "
            f"restored={restored_json.get('incidents')}/{restored_json.get('check_results')}",
        )
        self.record(
            "OW-A5 restored database passes its own integrity check",
            verified.get("integrity_check") == "ok",
            f"integrity={verified.get('integrity_check')} incidents={verified.get('incidents')}",
        )
        timeline = self.collector_cli("incidents", "--db", "/tmp/restored.db")
        self.log("restored incident timeline:\n" + timeline.stdout.rstrip())
        (self.artifacts / "restored-incident-timeline.txt").write_text(timeline.stdout, encoding="utf-8")

    # ------------------------------------------------------------------- run
    def run_all(self) -> int:
        if self.transcript.exists():
            self.transcript.unlink()
        self.log(f"OpsWatch outage drill started (target={self.target}, peer={self.peer})")
        steps = [
            ("OW-A1", self.step_baseline),
            ("OW-A2", self.step_outage),
            ("alerts", self.step_alerts),
            ("OW-A3", self.step_recovery),
            ("OW-A4", self.step_collector_outage),
            ("OW-A5", self.step_backup_restore),
        ]
        for name, step in steps:
            try:
                step()
            except Exception as exc:  # noqa: BLE001 - record and keep going
                self.record(f"{name} step crashed", False, f"{type(exc).__name__}: {exc}")
        report = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "target": self.target,
            "peer": self.peer,
            "results": self.results,
            "passed": sum(1 for result in self.results if result["passed"]),
            "failed": sum(1 for result in self.results if not result["passed"]),
        }
        (self.artifacts / "drill-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        self.log(f"drill finished: {report['passed']} passed, {report['failed']} failed")
        return 0 if report["failed"] == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", default="artifacts", help="directory for drill output")
    parser.add_argument("--target", default="service-a")
    parser.add_argument("--peer", default="service-b")
    args = parser.parse_args()
    return Drill(Path(args.artifacts), args.target, args.peer).run_all()


if __name__ == "__main__":
    sys.exit(main())
