"""
🥈 SILVER LAYER - streaming/bronze → streaming/silver (BATCH micro-incremental)

Lê os parquets que o `streaming_bronze.py` gravou em
`s3a://fraud-data/streaming/bronze/transactions/` e produz uma versão Silver
em `s3a://fraud-data/streaming/silver/transactions/`.

Estratégia: idempotente via overwrite particionado por tx_date.
Disparado pelo Airflow a cada 15min (DAG `medallion_streaming_micro_batch`).

Mesmas regras de transformação do `production/batch_silver_from_bronze.py`,
mudando apenas as PATHs (lê/escreve do tronco `streaming/`).
"""

import sys
sys.path.insert(0, '/jobs')

from pyspark.sql import SparkSession
from pyspark.sql.functions import (
    col, when, lit, trim, upper,
    to_timestamp, to_date, current_timestamp,
    year, month, dayofweek, hour,
    round as spark_round,
)
from config import apply_s3a_configs

BRONZE_PATH = "s3a://fraud-data/streaming/bronze/transactions"
SILVER_PATH = "s3a://fraud-data/streaming/silver/transactions"
REPARTITION_COUNT = 4


def main():
    print("=" * 70)
    print("🥈 SILVER STREAMING - BATCH MICRO-INCREMENTAL")
    print(f"   Fonte:   {BRONZE_PATH}")
    print(f"   Destino: {SILVER_PATH}")
    print("=" * 70)

    spark = apply_s3a_configs(
        SparkSession.builder
        .appName("StreamingBatch_Bronze_to_Silver")
        .config("spark.sql.adaptive.enabled", "true")
        .config("spark.sql.adaptive.coalescePartitions.enabled", "true")
    ).getOrCreate()
    spark.sparkContext.setLogLevel("WARN")

    print("\n📂 Lendo Bronze…")
    df_bronze = spark.read.parquet(BRONZE_PATH)
    total = df_bronze.count()
    print(f"✅ {total:,} registros no Bronze")

    if total == 0:
        print("⚠️  Bronze vazio — encerrando.")
        spark.stop()
        return

    print("\n🔄 Aplicando transformações Silver…")
    df_silver = (
        df_bronze
        .dropDuplicates(["transaction_id"])
        .withColumn("timestamp_dt", to_timestamp(col("timestamp")))
        .withColumn("amount", spark_round(col("amount"), 2))
        .withColumn("tx_date", to_date(col("timestamp")))
        .withColumn("tx_year", year(col("timestamp")))
        .withColumn("tx_month", month(col("timestamp")))
        .withColumn("tx_hour", hour(col("timestamp")))
        .withColumn("tx_dayofweek", dayofweek(col("timestamp")))
        .withColumn(
            "is_weekend",
            when((col("tx_dayofweek") == 1) | (col("tx_dayofweek") == 7), True).otherwise(False),
        )
        .withColumn(
            "period_of_day",
            when(col("tx_hour").between(6, 11), "MORNING")
            .when(col("tx_hour").between(12, 17), "AFTERNOON")
            .when(col("tx_hour").between(18, 22), "EVENING")
            .otherwise("NIGHT"),
        )
        .withColumn(
            "amount_range",
            when(col("amount") < 50, "MICRO")
            .when(col("amount") < 200, "SMALL")
            .when(col("amount") < 1000, "MEDIUM")
            .when(col("amount") < 5000, "LARGE")
            .otherwise("VERY_LARGE"),
        )
        .withColumn("is_high_risk_mcc", col("mcc_risk_level").isin(["high", "HIGH"]))
        .withColumn(
            "fraud_score_category",
            when(col("fraud_score") < 30, "LOW")
            .when(col("fraud_score") < 60, "MEDIUM")
            .when(col("fraud_score") < 80, "HIGH")
            .otherwise("CRITICAL"),
        )
        .withColumn("channel_upper", upper(trim(col("channel"))))
        .withColumn("type_upper", upper(trim(col("type"))))
        .withColumn(
            "card_brand_upper",
            when(col("card_brand").isNotNull(), upper(trim(col("card_brand")))).otherwise(lit(None)),
        )
        .withColumn("_silver_timestamp", current_timestamp())
    )

    silver_count = df_silver.count()
    print(f"✅ {silver_count:,} registros após dedup + enriquecimento")

    print(f"\n💾 Escrevendo em {SILVER_PATH} (overwrite particionado por tx_date)…")
    (
        df_silver.repartition(REPARTITION_COUNT)
        .write
        .mode("overwrite")
        .partitionBy("tx_date")
        .parquet(SILVER_PATH)
    )

    print("=" * 70)
    print("✅ SILVER STREAMING CONCLUÍDO")
    print(f"   Total: {silver_count:,} registros")
    print("=" * 70)
    spark.stop()


if __name__ == "__main__":
    main()
