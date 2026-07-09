"""
EDA — Exploratory Data Analysis do Silver Layer
================================================
Roda análise univariada + cardinalidade + missingness + correlação Spearman
para os campos numéricos do Silver, e imprime tudo em texto compacto pra
alimentar a documentação.

Saída esperada: ~200 linhas de stdout que resumem o que ESTÁ NO Silver hoje.
"""
import sys
sys.path.insert(0, '/jobs')
from pyspark.sql import SparkSession
from pyspark.sql.functions import col, count, when, isnan, isnull, countDistinct, mean, stddev, min as smin, max as smax
from pyspark.sql.types import NumericType, BooleanType, StringType, TimestampType
from config import apply_s3a_configs

spark = apply_s3a_configs(
    SparkSession.builder.appName("EDA_Silver")
).getOrCreate()
spark.sparkContext.setLogLevel("WARN")

PATH = "s3a://fraud-data/streaming/silver/transactions"
df = spark.read.parquet(PATH)
n = df.count()
print(f"\n{'='*70}\nSILVER EDA — {n:,} linhas\n{'='*70}")

# 1. Schema + tipos
print("\n[1] SCHEMA + TIPOS")
for f in df.schema.fields:
    print(f"  {f.name:35s} {str(f.dataType):20s} nullable={f.nullable}")

# 2. Missingness
print("\n[2] MISSINGNESS (% null)")
null_exprs = []
for f in df.schema.fields:
    name = f.name
    if isinstance(f.dataType, (StringType,)):
        null_exprs.append(count(when(col(name).isNull() | (col(name) == ""), name)).alias(name))
    else:
        null_exprs.append(count(when(col(name).isNull(), name)).alias(name))
nulls = df.select(*null_exprs).collect()[0].asDict()
for k, v in sorted(nulls.items(), key=lambda x: -x[1]):
    pct = 100.0 * v / n if n else 0
    if pct > 0:
        print(f"  {k:35s} {pct:6.2f}%  ({v:,}/{n:,})")

# 3. Cardinalidade (campos string)
print("\n[3] CARDINALIDADE (campos string/categóricos)")
for f in df.schema.fields:
    if isinstance(f.dataType, StringType):
        c = df.select(countDistinct(col(f.name))).collect()[0][0]
        print(f"  {f.name:35s} {c:,} valores distintos")

# 4. Top valores das categóricas mais relevantes
print("\n[4] TOP-5 valores por categoria (chaves de negócio)")
for cat in ["type", "channel", "merchant_category", "mcc_risk_level",
            "card_brand", "card_type", "card_entry", "pix_key_type", "status",
            "risk_level", "fraud_type"]:
    if cat in df.columns:
        print(f"\n  {cat}:")
        df.groupBy(cat).count().orderBy(col("count").desc()).limit(5).show(truncate=False)

# 5. Estatísticas numéricas
print("\n[5] ESTATÍSTICAS NUMÉRICAS")
num_cols = [f.name for f in df.schema.fields if isinstance(f.dataType, NumericType)]
df.select(*num_cols).summary("count", "mean", "stddev", "min", "25%", "50%", "75%", "max").show(truncate=False)

# 6. Distribuição de risk_level e fraud_score
print("\n[6] RISK_LEVEL distribution")
df.groupBy("risk_level").count().orderBy("count", ascending=False).show()

# 7. is_fraud / fraud_type — VERIFICAR LABELING
print("\n[7] LABELING — is_fraud / fraud_type")
df.groupBy("is_fraud").count().show()
df.groupBy("fraud_type").count().orderBy("count", ascending=False).show(truncate=False)

# 8. Cross: risk_level X is_fraud
print("\n[8] risk_level × is_fraud")
df.groupBy("risk_level", "is_fraud").count().orderBy("risk_level").show()

# 9. Cross: type X risk_level
print("\n[9] type × risk_level")
df.groupBy("type", "risk_level").count().orderBy("type").show(50, truncate=False)

# 10. Bool flags ratio
print("\n[10] PROPORÇÃO DE FLAGS BOOLEANAS = TRUE")
bool_cols = [f.name for f in df.schema.fields if isinstance(f.dataType, BooleanType)]
for b in bool_cols:
    t = df.filter(col(b) == True).count()  # noqa: E712
    pct = 100.0 * t / n if n else 0
    print(f"  {b:35s} {pct:6.2f}%  ({t:,}/{n:,})")

# 11. Correlação numérica com fraud_score_combined
print("\n[11] CORRELAÇÃO PEARSON com fraud_score_combined")
target = "fraud_score_combined"
if target in df.columns:
    for c in num_cols:
        if c == target: continue
        try:
            corr = df.stat.corr(c, target)
            if corr is not None and abs(corr) > 0.05:
                print(f"  {c:35s} {corr:+.3f}")
        except Exception as e:
            pass

# 12. Cardinalidade alta de IDs
print("\n[12] IDs — uniqueness")
for c in ["transaction_id", "customer_id", "session_id", "device_id", "merchant_id"]:
    if c in df.columns:
        u = df.select(countDistinct(c)).collect()[0][0]
        print(f"  {c:25s} {u:,} únicos / {n:,} ({100*u/n:.2f}%)")

print(f"\n{'='*70}\nEDA COMPLETO\n{'='*70}")
spark.stop()
