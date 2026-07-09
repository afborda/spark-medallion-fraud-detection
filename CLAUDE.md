# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project overview

A Lambda-architecture fraud detection pipeline for Brazilian banking transactions. Two paths process the same kind of data:

- **Batch** — `fraud-generator` → MinIO `raw/batch/` → Spark Medallion (Bronze → Silver → Gold) → PostgreSQL → Metabase
- **Streaming** — `fraud-generator stream` (or ShadowTraffic) → Kafka topic `transactions` → Spark Structured Streaming → PostgreSQL → Metabase

Both paths land in the **same** PostgreSQL database (`fraud_db`) so Metabase dashboards can mix historical and real-time data. Apache Airflow (optional overlay) orchestrates the batch DAG and supervises the streaming job.

## Common commands

All `docker exec` and `docker compose` commands assume the project root as cwd. The workspace `CLAUDE.md` one level up describes other unrelated projects — only this file applies inside `spark-medallion-fraud-detection/`.

### Bring up infrastructure

```bash
docker compose up -d                                                 # core stack (no Airflow)
docker compose -f docker-compose.yml -f docker/docker-compose.airflow.yml up -d   # with Airflow on :8888
```

The `traefik-network` referenced in compose is **external** (`site_traefik-network`) — it must already exist on the host, otherwise drop the Traefik labels for local-only runs.

### Run the batch pipeline

Prefer the orchestration script over hand-rolled `spark-submit`:

```bash
./scripts/batch.sh                  # full: stop streaming → generate 5GB → medallion → restart streaming
./scripts/batch.sh generate         # only generate batch data
./scripts/batch.sh medallion        # only run Bronze→Silver→Gold→Postgres
./scripts/batch.sh clean            # wipe bronze/silver/gold in MinIO (raw is preserved)
SIZE=10GB ./scripts/batch.sh        # override default 5GB
CLEAN=1 ./scripts/batch.sh full     # clean before running
```

The four batch jobs (must run in this order):

1. `spark/jobs/production/batch_bronze_from_raw.py` — MinIO `raw/` → MinIO `bronze/`
2. `spark/jobs/production/batch_silver_from_bronze.py` — clean, dedupe, derive time/risk fields
3. `spark/jobs/production/batch_gold_from_silver.py` — apply 12 fraud rules + score 0–150
4. `spark/jobs/production/batch_postgres_from_gold.py` — load Gold parquet to PostgreSQL

### Manage the streaming job

```bash
./scripts/streaming.sh status       # cluster + streaming process status
./scripts/streaming.sh start        # spark-submit streaming_to_postgres.py with 2 cores / 4g
./scripts/streaming.sh stop         # SIGTERM with 60s graceful timeout, then SIGKILL
./scripts/streaming.sh restart
```

The streaming job is `spark/jobs/streaming/streaming_to_postgres.py` and reads from Kafka topic `transactions` (env `KAFKA_TOPIC`) at the broker `kafka:9092` (env `KAFKA_BROKER`). Other streaming jobs (`streaming_bronze.py`, `streaming_silver.py`, `streaming_gold.py`, `streaming_realtime_dashboard.py`) write to the MinIO streaming medallion path; `streaming_to_postgres.py` is the one the supervisor and `batch.sh` start/stop.

### Run a single Spark job manually

```bash
# JARs are baked into the image (Dockerfile.spark) — no need to pass --jars
docker exec fraud_spark_master /opt/spark/bin/spark-submit \
  --master spark://spark-master:7077 \
  --total-executor-cores 4 --executor-memory 4g \
  /jobs/production/batch_silver_from_bronze.py
```

The `/jobs` path inside containers is `./spark/jobs` mounted from the host. Job files import shared config via `sys.path.insert(0, '/jobs')` then `from config import apply_s3a_configs, POSTGRES_URL, ...`.

### Generate batch data only (no medallion)

```bash
SIZE=5GB FORMAT=parquet FRAUD_RATE=0.05 docker compose run --rm fraud-generator-batch
```

Writes to `minio://fraud-data/raw/batch`. The image (`brazilian-fraud-generator:latest`) is built from the empty `fraud-generator/` directory — see "Known gotcha" below.

### Common ad-hoc checks

```bash
# Cluster JSON status
curl -s http://localhost:8081/json/ | python3 -m json.tool

# Kafka offsets / messages
docker exec fraud_kafka kafka-topics --list --bootstrap-server localhost:9092
docker exec fraud_kafka kafka-run-class kafka.tools.GetOffsetShell --broker-list localhost:9092 --topic transactions
docker exec fraud_kafka kafka-console-consumer --topic transactions --bootstrap-server localhost:9092 --max-messages 5

# Diagnostic Spark jobs (read-only, useful for schema drift triage)
docker exec fraud_spark_master /opt/spark/bin/spark-submit /jobs/utils/check_schema.py
docker exec fraud_spark_master /opt/spark/bin/spark-submit /jobs/utils/check_flags.py
docker exec fraud_spark_master /opt/spark/bin/spark-submit /jobs/utils/check_gps.py
```

There are no automated tests in this repo. `spark/jobs/tests/benchmark_haversine.py` is a one-off perf script, not a test suite — there is no `pytest` runner configured.

## Architecture

### Medallion layout in MinIO (`fraud-data` bucket)

```
s3a://fraud-data/raw/batch/transactions       ← fraud-generator-batch writes here
s3a://fraud-data/bronze/batch/transactions    ← raw → typed parquet, partitioned by event_date
s3a://fraud-data/silver/batch/transactions    ← deduped, time-derived, validated
s3a://fraud-data/gold/batch/transactions      ← 12 fraud flags + fraud_score 0–150 + risk_level

s3a://fraud-data/streaming/{bronze,silver,gold}/transactions   ← streaming counterparts
s3a://fraud-data/checkpoints/...                               ← Structured Streaming checkpoints
```

`spark/jobs/config.py` is the single source of truth for paths and credentials — it reads env vars (`MINIO_*`, `POSTGRES_*`, `KAFKA_*`, `SPARK_MASTER`) and exposes `BRONZE_PATH`, `SILVER_PATH`, `GOLD_PATH`, `POSTGRES_URL`, `POSTGRES_PROPERTIES`, plus helpers `apply_s3a_configs(builder)` and `validate_env()`. **Always import from `config`** instead of duplicating S3A wiring; new Spark jobs should start with:

```python
import sys; sys.path.insert(0, '/jobs')
from config import apply_s3a_configs, ...
spark = apply_s3a_configs(SparkSession.builder.appName("...")).getOrCreate()
```

### Cluster shape

The actual `docker-compose.yml` runs **1 master + 2 workers** (each 2 cores / 5GB). The README still says "5 workers" — that is historical from the 51GB benchmark; the live infra is 2 workers and the `scripts/*.sh` are tuned for it:

- **Streaming**: `--total-executor-cores 2 --executor-memory 4g` (50% of cluster)
- **Batch**: `--total-executor-cores 4 --executor-memory 4g` (100% of cluster)

Streaming and batch coexist by partitioning *cores at submit time*, not by physical worker dedication. The `airflow/dags/medallion_pipeline.py` docstring describes an older "workers 1-2 streaming, 3-4 batch" split — that comment is stale; the DAG itself just submits with `--total-executor-cores 2`.

### Spark image is "baked"

`docker/Dockerfile.spark` bakes all needed JARs into the `spark-fraud:baked` image at build time (Hadoop AWS 3.3.4, AWS SDK 1.12.262, PostgreSQL 42.7.4, Kafka 0-10 for Spark 3.5.3, Delta 3.2.0). **Do not pass `--jars` when running inside the container** — they are already on the classpath. The `jars/` directory at the repo root is mostly leftover and only contains a single Kafka token-provider jar; the live JARs live in `/opt/spark/jars` inside the image.

The pin to **Spark 3.5.3 + Hadoop 3.3.4 + AWS SDK v1** is intentional and load-bearing: Spark 4.x uses AWS SDK v2 which has a known bug with custom HTTP endpoints (MinIO over plain HTTP). Don't bump these without testing MinIO connectivity end-to-end.

### Data sources

Two generators feed Kafka/MinIO; both produce v4-beta English-field schemas (`transaction_id`, `customer_id`, `amount`, `merchant_category`, `mcc_code`, `is_fraud`, etc — full schema in `spark/jobs/streaming/README.md` and `streaming/streaming_to_postgres.py`):

- **`fraud-generator`** — Python tool referenced by compose services `fraud-generator` (streaming to Kafka) and `fraud-generator-batch` (batch to MinIO). Image is built from `./fraud-generator/`.
- **ShadowTraffic** — Java/Clojure data generator under `shadowtraffic/`, configured via `transactions.json` / `transactions_3m.json` and a license file `shadowtraffic/license.env`. Used historically; the live streaming generator is `fraud-generator`.

### PostgreSQL schema

Loaded by Gold-stage jobs and by `streaming_to_postgres.py`:

- `transactions` — full event stream
- `fraud_alerts` — only rows scored as HIGH/CRITICAL
- `customer_summary`, `metrics_daily`, `streaming_metrics` — aggregations for Metabase

`load_to_postgres.py` (legacy) and `batch_postgres_from_gold.py` (production) both write here. The streaming side appends in micro-batches via `foreachBatch`.

### Fraud scoring

12 rules implemented in the Gold stage; combined into a 0–150 score → 4 risk tiers (BAIXO 0–29, MÉDIO 30–49, ALTO 50–74, CRÍTICO 75+). Rule weights and SQL conditions are documented in `docs/REGRAS_FRAUDE.md`. The streaming Silver/Gold path uses a slightly different rule set tuned for v4-beta fields (PIX-specific flags, MCC risk level, accumulated 24h amounts) — see `spark/jobs/streaming/README.md`.

### Spark jobs directory layout (read this before adding a new job)

```
spark/jobs/
├── config.py                 ← shared env + S3A wiring (import from here)
├── production/               ← USE THESE for batch (batch_bronze_from_raw.py, etc.)
├── streaming/                ← Structured Streaming jobs
├── utils/                    ← read-only diagnostic helpers (check_*.py)
├── experimental/             ← scratch space, not wired into scripts
├── develop/                  ← in-progress work
├── legacy/                   ← old `*_brazilian.py` and `medallion_*.py` — kept for reference, do not modify
├── tests/                    ← perf benchmarks, NOT pytest tests
└── *.py                      ← test_read_*.py, debug_schema.py — ad-hoc REPL helpers
```

The names overlap (`legacy/medallion_bronze.py` vs `production/batch_bronze_from_raw.py`); when in doubt, follow what `scripts/batch.sh` actually invokes — those four are canonical.

### Airflow (optional)

`docker/docker-compose.airflow.yml` adds Airflow on top of the core stack, sharing the same Postgres (with an `airflow` database). The Airflow image (`fraud-airflow:latest`, built from `docker/Dockerfile.airflow`) mounts the host Docker socket so DAGs run Spark via `docker exec fraud_spark_master spark-submit ...` rather than via SparkSubmitOperator.

DAGs in `airflow/dags/`:

- `medallion_pipeline.py` — daily batch at 03:00, runs the four production jobs
- `streaming_supervisor.py` / `streaming_supervisor_simple.py` — every 5 min, restarts `streaming_to_postgres` if it died
- `streaming_health_check.py` — health probe
- `discord_notifier.py` — shared module imported by other DAGs (Telegram + Discord webhooks via `TELEGRAM_*` / `DISCORD_WEBHOOK_URL` env vars)
- `hello_*.py` — learning exercises tied to `airflow/APRENDIZADO_AIRFLOW.md`; safe to ignore

## Conventions

- **Language**: Code, comments, log prints, and most docs are in **Portuguese (pt-BR)**. Keep that style when editing — don't translate to English unless asked.
- **Spark logging**: `print()` with `===` banners and emoji prefixes (🥉🥈🥇📂🔍✅⚠️❌📊). The shell scripts grep for these prefixes to surface progress, so don't drop them silently.
- **Partitioning**: `event_date` (or `tx_date` in Silver onward).
- **Format**: Parquet with snappy compression, except `raw/` which is JSONL or Parquet from the generator.
- **Idempotency**: Production jobs use `mode("overwrite")` — re-running is safe.

## Known gotchas

- The `fraud-generator/` directory is empty in this checkout — the `Dockerfile` referenced by `docker compose build fraud-generator` lives elsewhere or has been removed. If you need to rebuild the generator image, check the `brazilian-fraud-generator` image in the local Docker registry first; otherwise the streaming generator service won't come up. The `synthfin-core/` workspace (sibling repo described in the parent `CLAUDE.md`) is the upstream of this generator.
- Compose passes secrets via `${POSTGRES_PASSWORD}` etc., expecting a `.env` file at the repo root. Copy from `.env.example` before `docker compose up`. Spark jobs that don't see the env will silently fall back to `minioadmin` / `fraud_user` defaults in `config.py` — `validate_env()` warns but does not fail.
- The PostgreSQL service shares **one** Postgres instance for `fraud_db`, `metabase_db`, and `airflow`. Do not drop or restart its volume without backups.
- `docker/docker-compose.production.yml` is an aspirational config (mentions Prometheus, Grafana, MLflow, Vault) that is **not wired up** — it requires ~32GB RAM and was never deployed. Treat it as a planning artifact, not the live config.
- Several docs and READMEs (root README, `docs/REFERENCIA_RAPIDA.md`, `airflow/dags/medallion_pipeline.py` comments) still describe the historical 5-worker / 51GB benchmark. The **live infra is 2 workers**; trust `docker-compose.yml` and `scripts/*.sh` over narrative docs when they conflict.

## Reference docs

`docs/INDEX.md` is the curated entry point — 12 markdown files covering architecture, fraud rules, Kafka deep-dive, Metabase setup, known errors, and roadmap. Start there for any deep dive.
