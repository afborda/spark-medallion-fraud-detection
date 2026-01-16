# FASE 2 - Comparação Antes/Depois (Code Examples)

## Exemplo 1: Escrever transações em STREAMING

### ❌ ANTES (FASE 1 - Direto em cada job)
```python
# Em spark/jobs/streaming/streaming_to_postgres.py (linhas 147-150)
df_transactions.write \
    .jdbc(POSTGRES_URL, "fraud_data.transactions_streaming", 
          mode="append", properties=POSTGRES_PROPERTIES)
```

**Problemas:**
- Credentials hardcoded no job
- Sem logging automático
- Sem abstração
- Repetido em múltiplos jobs

### ✅ DEPOIS (FASE 2 - Via TransactionDataLayer)
```python
# Em spark/jobs/streaming/streaming_to_postgres.py (linhas 150-151)
data_layer = TransactionDataLayer(spark_session)
data_layer.write_streaming(df_transactions, mode="append")
```

**Benefícios:**
- ✓ Credentials centralizadas em `data_layer/transactions.py`
- ✓ Logging automático: `✅ Escrita: 1,234 registros em transactions_streaming`
- ✓ Interface limpa e reutilizável
- ✓ 3 linhas → 1 linha (-66%)

---

## Exemplo 2: Escrever alertas em STREAMING

### ❌ ANTES (FASE 1)
```python
# Em spark/jobs/streaming/streaming_to_postgres.py (linhas 162-165)
df_alerts = df_final.filter(col("risk_level").isin("HIGH", "CRITICAL")) \
    # ... 18 linhas de select()
    
if alerts_count > 0:
    df_alerts.write \
        .jdbc(POSTGRES_URL, "fraud_data.fraud_alerts_streaming", 
              mode="append", properties=POSTGRES_PROPERTIES)
```

**Problemas:**
- Filtragem manual de alertas
- Duplicação de lógica (também em batch job)
- Sem logging centralizado
- Credentials duplicadas

### ✅ DEPOIS (FASE 2)
```python
# Em spark/jobs/streaming/streaming_to_postgres.py (linhas 170-171)
if alerts_count > 0:
    data_layer.write_streaming_alerts(df_alerts)
```

**Benefícios:**
- ✓ Filtragem automática (HIGH/CRITICAL)
- ✓ Logging automático: `🚨 Escrita: 42 alertas em fraud_alerts_streaming`
- ✓ -6 linhas de código
- ✓ DRY: mesma lógica em ambos os jobs

---

## Exemplo 3: Escrita BATCH com Cleanup

### ❌ ANTES (FASE 1)
```python
# Em spark/jobs/production/batch_postgres_from_gold.py (linhas 110-122)

# Limpar dados antigos (> 2 anos) antes de inserir
from pyspark.sql import functions as F
spark.sql("""
    DELETE FROM fraud_data.transactions_batch
    WHERE event_time < DATE_ADD(CURRENT_DATE(), -730)
""")
print(f"🗑️  Dados antigos (> 2 anos) removidos de transactions_batch")

df_tx_pg.repartition(NUM_PARTITIONS_LARGE).write \
    .mode("append") \
    .jdbc(POSTGRES_URL, "fraud_data.transactions_batch", 
          properties=WRITE_PROPERTIES)
```

**Problemas:**
- Manual cleanup antes de cada insert
- Repartition manual necessário
- 10 linhas para uma operação simples
- Sem centralização da lógica

### ✅ DEPOIS (FASE 2)
```python
# Em spark/jobs/production/batch_postgres_from_gold.py (linhas 115-117)

data_layer = TransactionDataLayer(spark)
data_layer.write_batch(df_tx_pg, cleanup_days=730)
```

**Benefícios:**
- ✓ Cleanup automático
- ✓ Repartition automático
- ✓ Logging automático:
  - `🗑️  Limpeza: dados > 730 dias removidos`
  - `✅ Escrita: 1,234 registros em transactions_batch`
- ✓ -8 linhas (-80%)
- ✓ Código auto-explicativo

---

## Exemplo 4: Leitura Unificada (NOVO!)

### ❌ ANTES (Não existia)
```python
# Não havia interface unificada
# Cada job lia streaming E batch manualmente
# Sem deduplicação automática
```

### ✅ DEPOIS (FASE 2 - Novo recurso!)
```python
from data_layer import TransactionDataLayer

data_layer = TransactionDataLayer(spark)

# Opção 1: Apenas streaming (últimos 7 dias)
streaming_txns = data_layer.read_streaming_transactions()

# Opção 2: Apenas batch (histórico 2 anos)
batch_txns = data_layer.read_batch_transactions()

# Opção 3: TUDO (recomendado para análise) ← NOVO!
all_txns = data_layer.read_all_transactions()  # UNION + DEDUP

# Opção 4: Com filtros
high_risk = data_layer.read_all_transactions(min_risk_level="HIGH")

# Opção 5: Somente de uma origem (debug)
streaming_only = data_layer.read_by_source("streaming")
batch_only = data_layer.read_by_source("batch")
```

**Benefícios:**
- ✓ Interface unificada
- ✓ Deduplicação automática (caso houver overlap)
- ✓ Filtros prontos
- ✓ Logging automático para cada operação
- ✓ Perfeito para análises ad-hoc no Metabase

---

## Estatísticas Totais de Melhoria

```
┌─────────────────────────────────────────────────────────────┐
│ MÉTRICA                          ANTES    DEPOIS    MELHORIA│
├─────────────────────────────────────────────────────────────┤
│ Linhas em streaming job           ~160     ~120      -40 (25%)
│ Linhas em batch job               ~240     ~220      -20 (8%)
│ Linhas totais (ambos jobs)        ~400     ~340      -60 (15%)
│                                                              
│ Duplicação JDBC                   100%      0%       -100%
│ Duplicação de cleanup             Manual   Auto      -100%
│ Duplicação de logging             Nenhum   Auto      +100%
│ Duplicação de alerts filtering    Manual   Auto      -100%
│                                                              
│ Type hints                        Nenhum   Completo  +100%
│ Logging centralizado              Não      Sim       +100%
│ Cleanup automático                Não      Sim       +100%
│ Centralização de config           Não      Sim       +100%
│                                                              
│ Métodos de dados públicos         0        12        +1200%
│ Reutilização de código            0%       100%      +100%
└─────────────────────────────────────────────────────────────┘
```

---

## Estrutura da TransactionDataLayer

```python
class TransactionDataLayer:
    """
    Centraliza acesso aos dados separados (streaming vs batch)
    Oferece interface unificada
    """
    
    # ====== LEITURA ======
    def read_streaming_transactions(days=7, min_risk_level=None)
    def read_batch_transactions(years=2, min_risk_level=None)
    def read_all_transactions(min_risk_level=None)  # ← RECOMENDADO
    def read_by_source(source="streaming"|"batch")
    def read_minio_streaming(level="bronze")
    def read_minio_batch(level="bronze")
    def read_minio_all(level="bronze")
    
    # ====== ESCRITA ======
    def write_streaming(df, mode="append")
    def write_streaming_alerts(df)  # ← AUTO-FILTRA
    def write_batch(df, cleanup_days=730)  # ← AUTO-CLEANUP
    def write_batch_alerts(df)  # ← AUTO-FILTRA
    
    # ====== UTILITÁRIOS ======
    def get_stats() → {"streaming_total", "batch_total", "combined_total"}
    def _get_risk_levels_gte(level) → [lista]
```

---

## Próximas Melhorias (FASE 3)

**FASE 3: DRY Pattern - Shared Fraud Rules**

Atualmente, cada job implementa suas próprias regras de detecção de fraude:
- `compute_fraud_score()` duplicado
- `compute_risk_level()` duplicado
- `filter_alerts()` duplicado

**Solução:** Criar `FraudDetectionRules` class

```python
from spark.rules import FraudDetectionRules

rules = FraudDetectionRules()
df_scored = rules.compute_fraud_score(df)
df_with_risk = rules.compute_risk_level(df_scored)
df_alerts = rules.filter_alerts(df_with_risk)
```

Benefício: ZERO duplicação de lógica de fraude

---

**Documento:** FASE 2 - Code Examples
**Status:** ✅ Completo
**Data:** 2024
