# 📊 VISUALIZAÇÃO: SEPARAÇÃO COM VIEW UNIFICADA

---

## 🏗️ ARQUITETURA ANTES vs DEPOIS

### ❌ ANTES (Conflito)

```
┌──────────────────────────────────────────────────────────┐
│                    CONFLITO CRÍTICO                      │
└──────────────────────────────────────────────────────────┘

   STREAMING                              BATCH
      │                                    │
      │ INSERT (10 tx/s)                  │ DELETE ALL + INSERT
      │                                    │ (1x/dia, 10k txs)
      ▼                                    ▼
   ┌─────────────────────────────────────────────────┐
   │     PostgreSQL: transactions (TABELA ÚNICA)     │
   │                                                 │
   │ T=0:  Streaming: INSERT 100                     │
   │ T=5:  Batch: DELETE * (copia tudo!)             │
   │ T=10: Streaming: INSERT 101 → ERRO!             │
   │       Checkpoint desatualizado                  │
   │                                                 │
   │ RISCO: Duplicação, Data Loss, Inconsistência  │
   └─────────────────────────────────────────────────┘
       ▲
       │
    CONFLITO!
```

### ✅ DEPOIS (Separado + View)

```
┌──────────────────────────────────────────────────────────┐
│              ZERO CONFLITO - SEPARADO                    │
└──────────────────────────────────────────────────────────┘

   STREAMING                              BATCH
      │                                    │
      │ INSERT contínuo                   │ INSERT diário
      │                                    │
      ▼                                    ▼
  ┌────────────────────┐         ┌────────────────────┐
  │ transactions_      │         │ transactions_      │
  │ streaming          │         │ batch              │
  │                    │         │                    │
  │ • Dados últimos    │         │ • Dados históricos │
  │   7 dias          │         │   2 anos           │
  │ • Inserção 24/7   │         │ • Inserção 23:00   │
  │ • TTL 7 dias      │         │ • TTL 2 anos       │
  │ • 500MB            │         │ • 10GB             │
  └────────────────────┘         └────────────────────┘
           │                              │
           │                              │
           └──────────────┬───────────────┘
                          │
                          ▼
              ┌────────────────────────┐
              │   VIEW: transactions   │
              │                        │
              │ SELECT * FROM          │
              │   transactions_        │
              │   streaming            │
              │ UNION ALL              │
              │ SELECT * FROM          │
              │   transactions_        │
              │   batch                │
              │                        │
              │ = 10.5GB dados unificados
              └────────────────────────┘
                     ▲
                     │
              APLICAÇÕES VEEM ISTO ✅
```

---

## 📁 ESTRUTURA DE PASTAS

### PostgreSQL (Logical)

```
fraud_detection
├── transactions_streaming        ← Streaming (APPEND)
│   ├── columns: id, txn_id, amount, event_time, risk_level, source...
│   ├── partitions: BY RANGE(event_time)
│   ├── retention: 7 days (TTL trigger)
│   └── indexes: txn_id, event_time
│
├── transactions_batch            ← Batch (APPEND, cleanup antes)
│   ├── columns: id, txn_id, amount, event_time, risk_level, source...
│   ├── partitions: BY RANGE(event_time)
│   ├── retention: 2 years (TTL trigger)
│   └── indexes: txn_id, event_time
│
├── fraud_alerts_streaming        ← Apenas HIGH/CRITICAL do streaming
│
├── fraud_alerts_batch            ← Apenas HIGH/CRITICAL do batch
│
└── [VIEWS]
    ├── transactions              ← UNION(streaming, batch)
    ├── fraud_alerts              ← UNION(alerts_streaming, alerts_batch)
    └── transactions_daily_summary ← Materialized (refresh 1x/hora)
```

### MinIO (S3 Structure)

```
fraud-data/
├── streaming/                    ← Dados em tempo real
│   ├── bronze/
│   │   ├── transactions/        (parquet, append)
│   │   └── checkpoints/         (para fault tolerance)
│   │
│   ├── silver/
│   │   ├── transactions/        (cleaned, enriched)
│   │   └── checkpoints/
│   │
│   └── gold/
│       ├── alerts/              (HIGH/CRITICAL only)
│       ├── summary_by_customer/
│       └── summary_by_channel/
│
├── bronze/
│   └── batch/
│       └── transactions/        (parquet, overwrite)
│
├── silver/
│   └── batch/
│       └── transactions/        (cleaned, partitioned)
│
└── gold/
    └── batch/
        ├── alerts/
        ├── summary_by_customer/
        └── summary_by_channel/
```

---

## 🔄 FLUXO DE DADOS

### Streaming Path

```
Kafka (10 tx/s)
    │
    ▼
┌─────────────────────────────────────┐
│ Spark Streaming                     │
│ (bronze_to_silver.py)               │
│                                     │
│ • Parse JSON                        │
│ • Apply fraud rules (DRY Pattern)   │
│ • Add flags, calculate scores       │
└─────────────────────────────────────┘
    │
    ├─────────────────────────────────────┐
    │                                     │
    ▼                                     ▼
┌─────────────────────┐       ┌─────────────────────┐
│ MinIO               │       │ PostgreSQL          │
│ streaming/silver/   │       │                     │
│ transactions        │       │ transactions_       │
│                     │       │ streaming (INSERT)  │
└─────────────────────┘       └─────────────────────┘
                                        │
                                        ▼
                              ┌─────────────────────┐
                              │ VIEW: transactions  │
                              │ (SELECT queries)    │
                              └─────────────────────┘
                                        │
                                        ▼
                              ┌─────────────────────┐
                              │ Dashboards/Apps     │
                              │ (Real-time data)    │
                              └─────────────────────┘
```

### Batch Path

```
MinIO (raw/batch/)
    │
    ▼
┌─────────────────────────────────────┐
│ Spark Batch                         │
│ (bronze_to_silver.py)               │
│                                     │
│ • Read 10.000+ transactions         │
│ • Apply same fraud rules (DRY!)     │
│ • Add flags, calculate scores       │
└─────────────────────────────────────┘
    │
    ├─────────────────────────────────────┐
    │                                     │
    ▼                                     ▼
┌─────────────────────┐       ┌─────────────────────┐
│ MinIO               │       │ PostgreSQL          │
│ bronze/batch/       │       │                     │
│ transactions        │       │ transactions_batch  │
│                     │       │ (DELETE old +       │
│                     │       │  INSERT new)        │
└─────────────────────┘       └─────────────────────┘
                                        │
                                        ▼
                              ┌─────────────────────┐
                              │ VIEW: transactions  │
                              │ (includes batch)    │
                              └─────────────────────┘
                                        │
                                        ▼
                              ┌─────────────────────┐
                              │ Dashboards/Apps     │
                              │ (Updated w/ history)│
                              └─────────────────────┘
```

---

## 💾 SQL COMPLETO: SETUP

```sql
-- ============================================================================
-- FASE 1: CRIAR TABELAS E VIEWS
-- ============================================================================

-- Schema
CREATE SCHEMA IF NOT EXISTS fraud_data;

-- ============================================================================
-- TABELA 1: STREAMING
-- ============================================================================

CREATE TABLE fraud_data.transactions_streaming (
    id BIGSERIAL PRIMARY KEY,
    transaction_id VARCHAR(100) UNIQUE NOT NULL,
    customer_id VARCHAR(100) NOT NULL,
    session_id VARCHAR(100),
    device_id VARCHAR(100),
    
    -- Transaction info
    amount NUMERIC(15, 2) NOT NULL,
    currency VARCHAR(3) DEFAULT 'BRL',
    transaction_type VARCHAR(20),  -- PIX, CARD, TED
    
    -- Temporal
    event_time TIMESTAMP NOT NULL,
    event_hour INT GENERATED ALWAYS AS (EXTRACT(HOUR FROM event_time)) STORED,
    event_date DATE GENERATED ALWAYS AS (DATE(event_time)) STORED,
    
    -- Fraud related
    fraud_score NUMERIC(10, 2),
    fraud_score_additional NUMERIC(10, 2),
    is_fraud BOOLEAN DEFAULT FALSE,
    risk_level VARCHAR(20) CHECK (risk_level IN ('NORMAL', 'LOW', 'MEDIUM', 'HIGH', 'CRITICAL')),
    
    -- Flags
    is_pix_new_beneficiary BOOLEAN DEFAULT FALSE,
    is_high_value BOOLEAN DEFAULT FALSE,
    is_high_velocity BOOLEAN DEFAULT FALSE,
    is_location_jump BOOLEAN DEFAULT FALSE,
    
    -- Metadata
    source VARCHAR(20) DEFAULT 'streaming',
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
)
PARTITION BY RANGE (event_date);

-- Criar partições iniciais
CREATE TABLE fraud_data.transactions_streaming_2025_01 PARTITION OF fraud_data.transactions_streaming
    FOR VALUES FROM ('2025-01-01') TO ('2025-02-01');

CREATE TABLE fraud_data.transactions_streaming_2025_02 PARTITION OF fraud_data.transactions_streaming
    FOR VALUES FROM ('2025-02-01') TO ('2025-03-01');

-- Índices
CREATE INDEX idx_streaming_txn_id ON fraud_data.transactions_streaming(transaction_id);
CREATE INDEX idx_streaming_event_time ON fraud_data.transactions_streaming(event_time);
CREATE INDEX idx_streaming_customer ON fraud_data.transactions_streaming(customer_id);
CREATE INDEX idx_streaming_risk_level ON fraud_data.transactions_streaming(risk_level);

-- ============================================================================
-- TABELA 2: BATCH
-- ============================================================================

CREATE TABLE fraud_data.transactions_batch (
    id BIGSERIAL PRIMARY KEY,
    transaction_id VARCHAR(100) UNIQUE NOT NULL,
    customer_id VARCHAR(100) NOT NULL,
    session_id VARCHAR(100),
    device_id VARCHAR(100),
    
    -- Transaction info
    amount NUMERIC(15, 2) NOT NULL,
    currency VARCHAR(3) DEFAULT 'BRL',
    transaction_type VARCHAR(20),
    
    -- Temporal
    event_time TIMESTAMP NOT NULL,
    event_hour INT GENERATED ALWAYS AS (EXTRACT(HOUR FROM event_time)) STORED,
    event_date DATE GENERATED ALWAYS AS (DATE(event_time)) STORED,
    event_year INT GENERATED ALWAYS AS (EXTRACT(YEAR FROM event_time)) STORED,
    event_month INT GENERATED ALWAYS AS (EXTRACT(MONTH FROM event_time)) STORED,
    
    -- Fraud related
    fraud_score NUMERIC(10, 2),
    fraud_score_additional NUMERIC(10, 2),
    is_fraud BOOLEAN DEFAULT FALSE,
    risk_level VARCHAR(20) CHECK (risk_level IN ('NORMAL', 'LOW', 'MEDIUM', 'HIGH', 'CRITICAL')),
    
    -- Flags
    is_pix_new_beneficiary BOOLEAN DEFAULT FALSE,
    is_high_value BOOLEAN DEFAULT FALSE,
    is_high_velocity BOOLEAN DEFAULT FALSE,
    is_location_jump BOOLEAN DEFAULT FALSE,
    
    -- Metadata
    source VARCHAR(20) DEFAULT 'batch',
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
)
PARTITION BY RANGE (event_year, event_month);

-- Criar partições iniciais
CREATE TABLE fraud_data.transactions_batch_2025_01 PARTITION OF fraud_data.transactions_batch
    FOR VALUES FROM (2025, 1) TO (2025, 2);

-- Índices
CREATE INDEX idx_batch_txn_id ON fraud_data.transactions_batch(transaction_id);
CREATE INDEX idx_batch_event_time ON fraud_data.transactions_batch(event_time);
CREATE INDEX idx_batch_customer ON fraud_data.transactions_batch(customer_id);

-- ============================================================================
-- VIEW 1: TRANSACTIONS (UNION)
-- ============================================================================

CREATE VIEW fraud_data.transactions AS
SELECT 
    id,
    transaction_id,
    customer_id,
    session_id,
    device_id,
    amount,
    currency,
    transaction_type,
    event_time,
    event_hour,
    event_date,
    fraud_score,
    fraud_score_additional,
    is_fraud,
    risk_level,
    is_pix_new_beneficiary,
    is_high_value,
    is_high_velocity,
    is_location_jump,
    source,
    created_at,
    updated_at
FROM fraud_data.transactions_streaming

UNION ALL

SELECT 
    id,
    transaction_id,
    customer_id,
    session_id,
    device_id,
    amount,
    currency,
    transaction_type,
    event_time,
    event_hour,
    event_date,
    fraud_score,
    fraud_score_additional,
    is_fraud,
    risk_level,
    is_pix_new_beneficiary,
    is_high_value,
    is_high_velocity,
    is_location_jump,
    source,
    created_at,
    updated_at
FROM fraud_data.transactions_batch;

-- ============================================================================
-- TRIGGERS: LIMPEZA AUTOMÁTICA (TTL)
-- ============================================================================

-- Streaming: manter apenas últimos 7 dias
CREATE OR REPLACE FUNCTION fraud_data.cleanup_streaming_old()
RETURNS void AS $$
BEGIN
    DELETE FROM fraud_data.transactions_streaming
    WHERE event_time < NOW() - INTERVAL '7 days';
END;
$$ LANGUAGE plpgsql;

-- Batch: manter apenas últimos 2 anos
CREATE OR REPLACE FUNCTION fraud_data.cleanup_batch_old()
RETURNS void AS $$
BEGIN
    DELETE FROM fraud_data.transactions_batch
    WHERE event_time < NOW() - INTERVAL '2 years';
END;
$$ LANGUAGE plpgsql;

-- ============================================================================
-- VIEW 2: MATERIALIZED (Cache para Performance)
-- ============================================================================

CREATE MATERIALIZED VIEW fraud_data.transactions_daily_summary AS
SELECT 
    DATE(event_time) as transaction_date,
    source,
    COUNT(*) as total_transactions,
    COUNT(DISTINCT customer_id) as unique_customers,
    SUM(CASE WHEN is_fraud THEN 1 ELSE 0 END) as fraud_count,
    AVG(fraud_score) as avg_fraud_score,
    MAX(fraud_score) as max_fraud_score,
    SUM(CASE WHEN risk_level = 'CRITICAL' THEN 1 ELSE 0 END) as critical_count,
    SUM(CASE WHEN risk_level = 'HIGH' THEN 1 ELSE 0 END) as high_count
FROM fraud_data.transactions
GROUP BY DATE(event_time), source;

-- Índice para materialized view
CREATE INDEX idx_daily_summary_date ON fraud_data.transactions_daily_summary(transaction_date);

-- ============================================================================
-- ESTATÍSTICAS
-- ============================================================================

-- Analisar tables para otimizar queries
ANALYZE fraud_data.transactions_streaming;
ANALYZE fraud_data.transactions_batch;
```

---

## 🐍 Python: Data Layer Completo

```python
# data_layer/__init__.py

from .transactions import TransactionDataLayer

__all__ = ["TransactionDataLayer"]

---

# data_layer/transactions.py

from pyspark.sql import SparkSession, DataFrame
from datetime import datetime, timedelta
from typing import Optional, List
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class TransactionDataLayer:
    """
    Abstração para acesso aos dados de transações
    Separa STREAMING de BATCH mas oferece interface unificada
    """
    
    POSTGRES_URL = "jdbc:postgresql://postgres:5432/fraud_db"
    POSTGRES_PROPS = {
        "user": "fraud_user",
        "password": "fraud_password"
    }
    
    def __init__(self, spark: SparkSession):
        self.spark = spark
        logger.info("TransactionDataLayer initialized")
    
    # ========================================================================
    # LEITURA
    # ========================================================================
    
    def read_streaming_transactions(
        self, 
        days: int = 7,
        min_risk_level: Optional[str] = None
    ) -> DataFrame:
        """
        Lê dados de STREAMING (últimos N dias)
        
        Args:
            days: Quantos dias para trás buscar
            min_risk_level: Filtrar por nível de risco (NORMAL, LOW, MEDIUM, HIGH, CRITICAL)
        
        Returns:
            DataFrame com dados de streaming
        """
        cutoff = (datetime.now() - timedelta(days=days)).isoformat()
        
        df = self.spark.read \
            .jdbc(
                url=self.POSTGRES_URL,
                table="fraud_data.transactions_streaming",
                properties=self.POSTGRES_PROPS
            ) \
            .filter(f"event_time > '{cutoff}'")
        
        if min_risk_level:
            risk_levels = self._get_risk_levels_gte(min_risk_level)
            df = df.filter(f"risk_level IN ({','.join(repr(r) for r in risk_levels)})")
        
        logger.info(f"Read {df.count():,} streaming transactions from last {days} days")
        return df
    
    def read_batch_transactions(
        self,
        years: int = 2,
        min_risk_level: Optional[str] = None
    ) -> DataFrame:
        """
        Lê dados de BATCH (histórico)
        
        Args:
            years: Quantos anos de histórico
            min_risk_level: Filtrar por nível de risco
        
        Returns:
            DataFrame com dados históricos
        """
        cutoff = (datetime.now() - timedelta(days=365*years)).isoformat()
        
        df = self.spark.read \
            .jdbc(
                url=self.POSTGRES_URL,
                table="fraud_data.transactions_batch",
                properties=self.POSTGRES_PROPS
            ) \
            .filter(f"event_time > '{cutoff}'")
        
        if min_risk_level:
            risk_levels = self._get_risk_levels_gte(min_risk_level)
            df = df.filter(f"risk_level IN ({','.join(repr(r) for r in risk_levels)})")
        
        logger.info(f"Read {df.count():,} batch transactions from last {years} years")
        return df
    
    def read_all_transactions(
        self,
        min_risk_level: Optional[str] = None
    ) -> DataFrame:
        """
        Lê STREAMING + BATCH unificado
        
        Esta é a forma recomendada para a maioria das queries
        Oferece interface única sobre os dados separados
        """
        streaming = self.read_streaming_transactions(min_risk_level=min_risk_level)
        batch = self.read_batch_transactions(min_risk_level=min_risk_level)
        
        # UNION e remover duplicatas (se houver overlap)
        all_txns = streaming.union(batch) \
            .dropDuplicates(["transaction_id"]) \
            .cache()
        
        logger.info(f"Total unified transactions: {all_txns.count():,}")
        return all_txns
    
    def read_by_source(self, source: str = "streaming") -> DataFrame:
        """
        Lê dados de uma origem específica
        
        Útil para análise/debugging: saber qual dado veio de onde
        """
        if source == "streaming":
            return self.read_streaming_transactions()
        elif source == "batch":
            return self.read_batch_transactions()
        else:
            raise ValueError(f"Unknown source: {source}")
    
    # ========================================================================
    # ESCRITA
    # ========================================================================
    
    def write_streaming(
        self, 
        df: DataFrame,
        mode: str = "append"
    ) -> None:
        """
        Escreve dados de STREAMING no PostgreSQL
        
        Args:
            df: DataFrame com dados de streaming
            mode: append (recomendado) ou overwrite
        """
        if mode not in ["append", "overwrite"]:
            raise ValueError(f"Invalid mode: {mode}")
        
        df.write \
            .jdbc(
                url=self.POSTGRES_URL,
                table="fraud_data.transactions_streaming",
                mode=mode,
                properties=self.POSTGRES_PROPS
            )
        
        logger.info(f"Wrote {df.count():,} records to transactions_streaming (mode={mode})")
    
    def write_batch(
        self,
        df: DataFrame,
        cleanup_days: int = 730,  # 2 anos
    ) -> None:
        """
        Escreve dados de BATCH no PostgreSQL
        
        Automaticamente limpa dados antigos antes de inserir
        
        Args:
            df: DataFrame com dados de batch
            cleanup_days: Manter dados dos últimos N dias
        """
        # Limpar dados antigos
        self.spark.sql(f"""
            DELETE FROM fraud_data.transactions_batch
            WHERE event_time < NOW() - INTERVAL '{cleanup_days} days'
        """)
        logger.info(f"Cleaned up batch data older than {cleanup_days} days")
        
        # Inserir novos dados
        df.write \
            .jdbc(
                url=self.POSTGRES_URL,
                table="fraud_data.transactions_batch",
                mode="append",
                properties=self.POSTGRES_PROPS
            )
        
        logger.info(f"Wrote {df.count():,} records to transactions_batch")
    
    def write_fraud_alerts_streaming(self, df: DataFrame) -> None:
        """Escreve apenas alertas (HIGH/CRITICAL) de streaming"""
        df_alerts = df.filter("risk_level IN ('HIGH', 'CRITICAL')")
        
        df_alerts.write \
            .jdbc(
                url=self.POSTGRES_URL,
                table="fraud_data.fraud_alerts_streaming",
                mode="append",
                properties=self.POSTGRES_PROPS
            )
        
        logger.info(f"Wrote {df_alerts.count():,} fraud alerts from streaming")
    
    def write_fraud_alerts_batch(self, df: DataFrame) -> None:
        """Escreve apenas alertas (HIGH/CRITICAL) de batch"""
        df_alerts = df.filter("risk_level IN ('HIGH', 'CRITICAL')")
        
        df_alerts.write \
            .jdbc(
                url=self.POSTGRES_URL,
                table="fraud_data.fraud_alerts_batch",
                mode="append",
                properties=self.POSTGRES_PROPS
            )
        
        logger.info(f"Wrote {df_alerts.count():,} fraud alerts from batch")
    
    # ========================================================================
    # MINIO (Parquet)
    # ========================================================================
    
    def read_minio_streaming(self, level: str = "bronze") -> DataFrame:
        """Lê dados de streaming no MinIO"""
        path = f"s3a://fraud-data/streaming/{level}/transactions"
        return self.spark.read.parquet(path)
    
    def read_minio_batch(self, level: str = "bronze") -> DataFrame:
        """Lê dados de batch no MinIO"""
        path = f"s3a://fraud-data/bronze/{level}/transactions"
        return self.spark.read.parquet(path)
    
    def read_minio_all(self, level: str = "bronze") -> DataFrame:
        """Lê STREAMING + BATCH do MinIO"""
        streaming = self.read_minio_streaming(level)
        batch = self.read_minio_batch(level)
        return streaming.union(batch).dropDuplicates(["transaction_id"])
    
    # ========================================================================
    # HELPERS
    # ========================================================================
    
    @staticmethod
    def _get_risk_levels_gte(level: str) -> List[str]:
        """Retorna lista de níveis >= especificado"""
        levels = {
            "NORMAL": ["NORMAL", "LOW", "MEDIUM", "HIGH", "CRITICAL"],
            "LOW": ["LOW", "MEDIUM", "HIGH", "CRITICAL"],
            "MEDIUM": ["MEDIUM", "HIGH", "CRITICAL"],
            "HIGH": ["HIGH", "CRITICAL"],
            "CRITICAL": ["CRITICAL"]
        }
        return levels.get(level, [])
    
    def get_stats(self) -> dict:
        """Retorna estatísticas de ambas as tabelas"""
        streaming_count = self.spark.sql(
            "SELECT COUNT(*) as count FROM fraud_data.transactions_streaming"
        ).collect()[0]["count"]
        
        batch_count = self.spark.sql(
            "SELECT COUNT(*) as count FROM fraud_data.transactions_batch"
        ).collect()[0]["count"]
        
        return {
            "streaming_total": streaming_count,
            "batch_total": batch_count,
            "combined_total": streaming_count + batch_count
        }
```

---

## 📈 EXEMPLO DE USO

```python
# streaming_to_postgres.py

from data_layer import TransactionDataLayer
from rules.fraud_detection import apply_fraud_detection_rules

spark = SparkSession.builder \
    .appName("StreamingToPostgres") \
    .getOrCreate()

data_layer = TransactionDataLayer(spark)

# Ler do Kafka
df = spark.readStream \
    .format("kafka") \
    .option("kafka.bootstrap.servers", "kafka:9092") \
    .option("subscribe", "transactions") \
    .load()

# Processar
df_processed = apply_fraud_detection_rules(df)

# Escrever em STREAMING table
def foreach_batch(df, epoch_id):
    data_layer.write_streaming(df)
    data_layer.write_fraud_alerts_streaming(df)
    logger.info(f"Epoch {epoch_id} completed")

df_processed.writeStream \
    .foreachBatch(foreach_batch) \
    .option("checkpointLocation", "/tmp/checkpoint") \
    .start() \
    .awaitTermination()
```

```python
# batch_gold_from_silver.py

from data_layer import TransactionDataLayer
from rules.fraud_detection import apply_fraud_detection_rules

spark = SparkSession.builder \
    .appName("BatchGoldFromSilver") \
    .getOrCreate()

data_layer = TransactionDataLayer(spark)

# Ler dados históricos (BATCH table)
df = data_layer.read_batch_transactions()

# Processar
df_processed = apply_fraud_detection_rules(df)

# Criar agregações (Gold layer)
df_gold = df_processed.groupBy("customer_id", "transaction_type") \
    .agg(
        count("transaction_id").alias("transaction_count"),
        avg("fraud_score").alias("avg_fraud_score"),
        sum("amount").alias("total_amount")
    )

# Escrever resultado
df_gold.write \
    .mode("overwrite") \
    .parquet("s3a://fraud-data/gold/batch/customer_summary")

logger.info("Gold layer created successfully")
```

---

## ✅ CONCLUSÃO VISUAL

**Antes:** Uma tabela, conflito garantido  
**Depois:** Duas tabelas, uma view, zero conflito ✅

Este padrão é usado por empresas como:
- Netflix (separação de real-time vs batch)
- Spotify (histórico vs stream)
- Uber (live events vs analytics)

🚀 **Próxima ação:** Implementar as tabelas PostgreSQL e testar!

