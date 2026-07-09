"""
🏅 MEDALLION STREAMING — Micro-batch (Lambda Architecture)

⚠️ STATUS: PAUSADO POR PADRÃO (is_paused_upon_creation=True)

   Este DAG foi criado quando Silver/Gold rodavam apenas como BATCH a cada 15min.
   Hoje, Silver/Gold rodam como STREAMING contínuo (~10s latência) via:
       spark/jobs/streaming/streaming_silver.py
       spark/jobs/streaming/streaming_gold.py

   Este DAG é mantido como FALLBACK caso o streaming caia ou precise de
   recomputação de janela. Para reativá-lo, despause manualmente na UI do
   Airflow (ou via `airflow dags unpause medallion_streaming_micro_batch`).

Cron: */15 * * * * (a cada 15min, quando despausado)
Recursos: 2 cores + 2GB
"""

from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.bash import BashOperator


BATCH_CORES = 2
BATCH_MEMORY = "2g"

SPARK_SUBMIT = """
docker exec fraud_spark_master \
    /opt/spark/bin/spark-submit \
    --master spark://spark-master:7077 \
    --total-executor-cores {cores} \
    --executor-memory {memory} \
    --conf spark.sql.adaptive.enabled=true \
    --conf spark.dynamicAllocation.enabled=false \
    /jobs/streaming_batch/{script}
"""

default_args = {
    "owner": "abner",
    "retries": 1,
    "retry_delay": timedelta(minutes=2),
    "depends_on_past": False,
}


with DAG(
    dag_id="medallion_streaming_micro_batch",
    default_args=default_args,
    description="Lambda batch path — streaming bronze → silver → gold a cada 15min",
    start_date=datetime(2026, 1, 1),
    schedule_interval="*/15 * * * *",
    catchup=False,
    max_active_runs=1,
    is_paused_upon_creation=True,
    tags=["medallion", "spark", "streaming", "lambda", "micro-batch", "fallback"],
) as dag:

    silver = BashOperator(
        task_id="silver_from_streaming_bronze",
        bash_command=SPARK_SUBMIT.format(
            cores=BATCH_CORES,
            memory=BATCH_MEMORY,
            script="silver_from_streaming_bronze.py",
        ),
        execution_timeout=timedelta(minutes=12),
    )

    gold = BashOperator(
        task_id="gold_from_streaming_silver",
        bash_command=SPARK_SUBMIT.format(
            cores=BATCH_CORES,
            memory=BATCH_MEMORY,
            script="gold_from_streaming_silver.py",
        ),
        execution_timeout=timedelta(minutes=12),
    )

    silver >> gold
