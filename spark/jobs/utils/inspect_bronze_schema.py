"""Read one bronze parquet and dump its schema (PHYSICAL types)."""
import sys
sys.path.insert(0, '/jobs')
from pyspark.sql import SparkSession
from config import apply_s3a_configs

spark = apply_s3a_configs(
    SparkSession.builder.appName("Schema_Inspector")
).getOrCreate()
spark.sparkContext.setLogLevel("WARN")

df = spark.read.parquet("s3a://fraud-data/streaming/bronze/transactions")
print("=" * 60)
print("BRONZE SCHEMA (live):")
print("=" * 60)
df.printSchema()
print(f"Row count: {df.count()}")
spark.stop()
