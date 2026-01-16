# 🏗️ ARQUITETURAS DE DATA STREAMING - GUIA COMPLETO

## 📚 Metodologias e Padrões do Mercado

Este documento explica como o mercado lida com **código duplicado** entre batch e streaming, baseado em pesquisa de fontes da indústria (O'Reilly, Databricks, Confluent, Martin Fowler).

---

## 🎯 A QUESTÃO PRINCIPAL

**"Devo criar 2 fluxos diferentes (batch e streaming) ou centralizar as regras em um só lugar?"**

O mercado tem **3 arquiteturas principais** para resolver isso:

---

## 1️⃣ LAMBDA ARCHITECTURE (Arquitetura Lambda)

### 📖 O Que É?

Criada por **Nathan Marz** (Twitter/BackType), propõe **dois caminhos paralelos**:
- **Batch Layer** (camada batch): Processa dados históricos com precisão
- **Speed Layer** (camada streaming): Processa dados em tempo real com aproximação
- **Serving Layer** (camada de serviço): Combina os resultados

```
┌─────────────┐
│   DADOS     │
│  ORIGEM     │
└──────┬──────┘
       │
       ├──────────────────┬───────────────────┐
       ▼                  ▼                   ▼
  ┌─────────┐       ┌──────────┐      ┌──────────┐
  │ BATCH   │       │ STREAMING│      │ SERVING  │
  │ LAYER   │───────│  LAYER   │──────│  LAYER   │
  │(Hadoop) │       │  (Storm) │      │ (HBase)  │
  └─────────┘       └──────────┘      └──────────┘
       │                   │                 │
       └───────────────────┴─────────────────┘
                           │
                           ▼
                    📊 DASHBOARDS
```

### ✅ VANTAGENS

1. **Reprocessamento garantido** - Pode reprocessar dados históricos quando código muda
2. **Baixa latência + Alta precisão** - Streaming para rapidez, batch para correção
3. **Fault tolerance** - Falhas em uma layer não afetam a outra

### ❌ DESVANTAGENS (Principais Críticas)

1. **DUPLICAÇÃO DE CÓDIGO** ⚠️ - Jay Kreps (criador do Kafka) critica fortemente:
   - "Implementar a mesma lógica em 2 sistemas distribuídos complexos é exatamente tão doloroso quanto parece"
   - Manter Hadoop (batch) + Storm/Spark (streaming) sincronizados é muito difícil

2. **Complexidade operacional** - Gerenciar 2 sistemas diferentes (frameworks, deploys, debugging)

3. **Abstração vazada** - Frameworks que tentam unificar (como Summingbird do Twitter) ainda vazam complexidade

### 🏢 QUANDO USAR?

✅ Quando você **PRECISA** de:
- Reprocessamento histórico frequente
- Alta precisão em relatórios batch
- Respostas rápidas em streaming
- Equipes separadas para batch e streaming (ex: time de BI + time de real-time)

❌ **NÃO USE** se:
- Você quer simplicidade
- Equipe pequena (manter 2 sistemas é caro)
- Seu caso de uso não exige essa complexidade

---

## 2️⃣ KAPPA ARCHITECTURE (Arquitetura Kappa)

### 📖 O Que É?

Criada por **Jay Kreps** (LinkedIn, Confluent) como **alternativa à Lambda**.

**Princípio:** "Tudo é stream!" - Elimina a batch layer, usa apenas streaming.

```
┌─────────────┐
│   KAFKA     │  (Log reprocessável)
│  (Retenção  │
│   30 dias)  │
└──────┬──────┘
       │
       ├──────────────────┬─────────────────┐
       ▼                  ▼                 ▼
  ┌─────────┐       ┌──────────┐    ┌──────────┐
  │ JOB v1  │       │ JOB v2   │    │ OUTPUT   │
  │(ANTIGO) │       │ (NOVO)   │────│ TABLE v2 │
  └─────────┘       └──────────┘    └──────────┘
       │                               │
       ▼                               ▼
  ┌──────────┐                  📊 DASHBOARDS
  │ OUTPUT   │                    (lendo v2)
  │ TABLE v1 │
  └──────────┘
```

### 🔑 CONCEITO CHAVE: REPROCESSAMENTO

**Como funciona o reprocessamento na Kappa:**

1. Mantém **log completo** no Kafka (ex: 30 dias de dados)
2. Quando o código muda:
   - Inicia **Job v2** (nova versão) lendo do início do log
   - Job v2 escreve em **nova tabela de output**
   - Quando Job v2 alcança tempo real, **switch** para nova tabela
   - Desliga Job v1 e deleta tabela antiga

### ✅ VANTAGENS

1. **UM ÚNICO FRAMEWORK** - Apenas Kafka + processador de streaming (Flink/Kafka Streams)
2. **UM CÓDIGO** - Mesma lógica para histórico e tempo real
3. **Simplicidade operacional** - Um sistema para gerenciar
4. **Reprocessamento eficiente** - Apenas quando código muda (não 24/7 como Lambda)

### ❌ DESVANTAGENS

1. **Requer retenção longa** - Kafka precisa guardar dados históricos (storage caro)
2. **Reprocessamento temporário** - Precisa de 2x recursos durante reprocessamento
3. **Não suporta dados muito antigos** - Limitado pela retenção do Kafka

### 🏢 QUANDO USAR?

✅ **IDEAL** para:
- Janelas de reprocessamento limitadas (< 90 dias)
- Equipes que querem simplicidade
- Casos onde streaming pode ser rápido o suficiente para batch
- Stack moderna (Kafka, Flink, Spark Streaming)

❌ **NÃO USE** se:
- Precisa reprocessar anos de dados históricos
- Já tem infraestrutura batch consolidada

---

## 3️⃣ DRY PATTERN (Don't Repeat Yourself)

### 📖 O Que É?

Padrão de **reutilização de código** entre batch e streaming usando **funções compartilhadas**.

**Princípio:** Separar **lógica de negócio** de **lógica de processamento**.

### 🛠️ IMPLEMENTAÇÃO PRÁTICA

#### **Estrutura de Pastas:**

```
projeto/
├── rules/                          # 🔧 LÓGICA DE NEGÓCIO (COMPARTILHADA)
│   ├── __init__.py
│   ├── fraud_detection.py          # Regras de fraude
│   ├── transformations.py          # Transformações comuns
│   └── scoring.py                  # Cálculo de scores
│
├── batch/                          # 📊 PROCESSAMENTO BATCH
│   ├── bronze_to_silver.py         # Usa rules.*
│   └── silver_to_gold.py
│
├── streaming/                      # ⚡ PROCESSAMENTO STREAMING
│   ├── kafka_to_bronze.py
│   ├── bronze_to_silver.py         # Usa MESMAS rules.*
│   └── silver_to_postgres.py
│
└── config.py                       # Configurações globais
```

#### **Exemplo de Código:**

**rules/fraud_detection.py** (COMPARTILHADO):
```python
"""
REGRAS DE NEGÓCIO - COMPARTILHADAS ENTRE BATCH E STREAMING
"""
from pyspark.sql.functions import col, when

def add_pix_new_beneficiary_flag(df):
    """Flag: PIX para novo beneficiário"""
    return df.withColumn(
        "is_pix_new_beneficiary",
        when(
            (col("type") == "PIX") & (col("new_beneficiary") == True),
            True
        ).otherwise(False)
    )

def add_high_value_flag(df):
    """Flag: Transação de alto valor"""
    return df.withColumn(
        "is_high_value",
        when(col("amount") > 5000, True).otherwise(False)
    )

def add_location_jump_flag(df):
    """Flag: Salto de localização"""
    return df.withColumn(
        "is_location_jump",
        when(col("distance_from_last_txn_km") > 100, True).otherwise(False)
    )

def calculate_fraud_score(df):
    """Calcula fraud score adicional"""
    return df.withColumn(
        "fraud_score_additional",
        (
            when(col("is_pix_new_beneficiary"), 25).otherwise(0) +
            when(col("is_high_value"), 15).otherwise(0) +
            when(col("is_location_jump"), 25).otherwise(0) +
            when(col("is_manual_card_entry"), 10).otherwise(0) +
            when(col("unusual_time") == True, 10).otherwise(0)
        )
    )

def classify_risk_level(df):
    """Classifica nível de risco"""
    return df.withColumn(
        "risk_level",
        when(col("fraud_score_combined") >= 80, "CRITICAL")
        .when(col("fraud_score_combined") >= 60, "HIGH")
        .when(col("fraud_score_combined") >= 40, "MEDIUM")
        .when(col("fraud_score_combined") >= 20, "LOW")
        .otherwise("NORMAL")
    )

# FUNÇÃO PRINCIPAL QUE APLICA TODAS AS REGRAS
def apply_fraud_detection_rules(df):
    """
    Aplica TODAS as regras de detecção de fraude
    USADO POR BATCH E STREAMING
    """
    return (df
        .transform(add_pix_new_beneficiary_flag)
        .transform(add_high_value_flag)
        .transform(add_location_jump_flag)
        .transform(calculate_fraud_score)
        .transform(classify_risk_level)
    )
```

**streaming/bronze_to_silver.py** (USA as regras):
```python
from rules.fraud_detection import apply_fraud_detection_rules

def process_batch(df, batch_id):
    # 1. Limpeza específica de streaming
    df_clean = clean_streaming_data(df)
    
    # 2. APLICA REGRAS COMPARTILHADAS ✅
    df_with_fraud_rules = apply_fraud_detection_rules(df_clean)
    
    # 3. Escreve resultado
    df_with_fraud_rules.write.mode("append").parquet("silver/")
```

**batch/bronze_to_silver.py** (USA as MESMAS regras):
```python
from rules.fraud_detection import apply_fraud_detection_rules

def main():
    # 1. Lê dados batch
    df = spark.read.parquet("bronze/")
    
    # 2. Limpeza específica de batch
    df_clean = clean_batch_data(df)
    
    # 3. APLICA REGRAS COMPARTILHADAS ✅ (MESMO CÓDIGO!)
    df_with_fraud_rules = apply_fraud_detection_rules(df_clean)
    
    # 4. Escreve resultado
    df_with_fraud_rules.write.mode("overwrite").parquet("silver/")
```

### 🎯 SEPARAÇÃO DE RESPONSABILIDADES

```
┌────────────────────────────────────────────────────┐
│  REGRAS DE NEGÓCIO (rules/)                        │
│  - Detecção de fraude                              │
│  - Cálculo de scores                               │
│  - Classificação de risco                          │
│  ✅ COMPARTILHADO entre batch e streaming          │
└────────────────────────────────────────────────────┘
                          ▲
                          │
        ┌─────────────────┴──────────────────┐
        │                                    │
┌───────┴──────────┐              ┌──────────┴────────┐
│  BATCH SPECIFIC  │              │ STREAMING SPECIFIC│
│  - Partitioning  │              │ - Watermarking    │
│  - Overwrite mode│              │ - Checkpointing   │
│  - Repartition   │              │ - Trigger interval│
└──────────────────┘              └───────────────────┘
```

### ✅ VANTAGENS

1. **DRY (Don't Repeat Yourself)** - Regras escritas uma vez
2. **Manutenção centralizada** - Bug fix em um lugar afeta batch e streaming
3. **Testes unitários** - Testar regras independente do contexto
4. **Flexibilidade** - Adicionar regras específicas quando necessário

### ❌ DESVANTAGENS

1. **Requer disciplina** - Time precisa seguir padrão
2. **Acoplamento** - Mudança em regra afeta ambos fluxos
3. **Complexidade inicial** - Setup mais trabalhoso

---

## 4️⃣ DATA MESH (Arquitetura de Malha de Dados)

### 📖 O Que É?

Conceito de **Zhamak Dehghani** (Thoughtworks) que aplica **Domain-Driven Design (DDD)** ao mundo de dados.

**Princípio:** Cada domínio é **dono** dos seus dados e os **serve como produto**.

### 🏗️ ESTRUTURA

```
┌─────────────────┐      ┌─────────────────┐
│  PLAYER DOMAIN  │      │  PAYMENT DOMAIN │
│                 │      │                 │
│  • Raw events   │      │  • Transactions │
│  • Cleaned data │      │  • Invoices     │
│  • Aggregates   │      │  • Reports      │
│                 │      │                 │
│  Own Pipeline   │      │  Own Pipeline   │
└────────┬────────┘      └────────┬────────┘
         │                        │
         └────────┬───────────────┘
                  ▼
        ┌──────────────────┐
        │ SELF-SERVE INFRA │
        │  - Kafka          │
        │  - Spark          │
        │  - MinIO          │
        │  - Postgres       │
        └──────────────────┘
```

### 🔑 PRINCÍPIOS

1. **Domain Ownership** - Cada domínio cuida dos seus dados
2. **Data as a Product** - Dados devem ser descobríveis, confiáveis, autodescritivos
3. **Self-Serve Platform** - Infraestrutura compartilhada reduz duplicação
4. **Federated Governance** - Regras globais (ex: IDs padronizados) + autonomia local

### 🏢 QUANDO USAR?

✅ **IDEAL** para:
- Grandes empresas com múltiplos domínios
- Times autônomos
- Organização orientada a produto

❌ **NÃO USE** se:
- Empresa pequena (< 50 pessoas)
- Poucos domínios de dados

---

## 📊 COMPARAÇÃO DAS ARQUITETURAS

| Aspecto                  | Lambda         | Kappa          | DRY Pattern    | Data Mesh       |
|--------------------------|----------------|----------------|----------------|-----------------|
| **Complexidade**         | Alta ⚠️        | Média          | Baixa ✅       | Alta ⚠️         |
| **Duplicação de Código** | Sim ❌         | Não ✅         | Não ✅         | Contextual      |
| **Manutenção**           | Difícil        | Moderada       | Fácil ✅       | Descentralizada |
| **Reprocessamento**      | Sempre rodando | Sob demanda ✅ | Manual         | Por domínio     |
| **Custo Operacional**    | Alto           | Médio          | Baixo ✅       | Médio           |
| **Escalabilidade**       | Muito alta ✅  | Alta           | Média          | Muito alta ✅   |
| **Time Necessário**      | Separado       | Único ✅       | Único ✅       | Por domínio     |

---

## 🎯 RECOMENDAÇÃO PARA SEU PROJETO

Com base no seu projeto de detecção de fraudes:

### 📋 SITUAÇÃO ATUAL
- Streaming: Kafka → Spark → PostgreSQL (regras básicas)
- Batch: MinIO Bronze → Silver → Gold (regras completas + medalhão)
- **Problema:** Regras diferentes entre os dois

### ✅ RECOMENDAÇÃO: **DRY PATTERN + KAPPA LIGHT**

**Por quê?**
1. **DRY Pattern** porque:
   - Projeto pequeno/médio (não precisa Lambda completa)
   - Mesmas regras de negócio devem aplicar a batch e streaming
   - Facilita manutenção

2. **Kappa Light** porque:
   - Já tem Kafka com retenção
   - Spark Streaming pode processar batch rápido
   - Não precisa manter Hadoop separado

### 🛠️ IMPLEMENTAÇÃO SUGERIDA

```
projeto/
├── rules/                          # ✅ NOVO - Lógica de negócio compartilhada
│   ├── fraud_detection.py          # Todas as 10 flags de fraude
│   ├── transformations.py          # Limpeza, enriquecimento temporal
│   └── scoring.py                  # Cálculo de scores
│
├── spark/jobs/
│   ├── streaming/
│   │   ├── kafka_to_bronze.py      # Ingestão (não muda)
│   │   ├── bronze_to_silver.py     # ✅ USA rules.*
│   │   └── silver_to_postgres.py   # ✅ USA rules.*
│   │
│   └── batch/
│       ├── bronze_to_silver.py     # ✅ USA rules.* (MESMAS!)
│       └── silver_to_gold.py       # ✅ USA rules.*
```

**Vantagens:**
✅ Regras de fraude em UM lugar  
✅ Bug fix afeta batch e streaming automaticamente  
✅ Testes unitários das regras  
✅ Adicionar nova flag: edita rules/, ambos usam  

**Implementação gradual:**
1. Criar pasta `rules/`
2. Mover lógica de fraude para `fraud_detection.py`
3. Importar em `streaming/` e `batch/`
4. Testar equivalência
5. Adicionar flags faltantes (3 do batch)

---

## 📚 FONTES E REFERÊNCIAS

### Artigos Técnicos
1. **"Questioning the Lambda Architecture"** - Jay Kreps (O'Reilly, 2014)
   - Criador do Kafka critica Lambda e propõe Kappa
   - https://www.oreilly.com/radar/questioning-the-lambda-architecture/

2. **"Lambda Architecture"** - Databricks Glossary
   - Definição oficial e trade-offs
   - https://www.databricks.com/glossary/lambda-architecture

3. **"Data Mesh"** - Zhamak Dehghani (Martin Fowler, 2019)
   - Princípios de dados distribuídos por domínio
   - https://martinfowler.com/articles/data-monolith-to-mesh.html

4. **"Flink vs Kafka Streams"** - Neha Narkhede (Confluent, 2016)
   - Comparação de frameworks de streaming
   - https://www.confluent.io/blog/apache-flink-apache-kafka-streams-comparison/

### Livros Recomendados
- **"Designing Data-Intensive Applications"** - Martin Kleppmann
- **"Data Mesh"** - Zhamak Dehghani (O'Reilly, 2022)
- **"Streaming Systems"** - Tyler Akidau (O'Reilly, 2018)

### Conceitos-Chave Para Estudar
- **Lambda Architecture** (Nathan Marz)
- **Kappa Architecture** (Jay Kreps)
- **Domain-Driven Design** (Eric Evans)
- **Data as a Product** (Zhamak Dehghani)
- **Event Sourcing** (Martin Fowler)
- **CQRS** (Command Query Responsibility Segregation)

---

## 🎓 GLOSSÁRIO DE TERMOS

- **Architectural Quantum**: Menor unidade deployável com coesão funcional completa
- **Bounded Context**: Fronteira clara onde um modelo de domínio se aplica (DDD)
- **Domain Events**: Eventos que representam fatos do negócio
- **Exactly-Once Semantics**: Garantia que cada evento é processado exatamente uma vez
- **Event Sourcing**: Armazenar mudanças de estado como sequência de eventos
- **Idempotent**: Operação que pode ser executada múltiplas vezes sem efeito adicional
- **Materialized View**: Visão pré-calculada dos dados para consulta rápida
- **Polyglot Persistence**: Usar diferentes tipos de storage para diferentes necessidades
- **Reprocessing**: Re-executar processamento em dados históricos (ex: após bug fix)
- **SLO (Service Level Objective)**: Objetivo mensurável de qualidade do serviço
- **Watermark**: Marcador de progresso temporal em streaming

---

## ✅ CHECKLIST DE DECISÃO

Use este checklist para escolher sua arquitetura:

### Lambda Architecture
- [ ] Preciso de reprocessamento histórico frequente
- [ ] Tenho equipes separadas para batch e streaming
- [ ] Posso manter 2 códigos sincronizados
- [ ] Orçamento para operar 2 sistemas

### Kappa Architecture
- [ ] Janela de reprocessamento < 90 dias
- [ ] Kafka pode reter dados históricos
- [ ] Streaming pode ser rápido o suficiente para batch
- [ ] Equipe única prefere simplicidade

### DRY Pattern
- [ ] Projeto pequeno/médio
- [ ] Mesmas regras de negócio em batch e streaming
- [ ] Equipe quer manutenibilidade
- [ ] Spark (batch e streaming) no stack

### Data Mesh
- [ ] Empresa grande (>100 pessoas)
- [ ] Múltiplos domínios de negócio
- [ ] Times autônomos por domínio
- [ ] Maturidade em DevOps/Platform Engineering

---

## 🚀 PRÓXIMOS PASSOS

1. **Entender conceitos** - Ler artigos das fontes
2. **Experimentar** - Implementar DRY Pattern no projeto atual
3. **Medir resultados** - Comparar manutenibilidade antes/depois
4. **Escalar** - Se der certo, aplicar em outros projetos

---

**Última atualização:** 15/01/2026  
**Autor:** Documentação baseada em fontes da indústria  
**Objetivo:** Capacitar engenheiros a escolher arquitetura sem depender de IA
