# 🎯 GUIA RÁPIDO: PRÓXIMOS PASSOS

> **Status:** PostgreSQL está pronto ✅  
> **Tempo estimado para concluir:** 3 semanas (3 fases)

---

## ✅ O QUE JÁ ESTÁ FEITO

```sql
fraud_data.transactions_streaming   ✅ Criada
fraud_data.transactions_batch       ✅ Criada
fraud_data.transactions (VIEW)      ✅ Criada
```

**Verificar:**
```bash
docker exec fraud_postgres psql -U fraud_user -d fraud_db -c "
SELECT 'Streaming' as table_name, COUNT(*) as records FROM fraud_data.transactions_streaming
UNION ALL
SELECT 'Batch' as table_name, COUNT(*) as records FROM fraud_data.transactions_batch
UNION ALL  
SELECT 'VIEW' as table_name, COUNT(*) as records FROM fraud_data.transactions;"
```

---

## 🚀 FASE 1: MODIFICAR JOBS SPARK (1-2 DIAS)

### 1️⃣ Arquivo: `spark/jobs/streaming/streaming_to_postgres.py`

**Localizar:** A seção que escreve em PostgreSQL

```python
# BUSCAR ESTA LINHA:
.option("dbtable", "public.transactions") \
```

**Substituir por:**
```python
.option("dbtable", "fraud_data.transactions_streaming") \
```

**Verificação:**
```bash
# Depois de rodar o streaming job, verificar:
docker exec fraud_postgres psql -U fraud_user -d fraud_db -c "
SELECT COUNT(*) as streaming_records FROM fraud_data.transactions_streaming 
WHERE source = 'streaming';"
```

---

### 2️⃣ Arquivo: `spark/jobs/production/batch_postgres_from_gold.py`

**Localizar:** A seção que escreve em PostgreSQL

```python
# ANTES:
df.write \
    .format("jdbc") \
    .option("dbtable", "public.transactions") \
    .mode("overwrite") \
    .save()
```

**Substituir por:**
```python
# Limpar dados antigos (> 2 anos)
spark.sql("""
    DELETE FROM fraud_data.transactions_batch
    WHERE event_time < DATE_ADD(CURRENT_DATE(), -730)
""")

# Inserir novos dados
df.write \
    .format("jdbc") \
    .option("dbtable", "fraud_data.transactions_batch") \
    .option("url", "jdbc:postgresql://postgres:5432/fraud_db") \
    .option("user", "fraud_user") \
    .option("password", "fraud_password") \
    .mode("append") \
    .save()
```

**Verificação:**
```bash
# Depois de rodar o batch job, verificar:
docker exec fraud_postgres psql -U fraud_user -d fraud_db -c "
SELECT COUNT(*) as batch_records FROM fraud_data.transactions_batch 
WHERE source = 'batch';"
```

---

## 📦 FASE 2: CRIAR DATA LAYER (2-3 DIAS)

### 1️⃣ Criar: `data_layer/__init__.py`

```python
from .transactions import TransactionDataLayer

__all__ = ["TransactionDataLayer"]
```

---

### 2️⃣ Criar: `data_layer/transactions.py`

**Copiar código completo de:**  
[docs/VISUALIZACAO_SEPARACAO.md](../docs/VISUALIZACAO_SEPARACAO.md#-python-data-layer-completo)

**Classe principal:**
```python
class TransactionDataLayer:
    def read_streaming_transactions(self, days: int = 7) -> DataFrame
    def read_batch_transactions(self, years: int = 2) -> DataFrame
    def read_all_transactions(self) -> DataFrame
    def write_streaming(self, df: DataFrame) -> None
    def write_batch(self, df: DataFrame) -> None
```

---

### 3️⃣ Atualizar jobs para usar Data Layer

**Em:** `spark/jobs/streaming/streaming_to_postgres.py`

```python
from data_layer import TransactionDataLayer

# Criar instância
data_layer = TransactionDataLayer(spark)

# Em vez de .write.jdbc(...), usar:
data_layer.write_streaming(df_processed)
```

**Em:** `spark/jobs/production/batch_postgres_from_gold.py`

```python
from data_layer import TransactionDataLayer

# Criar instância
data_layer = TransactionDataLayer(spark)

# Em vez de .write.jdbc(...), usar:
data_layer.write_batch(df_processed)
```

**Verificação:**
```bash
# Testar que lê dados unificados:
docker exec fraud_postgres psql -U fraud_user -d fraud_db -c "
SELECT source, COUNT(*) 
FROM fraud_data.transactions 
GROUP BY source;"
```

---

## 🔄 FASE 3: DRY PATTERN - SHARED RULES (3-4 DIAS)

### 1️⃣ Criar: `spark/rules/__init__.py`

```python
from .fraud_detection import (
    apply_fraud_detection_rules,
    calculate_fraud_score,
    apply_all_flags
)

__all__ = [
    "apply_fraud_detection_rules",
    "calculate_fraud_score", 
    "apply_all_flags"
]
```

---

### 2️⃣ Criar: `spark/rules/fraud_detection.py`

**Mover código compartilhado:**

```python
from pyspark.sql import DataFrame
from pyspark.sql.functions import (
    col, when, abs, datediff, unix_timestamp, 
    window, count, avg, max as spark_max
)

def apply_all_flags(df: DataFrame) -> DataFrame:
    """Aplicar TODAS as flags (idêntico em streaming e batch)"""
    return df \
        .withColumn("is_pix_new_beneficiary", ...) \
        .withColumn("is_high_value", ...) \
        .withColumn("is_high_velocity", ...) \
        .withColumn("is_location_jump", ...) \
        # ... mais flags

def calculate_fraud_score(df: DataFrame) -> DataFrame:
    """Calcular score de fraude (idêntico em streaming e batch)"""
    return df \
        .withColumn("fraud_score", ...) \
        .withColumn("fraud_score_additional", ...)

def apply_fraud_detection_rules(df: DataFrame) -> DataFrame:
    """Aplicar TODAS as regras de uma vez"""
    df = apply_all_flags(df)
    df = calculate_fraud_score(df)
    return df.withColumn(
        "risk_level",
        when(col("fraud_score") >= 80, "CRITICAL")
        .when(col("fraud_score") >= 60, "HIGH")
        .when(col("fraud_score") >= 40, "MEDIUM")
        .when(col("fraud_score") >= 20, "LOW")
        .otherwise("NORMAL")
    )
```

---

### 3️⃣ Atualizar jobs para usar shared rules

**Em:** `spark/jobs/streaming/streaming_to_postgres.py`

```python
# ANTES:
df = df \
    .withColumn("is_pix_new_beneficiary", ...) \
    .withColumn("fraud_score", ...) \
    ...

# DEPOIS:
from spark.rules import apply_fraud_detection_rules

df = apply_fraud_detection_rules(df)
```

**Em:** `spark/jobs/production/batch_silver_from_bronze.py`

```python
# Igual:
from spark.rules import apply_fraud_detection_rules

df = apply_fraud_detection_rules(df)
```

**Verificação:**
```bash
# Testar que ambos usam mesma lógica
# Executar ambos jobs e comparar schema:
docker exec fraud_postgres psql -U fraud_user -d fraud_db -c "
SELECT source, AVG(fraud_score) as avg_score, COUNT(*) as count
FROM fraud_data.transactions
GROUP BY source;"
```

---

## 📊 CHECKLIST DE IMPLEMENTAÇÃO

### Fase 1: Spark Jobs
- [ ] Modificar `streaming_to_postgres.py` (opção dbtable)
- [ ] Modificar `batch_postgres_from_gold.py` (modo append + cleanup)
- [ ] Testar que streaming insere em `transactions_streaming`
- [ ] Testar que batch insere em `transactions_batch`
- [ ] Testar que VIEW unifica dados
- [ ] Verificar que `source` field identifica origem

### Fase 2: Data Layer
- [ ] Criar `data_layer/__init__.py`
- [ ] Criar `data_layer/transactions.py` (copiar classe)
- [ ] Atualizar `streaming_to_postgres.py` para usar DataLayer
- [ ] Atualizar `batch_postgres_from_gold.py` para usar DataLayer
- [ ] Testar `read_all_transactions()` retorna dados unificados
- [ ] Verificar performance (se lento, criar MATERIALIZED VIEW)

### Fase 3: DRY Pattern
- [ ] Criar `spark/rules/__init__.py`
- [ ] Criar `spark/rules/fraud_detection.py` (mover código)
- [ ] Atualizar `streaming_to_postgres.py` para importar rules
- [ ] Atualizar `batch_silver_from_bronze.py` para importar rules
- [ ] Remover código duplicado de ambos jobs
- [ ] Testar que ambos produzem mesmos resultados

---

## 🔧 DICAS DE IMPLEMENTAÇÃO

### Debugging: Verificar dados em tempo real
```bash
# Ver últimos registros de streaming
docker exec fraud_postgres psql -U fraud_user -d fraud_db -c "
SELECT transaction_id, event_time, risk_level, source 
FROM fraud_data.transactions_streaming 
ORDER BY event_time DESC LIMIT 5;"

# Ver últimos registros de batch
docker exec fraud_postgres psql -U fraud_user -d fraud_db -c "
SELECT transaction_id, event_time, risk_level, source 
FROM fraud_data.transactions_batch 
ORDER BY event_time DESC LIMIT 5;"

# Ver por source (debug source field)
docker exec fraud_postgres psql -U fraud_user -d fraud_db -c "
SELECT source, COUNT(*) as count, 
       AVG(fraud_score) as avg_score,
       MAX(fraud_score) as max_score
FROM fraud_data.transactions
GROUP BY source;"
```

### Performance: Se VIEW fica lenta
```bash
# Criar MATERIALIZED VIEW (cache de 1 hora)
docker exec fraud_postgres psql -U fraud_user -d fraud_db -c "
CREATE MATERIALIZED VIEW fraud_data.transactions_materialized AS
SELECT * FROM fraud_data.transactions;

CREATE INDEX idx_mat_source ON fraud_data.transactions_materialized(source);
"

# Atualizar a cada hora
# (adicionar ao cron): 0 * * * * psql -c "REFRESH MATERIALIZED VIEW fraud_data.transactions_materialized;"
```

### Problemas: Se não conseguir inserir
```bash
# Verificar permissões
docker exec fraud_postgres psql -U fraud_user -d fraud_db -c "
SELECT * FROM information_schema.role_table_grants 
WHERE grantee='fraud_user' AND table_name LIKE 'transactions%';"

# Dar permissão se necessário
docker exec fraud_postgres psql -U fraud_user -d fraud_db -c "
GRANT INSERT ON fraud_data.transactions_streaming TO fraud_user;
GRANT INSERT, DELETE ON fraud_data.transactions_batch TO fraud_user;
"
```

---

## 📚 DOCUMENTAÇÃO PARA REFERÊNCIA

| Arquivo | Conteúdo |
|---------|----------|
| [VISUALIZACAO_SEPARACAO.md](../docs/VISUALIZACAO_SEPARACAO.md) | Diagramas + SQL completo + Python classes |
| [IMPLEMENTACAO_SEPARACAO_CONCLUIDA.md](../docs/IMPLEMENTACAO_SEPARACAO_CONCLUIDA.md) | Implementação executada (Phase 1-4) |
| [ARQUITETURAS_DATA_STREAMING.md](../docs/ARQUITETURAS_DATA_STREAMING.md) | Padrões arquiteturais (Lambda, Kappa, etc) |

---

## 💡 RESUMO FINAL

**Antes:** 1 tabela → conflito garantido  
**Depois:** 2 tabelas + VIEW → 0 conflito

```
Streaming → transactions_streaming (INSERT 24/7)
Batch → transactions_batch (DELETE + INSERT 1x/dia)
VIEW → transactions (UNION unificada)
Apps → Consultam VIEW (transparente)
```

🎉 **Arquitetura pronta para ser productionizada!**

