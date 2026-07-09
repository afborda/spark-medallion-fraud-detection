-- ============================================
-- 📊 QUERIES SQL PARA DASHBOARD METABASE
-- Fraud Detection Pipeline
-- Atualizado: 2026-05-20
-- ============================================
--
-- Tabelas disponíveis em fraud_db:
--   transactions  (20 colunas) — todos os eventos
--   fraud_alerts  (19 colunas) — apenas HIGH + CRITICAL
--
-- Colunas transactions:
--   transaction_id, customer_id, device_id, event_time,
--   transaction_type, amount, channel, merchant, category,
--   mcc_risk_level, card_brand, pix_key_type,
--   transactions_last_24h, accumulated_amount_24h,
--   fraud_score, fraud_score_total, risk_level,
--   is_fraud, fraud_type, status
--
-- Colunas fraud_alerts:
--   transaction_id, customer_id, device_id, event_time,
--   transaction_type, amount, channel, merchant, category,
--   pix_key_type, destination_bank,
--   is_pix_new_beneficiary, is_location_jump,
--   distance_from_last_txn_km,
--   fraud_score, fraud_score_total, risk_level,
--   is_fraud, fraud_type
--
-- NOTA: a tabela não tem chave primária única — pode haver
-- duplicatas se o streaming job reprocessou offsets.
-- Use DISTINCT ON (transaction_id) para deduplicar.
-- ============================================


-- ============================================
-- 🎯 KPIs PRINCIPAIS (Cards Grandes)
-- ============================================

-- KPI 1: Total de Transações (deduplicado)
SELECT
    TO_CHAR(COUNT(DISTINCT transaction_id), 'FM999,999,999') AS "Total Transações"
FROM transactions;

-- KPI 2: Volume Total (R$)
SELECT
    'R$ ' || TO_CHAR(SUM(amount), 'FM999,999,999,999.00') AS "Volume Total"
FROM (
    SELECT DISTINCT ON (transaction_id) transaction_id, amount
    FROM transactions
    ORDER BY transaction_id, event_time DESC
) t;

-- KPI 3: Total de Fraudes Detectadas
SELECT
    TO_CHAR(COUNT(DISTINCT transaction_id), 'FM999,999') AS "Fraudes Detectadas"
FROM transactions
WHERE is_fraud = true;

-- KPI 4: Taxa de Fraude (%)
SELECT
    ROUND(
        (COUNT(DISTINCT CASE WHEN is_fraud THEN transaction_id END)::numeric
         / NULLIF(COUNT(DISTINCT transaction_id), 0)::numeric) * 100,
        2
    ) || '%' AS "Taxa de Fraude"
FROM transactions;

-- KPI 5: Alertas Críticos
SELECT
    TO_CHAR(COUNT(DISTINCT transaction_id), 'FM999,999') AS "Alertas Críticos"
FROM fraud_alerts
WHERE risk_level = 'CRITICAL';

-- KPI 6: Alertas HIGH + CRITICAL
SELECT
    TO_CHAR(COUNT(DISTINCT transaction_id), 'FM999,999') AS "Alertas Altos"
FROM fraud_alerts
WHERE risk_level IN ('CRITICAL', 'HIGH');


-- ============================================
-- 📈 GRÁFICOS DE LINHA (Tendências)
-- ============================================

-- Gráfico 1: Transações por Hora do Dia
SELECT
    EXTRACT(hour FROM event_time) AS "Hora",
    COUNT(DISTINCT transaction_id)  AS "Transações",
    COUNT(DISTINCT CASE WHEN is_fraud THEN transaction_id END) AS "Fraudes"
FROM transactions
GROUP BY "Hora"
ORDER BY "Hora";

-- Gráfico 2: Volume Financeiro por Hora
SELECT
    EXTRACT(hour FROM event_time) AS "Hora",
    ROUND(SUM(amount)::numeric, 2) AS "Volume Total (R$)",
    ROUND(SUM(CASE WHEN is_fraud THEN amount ELSE 0 END)::numeric, 2) AS "Volume Fraudes (R$)"
FROM (
    SELECT DISTINCT ON (transaction_id)
        transaction_id, event_time, amount, is_fraud
    FROM transactions
    ORDER BY transaction_id, event_time DESC
) t
GROUP BY "Hora"
ORDER BY "Hora";

-- Gráfico 3: Taxa de Fraude por Hora (%)
SELECT
    EXTRACT(hour FROM event_time) AS "Hora",
    COUNT(DISTINCT transaction_id) AS "Total",
    ROUND(
        (COUNT(DISTINCT CASE WHEN is_fraud THEN transaction_id END)::numeric
         / NULLIF(COUNT(DISTINCT transaction_id), 0)::numeric) * 100,
        2
    ) AS "Taxa de Fraude (%)"
FROM transactions
GROUP BY "Hora"
ORDER BY "Hora";

-- Gráfico 4: Transações por Tipo ao Longo do Tempo (agrupado por hora)
SELECT
    DATE_TRUNC('hour', event_time) AS "Hora",
    transaction_type AS "Tipo",
    COUNT(DISTINCT transaction_id) AS "Transações"
FROM transactions
GROUP BY "Hora", transaction_type
ORDER BY "Hora", transaction_type;


-- ============================================
-- 🍩 GRÁFICOS DE PIZZA/DONUT
-- ============================================

-- Pizza 1: Distribuição por Nível de Risco
SELECT
    risk_level AS "Nível de Risco",
    COUNT(DISTINCT transaction_id) AS "Quantidade"
FROM transactions
WHERE risk_level IS NOT NULL
GROUP BY risk_level
ORDER BY
    CASE risk_level
        WHEN 'CRITICAL' THEN 1
        WHEN 'HIGH'     THEN 2
        WHEN 'MEDIUM'   THEN 3
        WHEN 'LOW'      THEN 4
        WHEN 'NORMAL'   THEN 5
    END;

-- Pizza 2: Distribuição por Canal
SELECT
    channel AS "Canal",
    COUNT(DISTINCT transaction_id) AS "Transações"
FROM transactions
GROUP BY channel
ORDER BY COUNT(DISTINCT transaction_id) DESC;

-- Pizza 3: Distribuição por Tipo de Transação
SELECT
    transaction_type AS "Tipo",
    COUNT(DISTINCT transaction_id) AS "Quantidade"
FROM transactions
GROUP BY transaction_type
ORDER BY COUNT(DISTINCT transaction_id) DESC;

-- Pizza 4: Status das Transações
SELECT
    status AS "Status",
    COUNT(DISTINCT transaction_id) AS "Quantidade"
FROM transactions
WHERE status IS NOT NULL
GROUP BY status
ORDER BY COUNT(DISTINCT transaction_id) DESC;

-- Pizza 5: Categoria de Merchant
SELECT
    category AS "Categoria",
    COUNT(DISTINCT transaction_id) AS "Quantidade"
FROM transactions
WHERE category IS NOT NULL
GROUP BY category
ORDER BY COUNT(DISTINCT transaction_id) DESC
LIMIT 10;


-- ============================================
-- 📊 GRÁFICOS DE BARRAS
-- ============================================

-- Barras 1: Top 10 Categorias com Mais Fraudes
SELECT
    category AS "Categoria",
    COUNT(DISTINCT transaction_id) AS "Total Fraudes",
    ROUND(SUM(amount)::numeric, 2) AS "Valor Total (R$)"
FROM transactions
WHERE is_fraud = true
  AND category IS NOT NULL
GROUP BY category
ORDER BY COUNT(DISTINCT transaction_id) DESC
LIMIT 10;

-- Barras 2: Fraudes por Período do Dia
SELECT
    CASE
        WHEN EXTRACT(hour FROM event_time) BETWEEN 0  AND 5  THEN 'MADRUGADA (0-5h)'
        WHEN EXTRACT(hour FROM event_time) BETWEEN 6  AND 11 THEN 'MANHÃ (6-11h)'
        WHEN EXTRACT(hour FROM event_time) BETWEEN 12 AND 17 THEN 'TARDE (12-17h)'
        ELSE 'NOITE (18-23h)'
    END AS "Período",
    COUNT(DISTINCT transaction_id) AS "Fraudes",
    ROUND(
        COUNT(DISTINCT transaction_id)::numeric
        / NULLIF((SELECT COUNT(DISTINCT transaction_id) FROM transactions WHERE is_fraud), 0)::numeric * 100,
        1
    ) AS "% do Total"
FROM transactions
WHERE is_fraud = true
GROUP BY "Período"
ORDER BY MIN(EXTRACT(hour FROM event_time));

-- Barras 3: Fraudes por Faixa de Valor
SELECT
    CASE
        WHEN amount < 50      THEN '1. Micro (< R$50)'
        WHEN amount < 500     THEN '2. Pequeno (R$50-500)'
        WHEN amount < 5000    THEN '3. Médio (R$500-5k)'
        WHEN amount < 50000   THEN '4. Grande (R$5k-50k)'
        ELSE                       '5. Muito Grande (> R$50k)'
    END AS "Faixa de Valor",
    COUNT(DISTINCT transaction_id) AS "Fraudes",
    ROUND(AVG(amount)::numeric, 2) AS "Valor Médio (R$)"
FROM transactions
WHERE is_fraud = true
GROUP BY "Faixa de Valor"
ORDER BY "Faixa de Valor";

-- Barras 4: Top 10 Merchants com Fraudes
SELECT
    merchant AS "Merchant",
    COUNT(DISTINCT transaction_id) AS "Fraudes",
    ROUND(SUM(amount)::numeric, 2) AS "Valor (R$)"
FROM transactions
WHERE is_fraud = true
  AND merchant IS NOT NULL
GROUP BY merchant
ORDER BY COUNT(DISTINCT transaction_id) DESC
LIMIT 10;

-- Barras 5: Distribuição de fraud_score
SELECT
    CASE
        WHEN fraud_score_total >= 75 THEN 'CRÍTICO (75+)'
        WHEN fraud_score_total >= 50 THEN 'ALTO (50-74)'
        WHEN fraud_score_total >= 30 THEN 'MÉDIO (30-49)'
        WHEN fraud_score_total >= 10 THEN 'BAIXO (10-29)'
        ELSE                              'NORMAL (0-9)'
    END AS "Faixa Score",
    COUNT(DISTINCT transaction_id) AS "Transações"
FROM transactions
WHERE fraud_score_total IS NOT NULL
GROUP BY "Faixa Score"
ORDER BY MIN(fraud_score_total) DESC;


-- ============================================
-- 📋 TABELAS DETALHADAS
-- ============================================

-- Tabela 1: Últimos Alertas de Fraude (deduplicado)
SELECT DISTINCT ON (fa.transaction_id)
    fa.transaction_id   AS "ID Transação",
    fa.event_time       AS "Data/Hora",
    fa.customer_id      AS "Cliente",
    fa.transaction_type AS "Tipo",
    'R$ ' || TO_CHAR(fa.amount, 'FM999,999.00') AS "Valor",
    fa.merchant         AS "Merchant",
    fa.risk_level       AS "Risco",
    fa.fraud_score      AS "Score",
    fa.fraud_type       AS "Tipo Fraude"
FROM fraud_alerts fa
ORDER BY fa.transaction_id, fa.event_time DESC
LIMIT 50;

-- Tabela 2: Clientes com Mais Alertas
SELECT
    customer_id AS "Cliente",
    COUNT(DISTINCT transaction_id) AS "Total Alertas",
    SUM(CASE WHEN risk_level = 'CRITICAL' THEN 1 ELSE 0 END) AS "Críticos",
    SUM(CASE WHEN risk_level = 'HIGH'     THEN 1 ELSE 0 END) AS "Altos",
    'R$ ' || TO_CHAR(SUM(amount), 'FM999,999.00') AS "Valor Total"
FROM (
    SELECT DISTINCT ON (transaction_id)
        transaction_id, customer_id, risk_level, amount
    FROM fraud_alerts
    ORDER BY transaction_id, event_time DESC
) t
GROUP BY customer_id
ORDER BY COUNT(DISTINCT transaction_id) DESC
LIMIT 20;

-- Tabela 3: Transações de Risco por Canal
SELECT
    channel         AS "Canal",
    transaction_type AS "Tipo",
    risk_level      AS "Risco",
    COUNT(DISTINCT transaction_id) AS "Total",
    ROUND(AVG(amount)::numeric, 2) AS "Valor Médio (R$)"
FROM transactions
WHERE risk_level IN ('CRITICAL', 'HIGH')
GROUP BY channel, transaction_type, risk_level
ORDER BY COUNT(DISTINCT transaction_id) DESC
LIMIT 30;


-- ============================================
-- 🔥 ANÁLISES AVANÇADAS
-- ============================================

-- Análise 1: Matriz de Risco (Canal x Tipo de Transação)
SELECT
    channel          AS "Canal",
    transaction_type AS "Tipo",
    COUNT(DISTINCT transaction_id) AS "Total",
    COUNT(DISTINCT CASE WHEN is_fraud THEN transaction_id END) AS "Fraudes",
    ROUND(
        COUNT(DISTINCT CASE WHEN is_fraud THEN transaction_id END)::numeric
        / NULLIF(COUNT(DISTINCT transaction_id), 0)::numeric * 100,
        2
    ) AS "Taxa Fraude %"
FROM transactions
GROUP BY channel, transaction_type
ORDER BY "Taxa Fraude %" DESC NULLS LAST;

-- Análise 2: Distribuição de Risk Level por Tipo de Transação
SELECT
    transaction_type AS "Tipo",
    risk_level       AS "Nível de Risco",
    COUNT(DISTINCT transaction_id) AS "Total"
FROM transactions
GROUP BY transaction_type, risk_level
ORDER BY transaction_type, "Total" DESC;

-- Análise 3: Efetividade do Score (Precision por faixa)
SELECT
    CASE
        WHEN fraud_score_total >= 75 THEN 'CRÍTICO (75+)'
        WHEN fraud_score_total >= 50 THEN 'ALTO (50-74)'
        WHEN fraud_score_total >= 30 THEN 'MÉDIO (30-49)'
        WHEN fraud_score_total >= 10 THEN 'BAIXO (10-29)'
        ELSE                              'NORMAL (0-9)'
    END AS "Faixa Score",
    COUNT(DISTINCT transaction_id) AS "Total",
    COUNT(DISTINCT CASE WHEN is_fraud THEN transaction_id END) AS "Fraudes Reais (TP)",
    ROUND(
        COUNT(DISTINCT CASE WHEN is_fraud THEN transaction_id END)::numeric
        / NULLIF(COUNT(DISTINCT transaction_id), 0)::numeric * 100,
        2
    ) AS "Precision %"
FROM transactions
WHERE fraud_score_total IS NOT NULL
GROUP BY "Faixa Score"
ORDER BY MIN(fraud_score_total) DESC;

-- Análise 4: Top clientes com alta acumulação nas últimas transações
SELECT
    customer_id AS "Cliente",
    COUNT(DISTINCT transaction_id) AS "Transações",
    ROUND(MAX(accumulated_amount_24h)::numeric, 2) AS "Acumulado 24h (R$)",
    MAX(transactions_last_24h) AS "Freq 24h",
    MAX(risk_level) AS "Maior Risco"
FROM transactions
GROUP BY customer_id
HAVING MAX(accumulated_amount_24h) > 10000
   AND COUNT(DISTINCT transaction_id) > 3
ORDER BY MAX(accumulated_amount_24h) DESC
LIMIT 20;

-- Análise 5: Tipos de fraude detectados
SELECT
    fraud_type AS "Tipo de Fraude",
    COUNT(DISTINCT transaction_id) AS "Ocorrências",
    ROUND(AVG(amount)::numeric, 2) AS "Valor Médio (R$)",
    ROUND(AVG(fraud_score_total)::numeric, 1) AS "Score Médio"
FROM transactions
WHERE fraud_type IS NOT NULL
GROUP BY fraud_type
ORDER BY COUNT(DISTINCT transaction_id) DESC;

-- Análise 6: PIX vs outros canais — perfil de risco
SELECT
    CASE WHEN transaction_type = 'PIX' THEN 'PIX' ELSE 'Outros' END AS "Canal",
    COUNT(DISTINCT transaction_id) AS "Total",
    COUNT(DISTINCT CASE WHEN risk_level = 'CRITICAL' THEN transaction_id END) AS "Críticos",
    COUNT(DISTINCT CASE WHEN risk_level = 'HIGH'     THEN transaction_id END) AS "Altos",
    ROUND(AVG(fraud_score_total)::numeric, 1) AS "Score Médio",
    ROUND(
        COUNT(DISTINCT CASE WHEN is_fraud THEN transaction_id END)::numeric
        / NULLIF(COUNT(DISTINCT transaction_id), 0)::numeric * 100,
        2
    ) AS "Taxa Fraude %"
FROM transactions
GROUP BY "Canal";


-- ============================================
-- 🎛️ FILTROS ÚTEIS (para dashboards interativos)
-- ============================================

-- Lista de Canais disponíveis
SELECT DISTINCT channel AS "Canal"
FROM transactions
WHERE channel IS NOT NULL
ORDER BY channel;

-- Lista de Tipos de Transação
SELECT DISTINCT transaction_type AS "Tipo"
FROM transactions
WHERE transaction_type IS NOT NULL
ORDER BY transaction_type;

-- Lista de Níveis de Risco
SELECT DISTINCT risk_level AS "Nível de Risco"
FROM transactions
WHERE risk_level IS NOT NULL
ORDER BY
    CASE risk_level
        WHEN 'CRITICAL' THEN 1
        WHEN 'HIGH'     THEN 2
        WHEN 'MEDIUM'   THEN 3
        WHEN 'LOW'      THEN 4
        WHEN 'NORMAL'   THEN 5
    END;

-- Lista de Categorias de Merchant
SELECT DISTINCT category AS "Categoria"
FROM transactions
WHERE category IS NOT NULL
ORDER BY category;


-- ============================================
-- 📊 QUERIES COM VARIÁVEIS (Template Metabase)
-- Use {{variavel}} para criar filtros interativos
-- ============================================

-- Transações por canal com filtro de risco
/*
SELECT
    transaction_type AS "Tipo",
    COUNT(DISTINCT transaction_id) AS "Total",
    ROUND(AVG(amount)::numeric, 2) AS "Valor Médio"
FROM transactions
WHERE channel = {{canal}}
  AND risk_level = {{nivel_risco}}
GROUP BY transaction_type
ORDER BY COUNT(DISTINCT transaction_id) DESC;
*/

-- Alertas em janela de tempo
/*
SELECT DISTINCT ON (transaction_id)
    transaction_id, event_time, customer_id,
    transaction_type, amount, risk_level, fraud_type
FROM fraud_alerts
WHERE event_time BETWEEN {{data_inicio}} AND {{data_fim}}
ORDER BY transaction_id, event_time DESC
LIMIT 200;
*/


-- ============================================
-- 🚨 MONITORAMENTO EM TEMPO REAL
-- ============================================

-- Atividade da última hora
SELECT
    DATE_TRUNC('minute', event_time) AS "Minuto",
    COUNT(DISTINCT transaction_id)   AS "Transações",
    COUNT(DISTINCT CASE WHEN risk_level IN ('CRITICAL','HIGH') THEN transaction_id END) AS "Alertas"
FROM transactions
WHERE event_time >= NOW() - INTERVAL '1 hour'
GROUP BY "Minuto"
ORDER BY "Minuto";

-- Últimos alertas críticos
SELECT DISTINCT ON (transaction_id)
    transaction_id, event_time, customer_id,
    transaction_type, amount, risk_level, fraud_type
FROM fraud_alerts
WHERE risk_level = 'CRITICAL'
ORDER BY transaction_id, event_time DESC
LIMIT 20;

-- Contagem de alertas por nível nos últimos 60 min
SELECT
    risk_level AS "Nível",
    COUNT(DISTINCT transaction_id) AS "Alertas"
FROM fraud_alerts
WHERE event_time >= NOW() - INTERVAL '60 minutes'
GROUP BY risk_level
ORDER BY
    CASE risk_level
        WHEN 'CRITICAL' THEN 1
        WHEN 'HIGH'     THEN 2
    END;


-- ============================================
-- 📈 MÉTRICAS DE PERFORMANCE DO MODELO
-- ============================================

-- Recall e Precision por Nível de Risco
SELECT
    risk_level AS "Nível Detectado",
    COUNT(DISTINCT transaction_id) AS "Total Alertas",
    COUNT(DISTINCT CASE WHEN is_fraud THEN transaction_id END) AS "Fraudes Confirmadas (TP)",
    COUNT(DISTINCT CASE WHEN NOT is_fraud THEN transaction_id END) AS "Falsos Positivos (FP)",
    ROUND(
        COUNT(DISTINCT CASE WHEN is_fraud THEN transaction_id END)::numeric
        / NULLIF(COUNT(DISTINCT transaction_id), 0)::numeric * 100,
        2
    ) AS "Precision %"
FROM transactions
WHERE risk_level IN ('CRITICAL', 'HIGH', 'MEDIUM')
GROUP BY risk_level
ORDER BY
    CASE risk_level
        WHEN 'CRITICAL' THEN 1
        WHEN 'HIGH'     THEN 2
        WHEN 'MEDIUM'   THEN 3
    END;

-- Sumário geral de performance
SELECT
    COUNT(DISTINCT transaction_id) AS "Total Transações",
    COUNT(DISTINCT CASE WHEN is_fraud THEN transaction_id END) AS "Fraudes Reais",
    COUNT(DISTINCT CASE WHEN risk_level IN ('CRITICAL','HIGH','MEDIUM') THEN transaction_id END) AS "Alertas Gerados",
    COUNT(DISTINCT CASE WHEN is_fraud AND risk_level IN ('CRITICAL','HIGH','MEDIUM') THEN transaction_id END) AS "True Positives",
    COUNT(DISTINCT CASE WHEN is_fraud AND risk_level NOT IN ('CRITICAL','HIGH','MEDIUM') THEN transaction_id END) AS "False Negatives",
    ROUND(
        COUNT(DISTINCT CASE WHEN is_fraud AND risk_level IN ('CRITICAL','HIGH','MEDIUM') THEN transaction_id END)::numeric
        / NULLIF(COUNT(DISTINCT CASE WHEN is_fraud THEN transaction_id END), 0)::numeric * 100,
        1
    ) AS "Recall %"
FROM transactions;
