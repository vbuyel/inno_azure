"""Local SparkSession factory with Delta Lake support and Java 17/21 auto-detection."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys

from delta import configure_spark_with_delta_pip
from pyspark.sql import SparkSession

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_IVY_DIR = PROJECT_ROOT / ".spark_ivy"
DEFAULT_WAREHOUSE_DIR = PROJECT_ROOT / ".spark_warehouse"


def _java_major_version(java_home: Path) -> int | None:
    """Return the major Java version for a candidate JAVA_HOME, or None if invalid."""
    java_bin = java_home / "bin" / "java"
    if not java_bin.exists():
        return None
    try:
        proc = subprocess.run(
            [str(java_bin), "-version"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None

    output = f"{proc.stdout}\n{proc.stderr}"
    for line in output.splitlines():
        if "version" in line:
            parts = line.split('"')
            if len(parts) >= 2:
                raw_ver = parts[1]
                major_str = raw_ver.split(".")[0]
                if major_str == "1" and "." in raw_ver:
                    major_str = raw_ver.split(".")[1]
                if major_str.isdigit():
                    return int(major_str)
    return None


def resolve_java_home() -> str:
    """Locate Java 17 (preferred) or Java 21, export JAVA_HOME/PATH, and return JAVA_HOME."""
    candidates: list[Path] = []
    env_java_home = os.environ.get("JAVA_HOME")
    if env_java_home:
        candidates.append(Path(env_java_home))

    candidates.extend(
        [
            Path("/opt/java/openjdk"),
            Path("/usr/lib/jvm/java-17-openjdk-arm64"),
            Path("/usr/lib/jvm/java-17-openjdk-amd64"),
            Path("/usr/lib/jvm/java-21-openjdk-arm64"),
            Path("/usr/lib/jvm/java-21-openjdk-amd64"),
            Path("/opt/homebrew/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home"),
            Path("/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home"),
            Path("/usr/local/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home"),
            Path("/usr/local/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home"),
        ]
    )

    for version in ("17", "21"):
        try:
            proc = subprocess.run(
                ["/usr/libexec/java_home", "-v", version],
                capture_output=True,
                text=True,
                check=False,
                timeout=5,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                candidates.append(Path(proc.stdout.strip()))
        except (OSError, subprocess.SubprocessError):
            pass

    for candidate in candidates:
        major = _java_major_version(candidate)
        if major in (17, 21):
            resolved = str(candidate.resolve())
            os.environ["JAVA_HOME"] = resolved
            bin_dir = str(Path(resolved) / "bin")
            current_path = os.environ.get("PATH", "")
            if bin_dir not in current_path.split(os.pathsep):
                os.environ["PATH"] = (
                    f"{bin_dir}{os.pathsep}{current_path}" if current_path else bin_dir
                )
            return resolved

    raise RuntimeError(
        "Java 17 or 21 is required for local PySpark + Delta Lake execution, "
        "but no compatible JDK was found."
    )


def _cached_delta_jars(ivy_dir: Path) -> list[Path]:
    """Return cached JARs under ivy_dir/jars if delta-spark JAR is present."""
    jars_dir = ivy_dir / "jars"
    if not jars_dir.is_dir():
        return []
    jars = sorted(jars_dir.glob("*.jar"))
    if any("delta-spark" in jar.name for jar in jars):
        return jars
    return []


def _has_preinstalled_delta_jars() -> bool:
    """Return True if Spark's own jars directory already includes delta-spark."""
    spark_home = os.environ.get("SPARK_HOME")
    if not spark_home:
        return False
    jars_dir = Path(spark_home) / "jars"
    if not jars_dir.is_dir():
        return False
    return any("delta-spark" in jar.name for jar in jars_dir.glob("*.jar"))


def create_spark_session(
    app_name: str = "inno_azure_local_spark",
    master: str | None = None,
    warehouse_dir: Path | None = None,
    event_log_dir: Path | None = None,
    ui_port: int = 4040,
    shuffle_partitions: int = 8,
    extra_configs: dict[str, str] | None = None,
) -> SparkSession:
    """Build or retrieve a SparkSession configured with Delta Lake and Spark UI.

    Respects SPARK_MASTER, SPARK_WAREHOUSE_DIR, SPARK_EVENT_LOG_DIR, and
    SPARK_DRIVER_HOST when running against the local Docker Compose Spark cluster,
    while defaulting to ``local[*]`` for standalone local execution.
    """
    resolve_java_home()

    os.environ["PYSPARK_PYTHON"] = sys.executable
    os.environ["PYSPARK_DRIVER_PYTHON"] = sys.executable

    resolved_master = master or os.environ.get("SPARK_MASTER") or "local[*]"
    is_local_master = resolved_master.startswith("local")

    ivy_dir = DEFAULT_IVY_DIR
    ivy_dir.mkdir(parents=True, exist_ok=True)

    env_warehouse = os.environ.get("SPARK_WAREHOUSE_DIR")
    resolved_warehouse = (
        warehouse_dir or (Path(env_warehouse) if env_warehouse else DEFAULT_WAREHOUSE_DIR)
    ).resolve()
    resolved_warehouse.mkdir(parents=True, exist_ok=True)

    env_event_log = os.environ.get("SPARK_EVENT_LOG_DIR")
    resolved_event_log_input = event_log_dir or (Path(env_event_log) if env_event_log else None)

    builder = (
        SparkSession.builder.appName(app_name)
        .master(resolved_master)
        .config("spark.ui.enabled", "true")
        .config("spark.ui.port", str(ui_port))
        .config("spark.sql.shuffle.partitions", str(shuffle_partitions))
        .config("spark.sql.warehouse.dir", resolved_warehouse.as_uri())
        .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
        .config(
            "spark.sql.catalog.spark_catalog",
            "org.apache.spark.sql.delta.catalog.DeltaCatalog",
        )
        .config("spark.jars.ivy", str(ivy_dir))
    )

    if is_local_master:
        builder = builder.config("spark.driver.host", "127.0.0.1").config(
            "spark.driver.bindAddress", "127.0.0.1"
        )
    elif os.environ.get("SPARK_DRIVER_HOST"):
        builder = builder.config("spark.driver.host", os.environ["SPARK_DRIVER_HOST"])

    if resolved_event_log_input is not None:
        resolved_event_log = resolved_event_log_input.resolve()
        resolved_event_log.mkdir(parents=True, exist_ok=True)
        builder = builder.config("spark.eventLog.enabled", "true").config(
            "spark.eventLog.dir", resolved_event_log.as_uri()
        )

    if extra_configs:
        for key, value in extra_configs.items():
            builder = builder.config(key, value)

    if _has_preinstalled_delta_jars():
        spark = builder.getOrCreate()
    else:
        cached_jars = _cached_delta_jars(ivy_dir)
        if cached_jars:
            builder = builder.config(
                "spark.jars", ",".join(str(jar.resolve()) for jar in cached_jars)
            )
            spark = builder.getOrCreate()
        else:
            spark = configure_spark_with_delta_pip(builder).getOrCreate()

    spark.sparkContext.setLogLevel("WARN")
    return spark


@contextmanager
def spark_conf_override(
    spark: SparkSession,
    overrides: dict[str, str],
) -> Iterator[None]:
    """Temporarily override Spark SQL runtime configurations and restore afterward."""
    sentinel = object()
    previous: dict[str, object] = {}
    for key, value in overrides.items():
        try:
            previous[key] = spark.conf.get(key)
        except Exception:
            previous[key] = sentinel
        spark.conf.set(key, value)

    try:
        yield
    finally:
        for key, prev_value in previous.items():
            if prev_value is sentinel:
                try:
                    spark.conf.unset(key)
                except Exception:
                    pass
            else:
                spark.conf.set(key, str(prev_value))
