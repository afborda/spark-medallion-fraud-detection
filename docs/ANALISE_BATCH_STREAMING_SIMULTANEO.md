# 🔍 ANÁLISE: EXECUTAR BATCH E STREAMING JUNTOS

**Data:** 15/01/2026  
**Status:** ✅ POSSÍVEL COM OBSERVAÇÕES IMPORTANTES

---

## 📋 RESUMO EXECUTIVO

**Resposta:** ✅ **SIM, é possível rodar batch e streaming simultaneamente**, PORÉM com **cuidados importantes** relacionados a:

1. ⚠️ **Conflitos de escrita em MinIO** (Bronze/Silver/Gold)
2. ⚠️ **Conflitos de escrita em PostgreSQL**
3. ⚠️ **Limites de recursos Spark**
4. ⚠️ **Ordem de execução crítica**

---

## 🏗️ ARQUITETURA ATUAL

### Fluxos Atuais

```
STREAMING (EM EXECUÇÃO):
┌─────────────┐
│   KAFKA     │ (10 tx/seg contínuo)
└──────┬──────┘
       ▼
  streaming_to_postgres.py  (RODANDO ➡️ Kafka → PostgreSQL DIRETO)
       │
       └─────► transactions (append)
       └─────► fraud_alerts (append)

BATCH (DISPONÍVEL - NÃO ATIVO):
┌─────────────────┐
│  MinIO /raw     │ (dados históricos)
└────────┬────────┘
         ▼
   batch_bronze_from_raw.py
         ▼
   batch_silver_from_bronze.py
         ▼
   batch_gold_from_silver.py
         ▼
   batch_postgres_from_gold.py
         │
         └─────► PostgreSQL (overwrite)
```

---

## ⚠️ ANÁLISE DE CONFLITOS

### 1️⃣ CAMADA MINIO (Bronze/Silver/Gold)

#### ✅ STATUS: SEM CONFLITO

**Por quê?**
- **Streaming** escreve em:
  - `s3a://fraud-data/streaming/bronze/transactions`
  - `s3a://fraud-data/streaming/silver/transactions`
  - `s3a://fraud-data/streaming/gold/*`

- **Batch** escreve em:
  - `s3a://fraud-data/bronze/batch/transactions`
  - `s3a://fraud-data/silver/batch/transactions`
  - `s3a://fraud-data/gold/batch/*`

**Conclusão:** ✅ Caminhos **completamente diferentes**. Sem conflito!

```
MinIO Structure:
fraud-data/
├── streaming/           ✅ STREAMING usa isso
│   ├── bronze/
│   ├── silver/
│   ├── gold/
│   └── checkpoints/
├── bronze/              ✅ BATCH usa isso
│   └── batch/
├── silver/
│   └── batch/
└── gold/
    └── batch/
```

---

### 2️⃣ CAMADA POSTGRESQL

#### ⚠️ STATUS: CONFLITO CRÍTICO

**Problemas:**

1. **Streaming** escreve em `transactions` com `.append()`
   ```
   streaming_to_postgres.py:
   - outputMode("append")
   - Escreve CONTINUAMENTE
   ```

2. **Batch** escreve em `transactions` com `.mode("overwrite")`
   ```
   batch_postgres_from_gold.py:
   - mode("overwrite")
   - DELETA TUDO e reescreve
   ```

3. **CENÁRIO PROBLEMÁTICO:**
   ```
   T=0:  Streaming inserindo → INSERT 100 txs
   T=5:  Batch começa → DELETE ALL tables
   T=6:  Batch INSERT 10.000 txs históricos
   T=10: Streaming tenta inserir → CONFLITO!
         (Checkpoint pode estar desatualizado)
   ```

### Tipo de Erro Esperado:
```
PsycopgError: Deadlock detected
ou
Exception in thread: Column size mismatch
ou
Data consistency issue: Checkpoint ahead of actual data
```

---

### 3️⃣ CHECKPOINTS (Streaming)

#### ⚠️ STATUS: CONFLITO MÉDIO

**Problema:**
```
streaming_to_postgres.py usa checkpoint em:
  /tmp/streaming_checkpoints/postgres

Se batch REESCREVER as tabelas PostgreSQL:
  - Checkpoint continua apontando para "offset 5000"
  - Mas PostgreSQL foi TRUNCADO
  - Dados "5001-5999" não existem mais
  - Streaming tenta INSERT data que já não existe
  → Possível duplicação ou inconsistência
```

---

### 4️⃣ LIMITES DE RECURSO

#### ⚠️ STATUS: CONFLITO MÉDIO

**Recursos Disponíveis:**
- **Spark Master:** 2 cores, 2GB
- **3 Workers:** 2 cores cada = 6 cores, 6GB total
- **Streaming:** 4 cores alocados (executores + driver)
- **Batch:** Precisa de 4+ cores

**Cenário:**
```
Streaming rodando:  4 cores em uso
Batch começa:      Tenta alocar 4+ cores
Resultado:         CONTENÇÃO por CPU/Memória

Erro esperado:
  Initial job has not accepted any resources after 120s
  ou
  OutOfMemoryError: Java heap space
```

---

## 🎯 RECOMENDAÇÕES POR CENÁRIO

### CENÁRIO 1: Batch Noturno (RECOMENDADO ✅)

**Como fazer:**
```
20:00 - STOP streaming_to_postgres.py
20:05 - Rodar batch completo:
        - batch_bronze_from_raw
        - batch_silver_from_bronze
        - batch_gold_from_silver
        - batch_postgres_from_gold
21:00 - Batch termina
21:05 - START streaming_to_postgres.py
```

**Vantagens:**
✅ Zero conflito  
✅ Batch pode usar 100% dos recursos  
✅ Streaming tem dados históricos atualizados  
✅ Nenhum erro de concorrência  

**Desvantagens:**
❌ Janela de 1 hora sem streaming  
❌ Alertas reais podem ser perdidos (se Kafka tiver retenção < 1 hora)  

**Implementação:**
```bash
#!/bin/bash
# stop_streaming_and_run_batch.sh

echo "⏹️  Parando streaming..."
pkill -f "streaming_to_postgres.py"
sleep 10

echo "🔄 Rodando batch..."
bash scripts/run_batch_full.sh

echo "▶️  Reiniciando streaming..."
nohup python /opt/streaming_to_postgres.py &

echo "✅ Ciclo completo concluído"
```

---

### CENÁRIO 2: Batch Paralelo (POSSÍVEL - COM CUIDADOS ⚠️)

**Como fazer:**
```
streaming_to_postgres.py roda sempre
batch roda em HORÁRIOS DIFERENTES
   (ex: batch noturno, streaming diurno intenso)
```

**MODIFICAÇÕES OBRIGATÓRIAS:**

#### 2.1 Mudar PostgreSQL para APPEND em batch

```python
# Antes (ERRADO):
df_gold.write.mode("overwrite").jdbc(...)

# Depois (CERTO):
df_gold.write.mode("append").jdbc(...)
```

**Problema:** Histórico acumula, sem truncate  
**Solução:** Usar trigger `DELETE WHERE date < X` antes do append

#### 2.2 Usar tabelas SEPARADAS

**Opção A: Tabelas por fonte**
```sql
transactions_streaming    (INSERTs do streaming)
transactions_batch        (INSERTs do batch)

-- View que une:
CREATE VIEW transactions AS
SELECT * FROM transactions_streaming
UNION ALL
SELECT * FROM transactions_batch;
```

**Opção B: Particionamento por data**
```sql
transactions_2025_01_15    (data do dia)
transactions_historical   (dados antigos)

-- Batch escreve em historical
-- Streaming escreve em 2025_01_15
```

#### 2.3 Usar UPSERT em vez de overwrite

```python
# Se PostgreSQL suportar (usar SQL):
INSERT INTO transactions (...) 
VALUES (...)
ON CONFLICT (transaction_id) DO UPDATE SET
  risk_level = EXCLUDED.risk_level,
  fraud_score = EXCLUDED.fraud_score
WHERE updated_at < EXCLUDED.updated_at;
```

---

### CENÁRIO 3: Ignor Batch (NÃO RECOMENDADO ❌)

```
"Streaming já está funcionando bem,
 por que adicionar batch?"
```

**Problema:** Não há reprocessamento histórico completo  
**Solução:** Se realmente não precisa, está OK deixar só streaming

---

## 🔧 TESTE PRÁTICO RECOMENDADO

Se quer confirmar se funciona, faça este teste:

### Passo 1: Verify estrutura de dados

```bash
# Verificar caminhos diferentes no MinIO
docker exec fraud_minio mc ls fraud-data/

# Deve mostrar:
# s3/fraud-data/streaming/   (streaming data)
# s3/fraud-data/bronze/       (batch data)
# s3/fraud-data/silver/
# s3/fraud-data/gold/
```

### Passo 2: Rodar batch enquanto streaming ativo

```bash
# Terminal 1: Streaming rodando (já está)
# Terminal 2: Rodar batch

cd /home/ubuntu/Estudos/1_projeto_bank_Fraud_detection_data_pipeline

# Monitorar recursos
watch -n 5 'docker stats fraud_spark_master --no-stream | grep CONTAINER'

# Rodar batch em paralelo
docker exec -d fraud_spark_master bash -c \
  'nohup /opt/spark/bin/spark-submit \
  --master spark://spark-master:7077 \
  --executor-memory 1g \
  --total-executor-cores 2 \
  /opt/batch_bronze_from_raw.py > /tmp/batch-bronze.log 2>&1'

# Monitorar saída
tail -f /tmp/batch-bronze.log
```

### Passo 3: Verificar PostgreSQL

```bash
# Ver transações inseridas por streaming
docker exec fraud_postgres psql -U fraud_user -d fraud_db \
  -c "SELECT COUNT(*) as streaming_count, MAX(event_time) 
      FROM transactions 
      WHERE source = 'streaming';"

# Se rodar batch, ver histórico também
docker exec fraud_postgres psql -U fraud_user -d fraud_db \
  -c "SELECT COUNT(*) as batch_count, MAX(event_time) 
      FROM transactions 
      WHERE source = 'batch';"
```

---

## 📊 MATRIZ DE DECISÃO

| Requisito | Cenário 1 (Noturno) | Cenário 2 (Paralelo) | Cenário 3 (Só Streaming) |
|-----------|----|----|---|
| **Latência de alertas** | ❌ (1h sem alertas) | ✅ (contínuo) | ✅ (contínuo) |
| **Dados históricos atualizados** | ✅ (diário) | ✅ (contínuo) | ❌ (nunca) |
| **Complexidade** | ✅ (simples) | ⚠️ (média) | ✅ (simples) |
| **Recurso Spark** | ✅ (100%) | ⚠️ (compartilhado) | ✅ (streaming só) |
| **Conflito PostgreSQL** | ✅ (não) | ⚠️ (sim, mitigado) | ✅ (não) |
| **Custo operacional** | ✅ (baixo) | ⚠️ (médio) | ✅ (baixo) |
| **Para seu projeto** | ⭐⭐⭐ MELHOR | ⭐⭐ OK | ⭐ Básico |

---

## 🚀 RECOMENDAÇÃO FINAL

### PARA SEU PROJETO:

**Use Cenário 1 (Batch Noturno) + DRY Pattern**

**Por quê?**
1. ✅ Zero complexidade de conflitos
2. ✅ Ambos (batch e streaming) usam mesmas regras (`rules/fraud_detection.py`)
3. ✅ Histórico sempre atualizado
4. ✅ Recursos otimizados
5. ✅ Fácil de debugar

**Implementação:**

```
Arquivos a criar:
├── scripts/
│   ├── batch_runner.sh      # Executa batch completo
│   └── streaming_runner.sh  # Executa streaming
├── rules/                   # COMPARTILHADO ✅
│   ├── fraud_detection.py
│   └── transformations.py
└── airflow/dags/           # Orquestração (opcional)
    └── batch_streaming_schedule.py
```

**Schedule Sugerido:**
```
Streaming: Rodando 24/7
Batch:     Rodar todo dia às 23:00
           (Duração: ~1 hora)
```

---

## 📝 CHECKLIST DE IMPLEMENTAÇÃO

- [ ] Confirmar caminhos MinIO separados (streaming/ vs batch/)
- [ ] Confirmar PostgreSQL escrita sem conflito
- [ ] Criar pasta `rules/` com lógica compartilhada
- [ ] Testar batch com streaming parado
- [ ] Testar batch com streaming ativo (monitorar recursos)
- [ ] Implementar script de parada/reinício automático
- [ ] Configurar Airflow com schedule (opcional)
- [ ] Documentar SLAs (alertas, latência, histórico)

---

## 🔗 PRÓXIMOS PASSOS

1. **Implementar DRY Pattern** → `rules/fraud_detection.py`
2. **Criar script batch** → `scripts/batch_runner.sh`
3. **Alinhar regras** → Streaming + Batch usam mesmas flags
4. **Testar isoladamente** → Batch rodar sozinho primeiro
5. **Testar simultaneamente** → Com monitoramento de recursos
6. **Orquestrar com Airflow** → Schedule automático

---

**Conclusão:** ✅ É possível sim! A chave é separar fluxos de dados e usar schedule apropriado.
