# 🏗️ ESTRATÉGIA: SEPARAÇÃO COM VIEW UNIFICADA

**Data:** 15/01/2026  
**Status:** ✅ Análise completa de implementação

---

## 📋 O QUE VOCÊ ENTENDEU

Você identificou uma estratégia elegante para rodar batch e streaming juntos:

```
Em vez de:
  Batch ─────┐
              ├─→ PostgreSQL: transactions (overwrite - CONFLITO)
  Streaming ─┘

Fazer:
  Batch ──────→ PostgreSQL: transactions_batch
  Streaming ──→ PostgreSQL: transactions_streaming
  
  VIEW: transactions = UNION(transactions_batch, transactions_streaming)
```

**Mesma lógica para MinIO:**

```
  Batch ──────→ MinIO: s3a://fraud-data/bronze/batch/
  Streaming ──→ MinIO: s3a://fraud-data/streaming/bronze/
  
  ABSTRAÇÃO: Spark lê de ambas e une as duas origens
```

---

## ✅ PONTOS POSITIVOS

### 1️⃣ ZERO CONFLITO DE ESCRITA
```
Streaming escreve em:  transactions_streaming
Batch escreve em:      transactions_batch

Nenhum delete, nenhum overwrite
Cada um no seu espaço ✅
```

### 2️⃣ HISTÓRICO COMPLETO
```
transactions_batch → Dados históricos (completos, 1x/dia)
transactions_streaming → Dados em tempo real (contínuo)

VIEW une tudo automaticamente
```

### 3️⃣ RASTREABILIDADE
```
Sabe exatamente qual dado veio de onde:

SELECT *, 'streaming' as source FROM transactions_streaming
UNION ALL
SELECT *, 'batch' as source FROM transactions_batch

Pode filtrar: WHERE source = 'streaming'
Pode debugar: Histórico vs Real-time
```

### 4️⃣ CONTROLE FINO
```
Pode ter políticas diferentes por origem:

transactions_streaming:
  • Limpeza? SIM
  • Retenção? 7 dias
  • Integridade? Aproximada (fast-path)

transactions_batch:
  • Limpeza? SIM
  • Retenção? 2 anos
  • Integridade? Rigorosa
```

### 5️⃣ PARTICIONAMENTO OTIMIZADO
```
transactions_batch:
  PARTITION BY (year, month, day)
  → Batch escreve uma partição por dia

transactions_streaming:
  PARTITION BY (date)
  → Streaming escreve partição atual

Queries mais rápidas ✅
```

### 6️⃣ FLEXIBILIDADE FUTURA
```
Quer mudar streaming? OK, só afeta transactions_streaming
Quer mudar batch? OK, só afeta transactions_batch
Aplicações leem da VIEW = Transparente

Exemplo: Migrar para Kafka Streams? 
  → Só muda source de transactions_streaming
  → Batch continua igual
  → Aplicações não sabem
```

---

## ⚠️ DIFICULDADES E GAPS

### 1️⃣ SINCRONIZAÇÃO DE SCHEMA

**PROBLEMA:**
```
Se streaming adicionar coluna nova:
  transactions_streaming: [id, amount, NEW_FIELD]
  transactions_batch:     [id, amount]

UNION falha! Schema incompatível!
```

**SOLUÇÃO:**
- Manter schema versionado
- Scripts de migration para batch
- Validação automática antes de escrita

```sql
-- Adicionar coluna no batch também
ALTER TABLE transactions_batch 
ADD COLUMN new_field VARCHAR DEFAULT 'N/A';

-- Agora UNION funciona
```

### 2️⃣ DUPLICAÇÃO DURANTE JANELA DE SOBREPOSIÇÃO

**PROBLEMA:**
```
Timing:
  23:00 - Batch começa a ler MinIO
  23:10 - Streaming insere tx_id = 5000
  23:30 - Batch termina e insere tudo (incluindo tx_id < 5000)
  23:35 - Streaming insere tx_id = 5001

RESULTADO:
  transactions_streaming: [1-5001]
  transactions_batch:     [1-5000]
  
  tx_id 5000 pode estar duplicado? NÃO (keys diferentes)
  MAS se re-ler histórico... PODE criar duplicação lógica
```

**SOLUÇÃO:**
- Usar `MERGE` (UPSERT) em vez de INSERT
- Batch escreve com `ON CONFLICT DO NOTHING`
- Streaming tem prioridade em dados recentes

### 3️⃣ LATÊNCIA AUMENTADA

**PROBLEMA:**
```
VIEW precisa fazer UNION de 2 tabelas:

SELECT * FROM transactions_streaming
UNION ALL
SELECT * FROM transactions_batch

Se cada tem 1M registros:
  → UNION = 2M registros a processar
  → Mais lento que ler 1 tabela

Dashboards podem ficar mais lentos
```

**SOLUÇÃO:**
- Usar MATERIALIZED VIEW (precalcular)
- Refresh cada 1 hora
- Ou usar índices bem pensados

```sql
-- Precalcular e armazenar resultado
CREATE MATERIALIZED VIEW transactions_unified AS
SELECT * FROM transactions_streaming
UNION ALL
SELECT * FROM transactions_batch;

-- Refresh a cada hora
REFRESH MATERIALIZED VIEW CONCURRENTLY transactions_unified;
```

### 4️⃣ GESTÃO DE ESPAÇO

**PROBLEMA:**
```
2 cópias dos dados em PostgreSQL:
  transactions_batch:     1GB (histórico)
  transactions_streaming: 500MB (últimos 7 dias)

Total: 1.5GB
Se tivesse 1 tabela: 1GB

Custo storage 50% maior!
```

**SOLUÇÃO:**
- Definir TTL (Time To Live) por origem

```sql
-- Streaming: manter últimos 7 dias
DELETE FROM transactions_streaming 
WHERE event_time < NOW() - INTERVAL '7 days';

-- Batch: manter 2 anos
DELETE FROM transactions_batch 
WHERE event_time < NOW() - INTERVAL '2 years';
```

### 5️⃣ COMPLEXIDADE DE QUERIES

**PROBLEMA:**
```
Aplicação antiga esperava:
  SELECT * FROM transactions

Agora precisa:
  SELECT * FROM transactions_unified
  
OU recriar view com mesmo nome (breaking change)
```

**SOLUÇÃO:**
- Manter view `transactions` com mesmo nome
- Aplicações não mudam código
- Transparência total

```sql
DROP VIEW IF EXISTS transactions;
CREATE VIEW transactions AS
SELECT * FROM transactions_streaming
UNION ALL
SELECT * FROM transactions_batch
ORDER BY event_time DESC;
```

### 6️⃣ CHECKPOINT DESATUALIZADO

**PROBLEMA:**
```
Streaming checkpoint aponta: offset = 5000
Batch começa a processar: offset = 0-4999
Batch termina e insere batch data

Depois streaming continua de offset 5001
Mas checkpoint pode ter registros duplicados em memória
```

**SOLUÇÃO:**
- Usar MERGE com transaction ID
- Streaming valida antes de inserir
- Batch e Streaming têm timestamps diferentes

---

## 📊 COMPARAÇÃO: ABORDAGENS

| Aspecto | 1 Tabela | 2 Tabelas + VIEW |
|---------|----------|------------------|
| **Conflito de escrita** | ❌ SIM | ✅ NÃO |
| **Simplicidade** | ✅ Alto | ⚠️ Médio |
| **Rastreabilidade** | ❌ Não | ✅ SIM |
| **Histórico** | ✅ Sempre | ✅ SIM |
| **Latência queries** | ✅ Baixa | ⚠️ Média |
| **Storage** | ✅ Otimizado | ⚠️ 50% mais |
| **Flexibilidade** | ⚠️ Limitada | ✅ Alta |
| **Controle fino** | ❌ Não | ✅ SIM |

---

## 🔧 IMPLEMENTAÇÃO PASSO A PASSO

### PASSO 1: Criar tabelas separadas

```sql
-- Tabela para STREAMING
CREATE TABLE transactions_streaming (
    transaction_id VARCHAR PRIMARY KEY,
    customer_id VARCHAR,
    amount NUMERIC,
    event_time TIMESTAMP,
    risk_level VARCHAR,
    fraud_score NUMERIC,
    source VARCHAR DEFAULT 'streaming',
    inserted_at TIMESTAMP DEFAULT NOW()
) PARTITION BY RANGE (event_time);

-- Tabela para BATCH
CREATE TABLE transactions_batch (
    transaction_id VARCHAR PRIMARY KEY,
    customer_id VARCHAR,
    amount NUMERIC,
    event_time TIMESTAMP,
    risk_level VARCHAR,
    fraud_score NUMERIC,
    source VARCHAR DEFAULT 'batch',
    inserted_at TIMESTAMP DEFAULT NOW()
) PARTITION BY RANGE (event_time);

-- Índices
CREATE INDEX idx_streaming_event ON transactions_streaming(event_time);
CREATE INDEX idx_batch_event ON transactions_batch(event_time);
```

### PASSO 2: Criar VIEW unificada

```sql
CREATE VIEW transactions AS
SELECT 
    transaction_id,
    customer_id,
    amount,
    event_time,
    risk_level,
    fraud_score,
    source,
    inserted_at
FROM transactions_streaming

UNION ALL

SELECT 
    transaction_id,
    customer_id,
    amount,
    event_time,
    risk_level,
    fraud_score,
    source,
    inserted_at
FROM transactions_batch

ORDER BY event_time DESC;
```

### PASSO 3: Modificar Streaming para usar tabela nova

```python
# streaming_to_postgres.py (ANTES)
df.write \
    .format("jdbc") \
    .mode("append") \
    .option("url", "jdbc:postgresql://postgres:5432/fraud_db") \
    .option("dbtable", "transactions") \
    .save()

# streaming_to_postgres.py (DEPOIS)
df.write \
    .format("jdbc") \
    .mode("append") \
    .option("url", "jdbc:postgresql://postgres:5432/fraud_db") \
    .option("dbtable", "transactions_streaming") \  # ✅ NOVO
    .save()
```

### PASSO 4: Modificar Batch para usar tabela nova

```python
# batch_postgres_from_gold.py (ANTES)
df_gold.write \
    .format("jdbc") \
    .mode("overwrite") \  # ❌ ERRADO - DELETE ALL
    .option("dbtable", "transactions") \
    .save()

# batch_postgres_from_gold.py (DEPOIS)
df_gold.write \
    .format("jdbc") \
    .mode("append") \  # ✅ CERTO - apenas INSERT
    .option("dbtable", "transactions_batch") \
    .save()

# Limpeza antes do append (dados antigos)
# Usar TRUNCATE ou DELETE WHERE date < X
```

### PASSO 5: Mesmo conceito no MinIO

```python
# MinIO - STREAMING
df.write \
    .format("parquet") \
    .mode("append") \
    .option("path", "s3a://fraud-data/streaming/bronze/transactions") \
    .save()

# MinIO - BATCH
df.write \
    .format("parquet") \
    .mode("overwrite") \
    .option("path", "s3a://fraud-data/bronze/batch/transactions") \
    .save()

# Python - Abstração que une
def read_all_transactions():
    streaming = spark.read.parquet("s3a://fraud-data/streaming/bronze/transactions")
    batch = spark.read.parquet("s3a://fraud-data/bronze/batch/transactions")
    
    return streaming.union(batch)
```

### PASSO 6: Criar função helper reutilizável

```python
# helpers/data_access.py (NOVO)

def get_transactions_streaming(spark, days=7):
    """Lê dados de streaming dos últimos N dias"""
    from datetime import datetime, timedelta
    
    cutoff = datetime.now() - timedelta(days=days)
    
    return spark.read \
        .parquet("s3a://fraud-data/streaming/bronze/transactions") \
        .filter(f"event_time > '{cutoff}'")

def get_transactions_batch(spark, years=2):
    """Lê dados históricos de batch"""
    from datetime import datetime, timedelta
    
    cutoff = datetime.now() - timedelta(days=365*years)
    
    return spark.read \
        .parquet("s3a://fraud-data/bronze/batch/transactions") \
        .filter(f"event_time > '{cutoff}'")

def get_all_transactions(spark):
    """Abstração que une streaming + batch"""
    streaming = get_transactions_streaming(spark)
    batch = get_transactions_batch(spark)
    
    return streaming.union(batch) \
        .dropDuplicates(["transaction_id"]) \
        .cache()
```

---

## 🎯 EXEMPLO PRÁTICO: Gold Layer

### Cenário
```
Batch processa: 10.000 transações históricas
Streaming processa: 100 transações em tempo real

Ambas precisam chegar na tabela fraud_alerts
```

### Solução com Separação

```python
# gold_from_batch.py
df_batch_gold = batch_df \
    .transform(apply_fraud_rules) \
    .filter("risk_level IN ('HIGH', 'CRITICAL')")

df_batch_gold.write \
    .format("jdbc") \
    .mode("append") \
    .option("dbtable", "fraud_alerts_batch") \
    .save()

# gold_from_streaming.py
df_stream_gold = stream_df \
    .transform(apply_fraud_rules) \
    .filter("risk_level IN ('HIGH', 'CRITICAL')")

df_stream_gold.write \
    .format("jdbc") \
    .mode("append") \
    .option("dbtable", "fraud_alerts_streaming") \
    .save()

# View unificada para dashboards
CREATE VIEW fraud_alerts AS
SELECT * FROM fraud_alerts_streaming
UNION ALL
SELECT * FROM fraud_alerts_batch;
```

---

## 📊 MATRIZ DE DECISÃO: QUANDO USAR

Use separação com VIEW quando:

✅ Precisa histórico + real-time
✅ Quer rastreabilidade (source)
✅ Policies diferentes por origem
✅ Quer independência operacional
✅ Pode aceitar 50% mais storage

❌ NÃO use se:
❌ Storage é crítico
❌ Queries são muito frequentes
❌ Equipe pequena (muita complexidade)
❌ Não precisa de histórico batch

---

## 🚀 ROADMAP DE IMPLEMENTAÇÃO

### FASE 1: PostgreSQL (1 semana)
```
Dia 1: Criar tabelas separadas
Dia 2: Criar VIEW unificada
Dia 3: Modificar Streaming para usar transactions_streaming
Dia 4: Testar streaming isoladamente
Dia 5: Modificar Batch para usar transactions_batch
Dia 6: Testar batch isoladamente
Dia 7: Testar ambos em paralelo
```

### FASE 2: MinIO (1 semana)
```
Dia 1: Criar pastas separadas em MinIO
       streaming/bronze/ vs bronze/batch/
Dia 2: Modificar Streaming (já usando caminhos diferentes)
Dia 3: Modificar Batch (já usando caminhos diferentes)
Dia 4: Criar helper functions (abstração)
Dia 5: Testar leitura unificada
Dia 6: Atualizar Silver/Gold para usar abstração
Dia 7: Validação completa
```

### FASE 3: DRY Pattern (1 semana)
```
Dia 1: Criar pasta rules/
Dia 2: Mover lógica de fraude para rules/*
Dia 3: Importar em Streaming
Dia 4: Importar em Batch
Dia 5: Testar equivalência
Dia 6: Adicionar novas flags (10 total)
Dia 7: Validação de conformidade
```

---

## 💻 CÓDIGO COMPLETO: EXEMPLO

### PostgreSQL Setup

```sql
-- Criar schema
CREATE SCHEMA IF NOT EXISTS fraud_detection;

-- Tabela Streaming
CREATE TABLE fraud_detection.transactions_streaming (
    id SERIAL PRIMARY KEY,
    transaction_id VARCHAR UNIQUE NOT NULL,
    customer_id VARCHAR NOT NULL,
    amount NUMERIC NOT NULL,
    event_time TIMESTAMP NOT NULL,
    risk_level VARCHAR CHECK (risk_level IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')),
    fraud_score NUMERIC,
    is_fraud BOOLEAN,
    source VARCHAR DEFAULT 'streaming',
    created_at TIMESTAMP DEFAULT NOW()
) PARTITION BY RANGE (event_time);

-- Tabela Batch
CREATE TABLE fraud_detection.transactions_batch (
    id SERIAL PRIMARY KEY,
    transaction_id VARCHAR UNIQUE NOT NULL,
    customer_id VARCHAR NOT NULL,
    amount NUMERIC NOT NULL,
    event_time TIMESTAMP NOT NULL,
    risk_level VARCHAR CHECK (risk_level IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')),
    fraud_score NUMERIC,
    is_fraud BOOLEAN,
    source VARCHAR DEFAULT 'batch',
    created_at TIMESTAMP DEFAULT NOW()
) PARTITION BY RANGE (event_time);

-- VIEW Unificada
CREATE VIEW fraud_detection.transactions AS
SELECT 
    id,
    transaction_id,
    customer_id,
    amount,
    event_time,
    risk_level,
    fraud_score,
    is_fraud,
    source,
    created_at
FROM fraud_detection.transactions_streaming

UNION ALL

SELECT 
    id,
    transaction_id,
    customer_id,
    amount,
    event_time,
    risk_level,
    fraud_score,
    is_fraud,
    source,
    created_at
FROM fraud_detection.transactions_batch

ORDER BY event_time DESC;

-- Índices
CREATE INDEX idx_streaming_txn ON fraud_detection.transactions_streaming(transaction_id);
CREATE INDEX idx_batch_txn ON fraud_detection.transactions_batch(transaction_id);
CREATE INDEX idx_streaming_time ON fraud_detection.transactions_streaming(event_time);
CREATE INDEX idx_batch_time ON fraud_detection.transactions_batch(event_time);
```

### Python: Abstração

```python
# data_layer/transactions.py

from pyspark.sql import SparkSession, DataFrame
from datetime import datetime, timedelta
from typing import Optional

class TransactionDataLayer:
    """Abstração para acesso aos dados de transações"""
    
    def __init__(self, spark: SparkSession):
        self.spark = spark
        self.postgres_url = "jdbc:postgresql://postgres:5432/fraud_db"
    
    def read_streaming_transactions(
        self, 
        days: int = 7
    ) -> DataFrame:
        """Lê dados de streaming dos últimos N dias"""
        cutoff = datetime.now() - timedelta(days=days)
        
        return self.spark.read \
            .jdbc(
                url=self.postgres_url,
                table="fraud_detection.transactions_streaming",
                properties={"user": "fraud_user", "password": "pass"}
            ) \
            .filter(f"created_at > '{cutoff}'")
    
    def read_batch_transactions(
        self, 
        years: int = 2
    ) -> DataFrame:
        """Lê dados históricos de batch"""
        cutoff = datetime.now() - timedelta(days=365*years)
        
        return self.spark.read \
            .jdbc(
                url=self.postgres_url,
                table="fraud_detection.transactions_batch",
                properties={"user": "fraud_user", "password": "pass"}
            ) \
            .filter(f"created_at > '{cutoff}'")
    
    def read_all_transactions(self) -> DataFrame:
        """Lê e une streaming + batch"""
        streaming = self.read_streaming_transactions()
        batch = self.read_batch_transactions()
        
        return streaming.union(batch) \
            .dropDuplicates(["transaction_id"]) \
            .cache()
    
    def write_streaming(self, df: DataFrame) -> None:
        """Escreve dados de streaming"""
        df.write \
            .jdbc(
                url=self.postgres_url,
                table="fraud_detection.transactions_streaming",
                mode="append",
                properties={"user": "fraud_user", "password": "pass"}
            )
    
    def write_batch(self, df: DataFrame) -> None:
        """Escreve dados de batch"""
        # Limpar dados antigos antes de inserir
        self.spark.sql("""
            DELETE FROM fraud_detection.transactions_batch
            WHERE created_at < NOW() - INTERVAL '2 years'
        """)
        
        df.write \
            .jdbc(
                url=self.postgres_url,
                table="fraud_detection.transactions_batch",
                mode="append",
                properties={"user": "fraud_user", "password": "pass"}
            )
```

### Uso

```python
# streaming_to_postgres.py
from data_layer.transactions import TransactionDataLayer

spark = SparkSession.builder.appName("Streaming").getOrCreate()
data_layer = TransactionDataLayer(spark)

# Processar e escrever
df_processed = apply_fraud_rules(df_streaming)
data_layer.write_streaming(df_processed)

# gold_from_streaming.py
df_all = data_layer.read_all_transactions()
df_summary = df_all.groupBy("customer_id").agg(...)
df_summary.write.mode("append").parquet("s3a://fraud-data/gold/summary")
```

---

## ✅ CHECKLIST DE IMPLEMENTAÇÃO

### PostgreSQL
- [ ] Criar `transactions_streaming`
- [ ] Criar `transactions_batch`
- [ ] Criar VIEW `transactions`
- [ ] Criar índices
- [ ] Testar INSERT em streaming
- [ ] Testar INSERT em batch
- [ ] Testar UNION VIEW

### Spark Jobs
- [ ] Modificar `streaming_to_postgres.py`
- [ ] Modificar `batch_postgres_from_gold.py`
- [ ] Criar `data_layer/transactions.py`
- [ ] Atualizar `gold_from_streaming.py`
- [ ] Atualizar `gold_from_batch.py`

### MinIO
- [ ] Validar caminhos separados (já OK)
- [ ] Criar helpers (abstração)
- [ ] Testar leitura unificada

### Testes
- [ ] Test 1: Streaming isoladamente
- [ ] Test 2: Batch isoladamente
- [ ] Test 3: Ambos em paralelo
- [ ] Test 4: Integridade de dados
- [ ] Test 5: Performance queries

---

## 🎯 CONCLUSÃO

Esta estratégia é **EXCELENTE** porque:

✅ Resolve todos os conflitos  
✅ Mantém histórico completo  
✅ Rastreável (sabe origem dos dados)  
✅ Flexível (pode mudar cada um independentemente)  
✅ Escalável (adicionar novas origens é fácil)  

⚠️ Com cuidado com:
- Sincronização de schema
- Limpeza de dados antigos
- Performance de queries (use materialized views)

**Próximo passo:** Implementar PostgreSQL (FASE 1) e depois DRY Pattern! 🚀

