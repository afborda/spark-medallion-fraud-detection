"""
🥇 GOLD LAYER - streaming/silver → streaming/gold (BATCH micro-incremental)

Lê o Silver gerado por `silver_from_streaming_bronze.py` e produz as 5 tabelas
Gold em `s3a://fraud-data/streaming/gold/`:

1. fraud_detection     — todas as transações com risk_points + risk_level
2. fraud_alerts        — apenas as que requerem investigação (HIGH/CRITICAL/is_fraud)
3. fraud_metrics       — métricas agregadas por (tx_year, tx_month)
4. metrics_by_type     — métricas por tipo (PIX, CREDIT_CARD, …)
5. metrics_by_channel  — métricas por canal (APP, WEB, ATM, …)

Estratégia: idempotente via overwrite. Disparado pelo Airflow a cada 15min
(DAG `medallion_streaming_micro_batch`), logo após o Silver.

Mesmas regras do `production/batch_gold_from_silver.py`, só mudando os PATHs
para o tronco `streaming/`.
"""

import sys
sys.path.insert(0, '/jobs')

from pyspark.sql import SparkSession
from pyspark.sql.functions import (
    col, when, lit, count, sum as spark_sum, avg,
    current_timestamp, round as spark_round, countDistinct,
)
from config import apply_s3a_configs

SILVER_PATH = "s3a://fraud-data/streaming/silver/transactions"
GOLD_PATH = "s3a://fraud-data/streaming/gold"
REPARTITION_COUNT = 4


def main():
    print("=" * 70)
    print("🥇 GOLD STREAMING - BATCH MICRO-INCREMENTAL")
    print(f"   Fonte:   {SILVER_PATH}")
    print(f"   Destino: {GOLD_PATH}/")
    print("=" * 70)

    spark = apply_s3a_configs(
        SparkSession.builder
        .appName("StreamingBatch_Silver_to_Gold")
        .config("spark.sql.adaptive.enabled", "true")
        .config("spark.sql.adaptive.coalescePartitions.enabled", "true")
    ).getOrCreate()
    spark.sparkContext.setLogLevel("WARN")

    print("\n📂 Lendo Silver…")
    df_silver = spark.read.parquet(SILVER_PATH)
    total = df_silver.count()
    print(f"✅ {total:,} registros no Silver")

    if total == 0:
        print("⚠️  Silver vazio — encerrando.")
        spark.stop()
        return

    # =========================================================================
    # 1. FRAUD DETECTION — risk_points + risk_level
    # =========================================================================
    print("\n" + "=" * 50)
    print("🚨 Criando FRAUD_DETECTION…")
    print("=" * 50)

    df_fd = (
        df_silver
        .withColumn(
            "risk_points",
            when(col("unusual_time"), 15).otherwise(0)
            + when(col("new_beneficiary"), 10).otherwise(0)
            + when(col("is_high_risk_mcc"), 20).otherwise(0)
            + when(col("amount") > 5000, 15).otherwise(0)
            + when(col("amount") > 10000, 15).otherwise(0)
            + when(col("type") == "PIX", 5).otherwise(0)
            + when(col("auth_3ds") == False, 10).otherwise(0)  # noqa: E712
            + when(col("cvv_validated") == False, 10).otherwise(0)  # noqa: E712
            + when(col("period_of_day") == "NIGHT", 10).otherwise(0)
            + when(col("fraud_score") > 70, 20).otherwise(
                when(col("fraud_score") > 50, 10).otherwise(0)
            )
            + when(col("distance_from_last_txn_km") > 500, 20).otherwise(
                when(col("distance_from_last_txn_km") > 100, 10).otherwise(0)
            )
            + when(col("transactions_last_24h") > 20, 15).otherwise(
                when(col("transactions_last_24h") > 10, 8).otherwise(0)
            )
            + when(col("accumulated_amount_24h") > 50000, 20).otherwise(
                when(col("accumulated_amount_24h") > 20000, 10).otherwise(0)
            )
            + when(col("card_entry") == "MANUAL", 15).otherwise(0),
        )
        .withColumn(
            "risk_level",
            when(col("risk_points") >= 50, "CRITICAL")
            .when(col("risk_points") >= 30, "HIGH")
            .when(col("risk_points") >= 15, "MEDIUM")
            .otherwise("LOW"),
        )
        .withColumn(
            "requires_review",
            (col("risk_level").isin(["CRITICAL", "HIGH"])) | (col("is_fraud") == True),  # noqa: E712
        )
        .withColumn("_gold_timestamp", current_timestamp())
    )

    fraud_count = df_fd.count()
    print(f"✅ {fraud_count:,} transações analisadas")
    print("\n📊 Distribuição por nível de risco:")
    df_fd.groupBy("risk_level").count().orderBy("count", ascending=False).show()

    (
        df_fd.repartition(REPARTITION_COUNT)
        .write.mode("overwrite")
        .partitionBy("risk_level")
        .parquet(f"{GOLD_PATH}/fraud_detection")
    )
    print(f"💾 {GOLD_PATH}/fraud_detection")

    # =========================================================================
    # 2. FRAUD ALERTS — só HIGH/CRITICAL/is_fraud
    # =========================================================================
    print("\n" + "=" * 50)
    print("⚠️  Criando FRAUD_ALERTS…")
    print("=" * 50)

    df_alerts = (
        df_fd.filter(col("requires_review") == True)  # noqa: E712
        .select(
            "transaction_id", "customer_id", "timestamp_dt", "type", "amount",
            "merchant_name", "merchant_category",
            "risk_points", "risk_level",
            "fraud_score", "is_fraud", "fraud_type", "status",
            "distance_from_last_txn_km", "transactions_last_24h", "accumulated_amount_24h",
            when(col("unusual_time"), "UNUSUAL_TIME").alias("flag_time"),
            when(col("new_beneficiary"), "NEW_BENEFICIARY").alias("flag_beneficiary"),
            when(col("is_high_risk_mcc"), "HIGH_RISK_MCC").alias("flag_mcc"),
            when(col("distance_from_last_txn_km") > 100, "LOCATION_JUMP").alias("flag_location"),
            lit("PENDING").alias("investigation_status"),
            lit("").cast("string").alias("analyst_id"),
            lit("").cast("string").alias("investigation_notes"),
            current_timestamp().alias("created_at"),
        )
    )
    alert_count = df_alerts.count()
    print(f"✅ {alert_count:,} alertas")

    df_alerts.repartition(REPARTITION_COUNT).write.mode("overwrite").parquet(
        f"{GOLD_PATH}/fraud_alerts"
    )
    print(f"💾 {GOLD_PATH}/fraud_alerts")

    # =========================================================================
    # 3. FRAUD METRICS — agregação por (tx_year, tx_month)
    # =========================================================================
    print("\n" + "=" * 50)
    print("📈 Criando FRAUD_METRICS…")
    print("=" * 50)

    df_metrics = (
        df_fd.groupBy("tx_year", "tx_month")
        .agg(
            count("*").alias("total_transactions"),
            spark_round(spark_sum("amount"), 2).alias("total_volume"),
            spark_round(avg("amount"), 2).alias("avg_transaction_value"),
            spark_sum(when(col("is_fraud"), 1).otherwise(0)).alias("fraud_count"),
            spark_sum(when(col("is_fraud"), col("amount")).otherwise(0)).alias("fraud_volume"),
            spark_sum(when(col("risk_level") == "CRITICAL", 1).otherwise(0)).alias("critical_count"),
            spark_sum(when(col("risk_level") == "HIGH", 1).otherwise(0)).alias("high_count"),
            spark_sum(when(col("risk_level") == "MEDIUM", 1).otherwise(0)).alias("medium_count"),
            spark_sum(when(col("risk_level") == "LOW", 1).otherwise(0)).alias("low_count"),
            spark_sum(when(col("status") == "APPROVED", 1).otherwise(0)).alias("approved_count"),
            spark_sum(when(col("status") == "DECLINED", 1).otherwise(0)).alias("declined_count"),
            spark_sum(when(col("status") == "BLOCKED", 1).otherwise(0)).alias("blocked_count"),
            countDistinct("customer_id").alias("unique_customers"),
            spark_round(avg("fraud_score"), 2).alias("avg_fraud_score"),
            spark_sum(when(col("type") == "PIX", 1).otherwise(0)).alias("pix_count"),
            spark_sum(when(col("type") == "CREDIT_CARD", 1).otherwise(0)).alias("credit_card_count"),
            spark_sum(when(col("type") == "DEBIT_CARD", 1).otherwise(0)).alias("debit_card_count"),
            spark_sum(when(col("type") == "TED", 1).otherwise(0)).alias("ted_count"),
            spark_sum(when(col("type") == "BOLETO", 1).otherwise(0)).alias("boleto_count"),
        )
        .withColumn(
            "fraud_rate",
            spark_round(col("fraud_count") / col("total_transactions") * 100, 4),
        )
        .withColumn(
            "approval_rate",
            spark_round(col("approved_count") / col("total_transactions") * 100, 2),
        )
        .withColumn("_gold_timestamp", current_timestamp())
        .orderBy("tx_year", "tx_month")
    )
    metrics_count = df_metrics.count()
    print(f"✅ {metrics_count} períodos")
    df_metrics.show()
    df_metrics.write.mode("overwrite").parquet(f"{GOLD_PATH}/fraud_metrics")
    print(f"💾 {GOLD_PATH}/fraud_metrics")

    # =========================================================================
    # 4. METRICS BY TYPE
    # =========================================================================
    print("\n" + "=" * 50)
    print("📊 Criando METRICS_BY_TYPE…")
    print("=" * 50)

    df_metrics_type = (
        df_fd.groupBy("type")
        .agg(
            count("*").alias("total_transactions"),
            spark_round(spark_sum("amount"), 2).alias("total_volume"),
            spark_round(avg("amount"), 2).alias("avg_amount"),
            spark_sum(when(col("is_fraud"), 1).otherwise(0)).alias("fraud_count"),
            spark_round(avg("fraud_score"), 2).alias("avg_fraud_score"),
            countDistinct("customer_id").alias("unique_customers"),
        )
        .withColumn(
            "fraud_rate",
            spark_round(col("fraud_count") / col("total_transactions") * 100, 4),
        )
        .withColumn("_gold_timestamp", current_timestamp())
    )
    df_metrics_type.show()
    df_metrics_type.write.mode("overwrite").parquet(f"{GOLD_PATH}/metrics_by_type")
    print(f"💾 {GOLD_PATH}/metrics_by_type")

    # =========================================================================
    # 5. METRICS BY CHANNEL
    # =========================================================================
    print("\n" + "=" * 50)
    print("📊 Criando METRICS_BY_CHANNEL…")
    print("=" * 50)

    df_metrics_channel = (
        df_fd.groupBy("channel")
        .agg(
            count("*").alias("total_transactions"),
            spark_round(spark_sum("amount"), 2).alias("total_volume"),
            spark_round(avg("amount"), 2).alias("avg_amount"),
            spark_sum(when(col("is_fraud"), 1).otherwise(0)).alias("fraud_count"),
            spark_round(avg("fraud_score"), 2).alias("avg_fraud_score"),
            countDistinct("customer_id").alias("unique_customers"),
        )
        .withColumn(
            "fraud_rate",
            spark_round(col("fraud_count") / col("total_transactions") * 100, 4),
        )
        .withColumn("_gold_timestamp", current_timestamp())
    )
    df_metrics_channel.show()
    df_metrics_channel.write.mode("overwrite").parquet(f"{GOLD_PATH}/metrics_by_channel")
    print(f"💾 {GOLD_PATH}/metrics_by_channel")

    # =========================================================================
    print("\n" + "=" * 70)
    print("✅ GOLD STREAMING CONCLUÍDO")
    print("=" * 70)
    print(f"   🚨 fraud_detection:    {fraud_count:,}")
    print(f"   ⚠️  fraud_alerts:       {alert_count:,}")
    print(f"   📈 fraud_metrics:      {metrics_count}")
    print(f"   📊 metrics_by_type:    {df_metrics_type.count()}")
    print(f"   📊 metrics_by_channel: {df_metrics_channel.count()}")
    print("=" * 70)
    spark.stop()


if __name__ == "__main__":
    main()
