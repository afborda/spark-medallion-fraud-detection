# ⚡ QUICK START - 5 Minutos para Começar

**Status:** ✅ Sistema 100% pronto  
**Tempo de leitura:** 3 minutos  
**Tempo para rodar:** 2 minutos  

---

## 🚀 Passo 1: Copiar o Comando

```bash
cd /home/ubuntu/Estudos/1_projeto_bank_Fraud_detection_data_pipeline && docker-compose up
```

## ⏳ Passo 2: Aguardar (2-3 minutos)

Você verá algo assim:

```
✅ Containers iniciando...
   fraud_kafka ✅
   fraud_zookeeper ✅
   fraud_postgres ✅
   fraud_spark_master ✅
   fraud_spark_worker_1 ✅
   fraud_spark_worker_2 ✅
   fraud_spark_worker_3 ✅
   fraud_generator ✅
   fraud_metabase ✅

📋 fraud_generator conectando ao Kafka...
   (pode demorar 8-10 segundos)
   Retry 1/30... retrying in 1.2s
   Retry 2/30... retrying in 2.3s
   Retry 3/30... retrying in 4.1s
   ✅ Connected to Kafka!

📊 Streaming transactions...
   Events: 1,000 | Rate: 10/s | Errors: 0
   Events: 2,000 | Rate: 10/s | Errors: 0
   ...
```

## ✅ Passo 3: Validar

Em outro terminal:

```bash
# Ver transações no banco
docker exec fraud_postgres psql -U fraud_user -d fraud_db -c \
  "SELECT COUNT(*) as total FROM transactions_streaming_staging;"
```

Esperado: Número crescente de transações

## 🎉 Pronto!

Sistema está rodando e streamando fraudes em tempo real.

---

## 📚 Próxima Leitura

- Quer mais detalhes? Leia **[RELATORIO_FINAL_PT-BR.md](RELATORIO_FINAL_PT-BR.md)**
- Quer entender tudo? Leia **[INDICE_DOCUMENTACAO.md](INDICE_DOCUMENTACAO.md)**

---

## ⚠️ Se algo der errado

```bash
# Limpar e recomeçar
docker-compose down -v
docker-compose up

# Ver logs
docker logs fraud_generator | tail -50
```

---

**Feitops 2>&1 | grep -E "Name|fraud" | head -20* 🚀 Seu sistema de detecção de fraude está rodando.
