"""Tests for the local Docker Compose Spark + Delta Lake cluster configuration."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess

import pytest

from processing import spark_session

REPO_ROOT = Path(__file__).resolve().parents[1]
COMPOSE_FILE = REPO_ROOT / "docker-compose.spark.yml"
DOCKERFILE = REPO_ROOT / "docker" / "spark" / "Dockerfile"
SPARK_DEFAULTS = REPO_ROOT / "docker" / "spark" / "spark-defaults.conf"
CLUSTER_SCRIPT = REPO_ROOT / "scripts" / "spark-cluster.sh"


def test_docker_spark_files_exist() -> None:
    """All Docker Compose Spark environment files must be present."""
    assert COMPOSE_FILE.is_file()
    assert DOCKERFILE.is_file()
    assert SPARK_DEFAULTS.is_file()
    assert CLUSTER_SCRIPT.is_file()
    assert os.access(CLUSTER_SCRIPT, os.X_OK), "scripts/spark-cluster.sh must be executable"


def test_compose_declares_master_worker_and_history_server() -> None:
    """docker-compose.spark.yml must define Master, Worker, History Server, ports, and healthchecks."""
    content = COMPOSE_FILE.read_text(encoding="utf-8")
    for required_token in (
        "spark-master:",
        "spark-worker-1:",
        "spark-history-server:",
        "org.apache.spark.deploy.master.Master",
        "org.apache.spark.deploy.worker.Worker",
        "org.apache.spark.deploy.history.HistoryServer",
        "7077",
        "8080",
        "8081",
        "4040",
        "18080",
        "spark-events:/opt/spark/spark-events",
        "spark-warehouse:/opt/spark/warehouse",
        "healthcheck:",
    ):
        assert required_token in content, (
            f"Missing expected entry in docker-compose.spark.yml: {required_token}"
        )


def test_spark_defaults_enables_delta_and_history_logging() -> None:
    """spark-defaults.conf must configure Delta Lake extensions and History Server event logs."""
    content = SPARK_DEFAULTS.read_text(encoding="utf-8")
    for expected in (
        "spark.master",
        "spark://spark-master:7077",
        "io.delta.sql.DeltaSparkSessionExtension",
        "org.apache.spark.sql.delta.catalog.DeltaCatalog",
        "spark.eventLog.enabled",
        "spark.eventLog.dir",
        "spark.history.fs.logDirectory",
    ):
        assert expected in content, f"Missing expected Spark default: {expected}"


def test_dockerfile_prebakes_delta_jars_and_defaults() -> None:
    """Dockerfile must install delta-spark and pre-bake Delta JARs into /opt/spark/jars."""
    content = DOCKERFILE.read_text(encoding="utf-8")
    assert "apache/spark:3.5.5" in content
    assert "delta-spark==" in content
    assert "delta-spark_2.12-" in content
    assert "delta-storage-" in content
    assert "antlr4-runtime-" in content
    assert "COPY docker/spark/spark-defaults.conf /opt/spark/conf/spark-defaults.conf" in content


def test_cluster_script_bash_syntax_and_help() -> None:
    """scripts/spark-cluster.sh must pass bash -n syntax validation and print usage on help."""
    syntax = subprocess.run(
        ["bash", "-n", str(CLUSTER_SCRIPT)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert syntax.returncode == 0, syntax.stderr

    help_run = subprocess.run(
        [str(CLUSTER_SCRIPT), "help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert help_run.returncode == 0
    for cmd in ("up", "down", "destroy", "status", "shell", "submit", "smoke", "logs"):
        assert cmd in help_run.stdout


def test_has_preinstalled_delta_jars_detection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """_has_preinstalled_delta_jars detects delta-spark JARs under SPARK_HOME/jars."""
    jars_dir = tmp_path / "jars"
    jars_dir.mkdir(parents=True)
    monkeypatch.setenv("SPARK_HOME", str(tmp_path))

    assert spark_session._has_preinstalled_delta_jars() is False

    (jars_dir / "delta-spark_2.12-3.3.3.jar").write_bytes(b"")
    assert spark_session._has_preinstalled_delta_jars() is True
