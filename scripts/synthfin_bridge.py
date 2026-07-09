#!/usr/bin/env python3
"""
Bridge SynthFin SSE → Kafka local

Consome o stream SSE da API SynthFin (https://api.synthfin.com.br/v2/streams/{id}/events)
e produz no topic Kafka local (`transactions`), mapeando o schema rico do SynthFin
para o schema esperado pelo pipeline (`streaming_to_postgres.py`).

Campos ausentes no SynthFin recebem defaults neutros — Silver/Gold computam
o fraud_score a partir dos indicadores que ESTÃO presentes (mcc_risk_level,
unusual_time, pix_key_type, amount, etc.). Não fingimos que o dado já vem
labelado.

Uso:
    export SYNTHFIN_API_KEY=fgen_sk_...
    export SYNTHFIN_STREAM_ID=str_eba4f40a74ef
    python scripts/synthfin_bridge.py
"""

import json
import logging
import os
import signal
import sys
import time
from datetime import datetime, timezone

import requests
from kafka import KafkaProducer
from kafka.errors import KafkaError

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
log = logging.getLogger("synthfin_bridge")

API_BASE = os.getenv("SYNTHFIN_API_BASE", "https://api.synthfin.com.br")
API_KEY = os.getenv("SYNTHFIN_API_KEY", "").strip()
STREAM_ID = os.getenv("SYNTHFIN_STREAM_ID", "").strip()
KAFKA_BROKER = os.getenv("KAFKA_BROKER_HOST", "localhost:9092")
KAFKA_TOPIC = os.getenv("KAFKA_TOPIC", "transactions")

if not API_KEY:
    log.error("SYNTHFIN_API_KEY ausente no ambiente")
    sys.exit(2)
if not STREAM_ID:
    log.error("SYNTHFIN_STREAM_ID ausente no ambiente")
    sys.exit(2)


_running = True


def _stop(signum, frame):
    global _running
    log.info("sinal %s recebido, encerrando…", signum)
    _running = False


signal.signal(signal.SIGINT, _stop)
signal.signal(signal.SIGTERM, _stop)


# ---------------------------------------------------------------------------
# Mapeamento SynthFin → schema do pipeline
# ---------------------------------------------------------------------------

PIPELINE_FIELDS = [
    "transaction_id", "customer_id", "session_id", "device_id", "timestamp",
    "type", "amount", "currency", "channel", "ip_address",
    "geolocation_lat", "geolocation_lon",
    "merchant_id", "merchant_name", "merchant_category", "mcc_code", "mcc_risk_level",
    "card_number_hash", "card_brand", "card_type", "installments",
    "card_entry", "cvv_validated", "auth_3ds",
    "pix_key_type", "pix_key_destination", "destination_bank",
    "distance_from_last_txn_km", "time_since_last_txn_min",
    "transactions_last_24h", "accumulated_amount_24h",
    "unusual_time", "new_beneficiary",
    "status", "refusal_reason",
    "fraud_score", "is_fraud", "fraud_type",
    "processed_at",
]


def _is_fraud_from_labels(labels):
    if labels is None:
        return False
    if isinstance(labels, list):
        return len(labels) > 0
    if isinstance(labels, str):
        return bool(labels.strip())
    return bool(labels)


def _fraud_type_from_labels(labels):
    if isinstance(labels, list) and labels:
        return str(labels[0])
    if isinstance(labels, str) and labels.strip():
        return labels.strip()
    return None


def map_event(raw: dict) -> dict:
    """Converte um evento SynthFin no payload aceito pelo streaming_to_postgres."""
    labels = raw.get("fraud_labels")
    is_fraud = _is_fraud_from_labels(labels)

    out = {
        "transaction_id": raw.get("transaction_id"),
        "customer_id": raw.get("customer_id"),
        "session_id": raw.get("session_id"),
        "device_id": raw.get("device_id"),
        "timestamp": raw.get("timestamp"),
        "type": raw.get("type"),
        "amount": raw.get("amount"),
        "currency": raw.get("currency", "BRL"),
        "channel": raw.get("channel"),
        "ip_address": raw.get("ip_address"),
        "geolocation_lat": raw.get("geolocation_lat"),
        "geolocation_lon": raw.get("geolocation_lon"),
        "merchant_id": raw.get("merchant_id"),
        "merchant_name": raw.get("merchant_name"),
        "merchant_category": raw.get("merchant_category"),
        "mcc_code": raw.get("mcc_code"),
        "mcc_risk_level": raw.get("mcc_risk_level"),
        "card_number_hash": raw.get("card_number_hash"),
        "card_brand": raw.get("card_brand"),
        "card_type": raw.get("card_type"),
        "installments": raw.get("installments"),
        "card_entry": raw.get("card_entry"),
        "cvv_validated": raw.get("cvv_validated"),
        "auth_3ds": raw.get("auth_3ds"),
        "pix_key_type": raw.get("pix_key_type"),
        "pix_key_destination": raw.get("pix_key_destination"),
        "destination_bank": raw.get("destination_bank"),
        # Defaults neutros — Silver vai computar flags de risco a partir do que está disponível
        "distance_from_last_txn_km": raw.get("distance_from_last_txn_km", 0.0),
        "time_since_last_txn_min": raw.get("time_since_last_txn_min", 0.0),
        "transactions_last_24h": raw.get("transactions_last_24h", 0),
        "accumulated_amount_24h": raw.get("accumulated_amount_24h", 0.0),
        "unusual_time": raw.get("unusual_time", False),
        "new_beneficiary": raw.get("new_beneficiary", False),
        "status": raw.get("status", "APPROVED"),
        "refusal_reason": raw.get("refusal_reason"),
        "fraud_score": raw.get("fraud_score", 0.0),
        "is_fraud": is_fraud,
        "fraud_type": _fraud_type_from_labels(labels),
        "processed_at": datetime.now(timezone.utc).isoformat(),
    }
    return out


# ---------------------------------------------------------------------------
# Kafka producer
# ---------------------------------------------------------------------------

def make_producer() -> KafkaProducer:
    return KafkaProducer(
        bootstrap_servers=KAFKA_BROKER,
        value_serializer=lambda v: json.dumps(v).encode("utf-8"),
        key_serializer=lambda k: k.encode("utf-8") if k else None,
        acks="all",
        linger_ms=50,
        retries=5,
    )


# ---------------------------------------------------------------------------
# SSE consumer
# ---------------------------------------------------------------------------

def iter_sse_events(url: str, headers: dict, retry_seconds: int = 5):
    """Itera infinitamente sobre eventos SSE, reconectando em caso de erro."""
    while _running:
        try:
            log.info("conectando ao SSE %s", url)
            with requests.get(url, headers=headers, stream=True, timeout=(10, None)) as r:
                if r.status_code != 200:
                    log.error("SSE retornou %s: %s", r.status_code, r.text[:200])
                    time.sleep(retry_seconds)
                    continue

                buffer_data = []
                for raw_line in r.iter_lines(decode_unicode=True):
                    if not _running:
                        return
                    if raw_line is None:
                        continue
                    if raw_line == "":
                        # Fim de evento — flush
                        if buffer_data:
                            payload = "\n".join(buffer_data)
                            buffer_data.clear()
                            try:
                                yield json.loads(payload)
                            except json.JSONDecodeError as e:
                                log.warning("payload inválido: %s (%.80s)", e, payload)
                        continue
                    if raw_line.startswith(":"):
                        continue  # comment / keepalive
                    if raw_line.startswith("data:"):
                        buffer_data.append(raw_line[5:].lstrip())
                    # Ignoramos campos id:, event:, retry: — não usados aqui
        except requests.exceptions.RequestException as e:
            log.warning("erro de conexão SSE: %s — retry em %ds", e, retry_seconds)
            time.sleep(retry_seconds)


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------

def main():
    url = f"{API_BASE}/v2/streams/{STREAM_ID}/events"
    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Accept": "text/event-stream",
    }

    log.info("bridge iniciando: SSE=%s → Kafka=%s topic=%s",
             url, KAFKA_BROKER, KAFKA_TOPIC)

    producer = make_producer()
    sent = 0
    started = time.time()
    last_log = started

    try:
        for evt in iter_sse_events(url, headers):
            mapped = map_event(evt)
            key = mapped.get("transaction_id") or mapped.get("customer_id")
            try:
                producer.send(KAFKA_TOPIC, key=key, value=mapped)
            except KafkaError as e:
                log.error("erro Kafka: %s", e)
                continue

            sent += 1
            now = time.time()
            if now - last_log >= 10:
                rate = sent / max(1.0, now - started)
                log.info("enviados=%d (%.1f evt/s)", sent, rate)
                last_log = now
    finally:
        log.info("flush Kafka…")
        producer.flush(timeout=10)
        producer.close(timeout=10)
        log.info("encerrado. total enviados=%d", sent)


if __name__ == "__main__":
    main()
