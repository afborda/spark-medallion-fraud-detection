# ✅ STATUS DO SISTEMA - FRAUD DETECTION PIPELINE

**Última atualização:** 15/01/2026

---

## 📊 INFRAESTRUTURA ATIVA

### Containers em Execução
| Serviço | Status | Função |
|---------|--------|--------|
| Spark Master | ✅ Ativo | Coordenação cluster Spark |
| Spark Worker 1 | ✅ Ativo | Processamento (2 cores, 2GB) |
| Spark Worker 2 | ✅ Ativo | Processamento (2 cores, 2GB) |
| Spark Worker 3 | ✅ Ativo | Processamento (2 cores, 2GB) |
| Kafka | ✅ Ativo | Event streaming |
| Zookeeper | ✅ Ativo | Coordenação Kafka |
| PostgreSQL 16 | ✅ Ativo | Data warehouse |
| MinIO | ✅ Ativo | Object storage (S3-compatible) |
| Metabase | ✅ Ativo | Business Intelligence |
| Fraud Generator | ✅ Ativo | Gerador de transações |

**Total de recursos Spark:** 6 cores, 6GB RAM

---

## 🔄 SPARK STREAMING (TEMPO REAL)

### Status Atual
- **Status:** RODANDO ✅
- **Executores ativos:** 3 de 3
- **Intervalo de processamento:** 10 segundos
- **Checkpoint:** `/tmp/streaming_checkpoints/postgres`

### Configuração
```bash
spark-submit \
  --master spark://spark-master:7077 \
  --executor-memory 1g \
  --total-executor-cores 4 \
  --driver-memory 512m \
  --conf spark.driver.host=spark-master \
  --conf spark.driver.bindAddress=0.0.0.0 \
  /opt/streaming_to_postgres.py
```

### Pipeline de Dados
```
Kafka (fraud_generator) → Spark Streaming → PostgreSQL
    10 tx/s               micro-batches        transactions + fraud_alerts
```

---

## 📈 DADOS PROCESSADOS

### Streaming (Tempo Real)
- **Transações processadas:** 16.000+ transações
- **Alertas de fraude:** 300+ alertas
- **Taxa de fraude:** ~2%
- **Última atualização:** Contínua (a cada 10s)

### Batch (Histórico)
- **Transações carregadas:** 805.305 transações
- **Período:** Dados históricos
- **Tabela:** `batch_transactions`

---

## 🌐 ACESSOS

| Serviço | URL | Porta |
|---------|-----|-------|
| Spark Master UI | https://spark.abnerfonseca.com.br | 443 (SSL) |
| Metabase | https://metabase.abnerfonseca.com.br | 443 (SSL) |
| PostgreSQL | localhost:5432 | 5432 |
| Kafka | localhost:9092 | 9092 |
| MinIO Console | http://localhost:9001 | 9001 |

---

## 🔧 COMANDOS ÚTEIS

### Iniciar Sistema
```bash
./scripts/startup.sh
```

### Verificar Status
```bash
docker ps
docker exec fraud_postgres psql -U fraud_user -d fraud_db -c "SELECT COUNT(*) FROM transactions;"
```

### Ver Logs do Streaming
```bash
docker exec fraud_spark_master tail -f /tmp/spark-stream.log
```

### Reiniciar Streaming Job
```bash
# Parar
docker exec --user root fraud_spark_master pkill -f 'streaming_to_postgres.py'

# Iniciar
./scripts/startup.sh
```

---

## 📝 REFERÊNCIAS

- [Arquitetura](ARQUITETURA_COMPLETA.md)
- [Regras de Fraude](REGRAS_FRAUDE.md)
- [Guia Kafka](KAFKA_COMPLETE_GUIDE.md)
- [Guia Metabase](METABASE_GUIA_RAPIDO.md)
