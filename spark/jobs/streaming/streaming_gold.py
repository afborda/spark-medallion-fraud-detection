"""
🥇 GOLD LAYER - Silver → Gold (STREAMING contínuo, ~10s latência)

Lê o Silver streaming e grava `fraud_detection` em parquet particionado por
`risk_level`. Esta é a tabela "fato" do Gold — transações enriquecidas com
risco já classificado, prontas pra dashboard ou ML.

Métricas agregadas (`metrics_by_type`, `metrics_by_channel`, etc) NÃO são
materializadas aqui — o Metabase consome `fraud_detection` direto via SQL
(GROUP BY em cima de parquet via Trino/Athena ou JDBC). Materializar
agregações em streaming exige watermark + state store, complexidade que
não compensa enquanto o volume é baixo.

TIPO: STREAMING contínuo (substitui o Airflow micro-batch a cada 15min)
FONTE: s3a://fraud-data/streaming/silver/transactions
DESTINO: s3a://fraud-data/streaming/gold/fraud_detection
"""

import sys
sys.path.insert(0, '/jobs')

from pyspark.sql import SparkSession
from pyspark.sql.functions import col, when, current_timestamp
from config import apply_s3a_configs


def main():
    spark = apply_s3a_configs(
        SparkSession.builder.appName("Streaming_Silver_to_Gold")
    ).getOrCreate()
    spark.sparkContext.setLogLevel("WARN")

    print("=" * 60)
    print("🥇 STREAMING GOLD - Silver → Gold (contínuo)")
    print("   Fonte:   s3a://fraud-data/streaming/silver/transactions")
    print("   Destino: s3a://fraud-data/streaming/gold/fraud_detection")
    print("=" * 60)

    # Inferir schema lendo Silver estaticamente (Spark exige schema explícito
    # em readStream de parquet — se Silver ainda não tem dados, a query falha
    # cedo com mensagem clara).
    silver_schema = spark.read.parquet(
        "s3a://fraud-data/streaming/silver/transactions"
    ).schema
    print(f"✅ Schema Silver inferido: {len(silver_schema.fields)} colunas")

    df_silver = (
        spark.readStream
        .format("parquet")
        .schema(silver_schema)
        .option("path", "s3a://fraud-data/streaming/silver/transactions")
        .load()
    )

    # risk_points: combinação ponderada das flags do Silver + indicadores brutos
    df_gold = (
        df_silver
        .withColumn(
            "risk_points",
            when(col("unusual_time"), 15).otherwise(0)
            + when(col("new_beneficiary"), 10).otherwise(0)
            + when(col("is_pix_new_beneficiary"), 25).otherwise(0)
            + when(col("is_high_value"), 15).otherwise(0)
            + when(col("is_high_velocity"), 20).otherwise(0)
            + when(col("is_high_accumulated"), 15).otherwise(0)
            + when(col("is_location_jump"), 25).otherwise(0)
            + when(col("is_manual_card_entry"), 10).otherwise(0)
            + when(col("is_no_3ds_online"), 15).otherwise(0)
            + when(col("mcc_risk_level") == "high", 20).otherwise(
                when(col("mcc_risk_level") == "medium", 10).otherwise(0)
            ),
        )
        .withColumn(
            "risk_level_gold",
            when(col("risk_points") >= 50, "CRITICAL")
            .when(col("risk_points") >= 30, "HIGH")
            .when(col("risk_points") >= 15, "MEDIUM")
            .otherwise("LOW"),
        )
        .withColumn(
            "requires_review",
            (col("risk_level_gold").isin(["CRITICAL", "HIGH"]))
            | (col("is_fraud") == True),  # noqa: E712
        )
        .withColumn("gold_processed_at", current_timestamp())
    )

    query = (
        df_gold.writeStream
        .format("parquet")
        .option("path", "s3a://fraud-data/streaming/gold/fraud_detection")
        .option("checkpointLocation", "s3a://fraud-data/streaming/checkpoints/gold_detection")
        .partitionBy("risk_level_gold")
        .outputMode("append")
        .trigger(processingTime="10 seconds")
        .start()
    )

    print("✅ Streaming Gold ativo (trigger=10s, particionado por risk_level_gold)")
    print("=" * 60)
    query.awaitTermination()


if __name__ == "__main__":
    main()
