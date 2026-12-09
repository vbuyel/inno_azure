#!/usr/bin/env bash
# Manage the local Docker Compose Spark + Delta Lake cluster (Master, Worker, History Server).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
COMPOSE_FILE="${REPO_ROOT}/docker-compose.spark.yml"

compose() {
    if docker compose version >/dev/null 2>&1; then
        docker compose -f "${COMPOSE_FILE}" "$@"
    elif command -v docker-compose >/dev/null 2>&1; then
        docker-compose -f "${COMPOSE_FILE}" "$@"
    else
        echo "Error: neither 'docker compose' nor 'docker-compose' is available." >&2
        exit 1
    fi
}

print_urls() {
    echo "Local Spark Cluster UIs:"
    echo "  Spark Master UI:  http://localhost:${SPARK_MASTER_UI_PORT:-8080}"
    echo "  Spark Worker UI:  http://localhost:${SPARK_WORKER_UI_PORT:-8081}"
    echo "  Spark App UI:     http://localhost:${SPARK_APP_UI_PORT:-4040} (while a job is running)"
    echo "  History Server:   http://localhost:${SPARK_HISTORY_UI_PORT:-18080}"
    echo "  Master RPC URL:   spark://spark-master:7077 (host: spark://localhost:${SPARK_MASTER_PORT:-7077})"
}

usage() {
    cat <<'EOF'
Usage: ./scripts/spark-cluster.sh <command> [args...]

Commands:
  up                 Build image (if needed) and start Master, Worker, and History Server
  down               Stop and remove cluster containers (keeps named volumes)
  destroy            Stop containers and remove named volumes (spark-events, spark-warehouse)
  status             Show container status and live Spark Master cluster info
  shell              Start an interactive PySpark shell connected to spark://spark-master:7077
  submit <args...>   Run spark-submit inside spark-master against spark://spark-master:7077
  smoke              Run a Delta Lake read/write smoke test on the cluster
  logs [service]     Tail logs for all services or a specific service
EOF
}

cmd="${1:-help}"
shift || true

case "${cmd}" in
    up)
        compose up -d --build --wait
        print_urls
        ;;
    down)
        compose down
        ;;
    destroy)
        compose down -v
        ;;
    status)
        compose ps
        echo ""
        print_urls
        ;;
    shell)
        compose exec -it spark-master /opt/spark/bin/pyspark --master spark://spark-master:7077
        ;;
    submit)
        if [[ $# -eq 0 ]]; then
            echo "Error: provide a script path or spark-submit arguments." >&2
            exit 1
        fi
        compose exec -T spark-master /opt/spark/bin/spark-submit --master spark://spark-master:7077 "$@"
        ;;
    smoke)
        compose exec -T spark-master python3 -c "
from delta.tables import DeltaTable
from processing.spark_session import create_spark_session

spark = create_spark_session(app_name='inno_azure_cluster_smoke')
print('Spark version:', spark.version)
print('Master:', spark.sparkContext.master)
path = '/opt/spark/warehouse/cluster_smoke_delta'
df = spark.createDataFrame([(1, 'master_ok'), (2, 'delta_ok')], ['id', 'status'])
df.write.format('delta').mode('overwrite').save(path)
assert DeltaTable.isDeltaTable(spark, path)
count = spark.read.format('delta').load(path).count()
print('Delta smoke row count:', count)
assert count == 2
spark.stop()
print('Cluster smoke test PASSED')
"
        ;;
    logs)
        compose logs -f "$@"
        ;;
    help|-h|--help)
        usage
        ;;
    *)
        echo "Unknown command: ${cmd}" >&2
        usage >&2
        exit 1
        ;;
esac
