"""Celery tasks: health checks, market data, AI signals, paper execution."""

import asyncio
import json
import logging

from app.worker.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="omegabot.ping")
def ping() -> str:
    return "pong"


# Legacy queued tasks are intentionally harmless. Only the API is a trade writer.
@celery_app.task(name="omegabot.fetch_market_data")
def fetch_market_data():
    return None


@celery_app.task(name="omegabot.run_ai_strategy")
def run_ai_strategy():
    return None


@celery_app.task(name="omegabot.execute_trades")
def execute_trades():
    return None
