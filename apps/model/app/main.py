from __future__ import annotations

import asyncio
import os
import random
import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from pydantic import BaseModel, Field

try:
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
except ImportError:  # pragma: no cover - dependency is optional during static checks
    trace = None
    OTLPSpanExporter = None
    FastAPIInstrumentor = None
    Resource = None
    TracerProvider = None
    BatchSpanProcessor = None


BASE_LATENCY_MS = int(os.getenv("MODEL_BASE_LATENCY_MS", "140"))
TOKEN_COST_MS = float(os.getenv("MODEL_TOKEN_COST_MS", "1.35"))
MODEL_JITTER_MS = int(os.getenv("MODEL_JITTER_MS", "75"))
MODEL_SLOWDOWN_PERCENT = int(os.getenv("MODEL_SLOWDOWN_PERCENT", "0"))
MODEL_FAILURE_PERCENT = float(os.getenv("MODEL_FAILURE_PERCENT", "0"))
MODEL_NAME = os.getenv("MODEL_NAME", "cpu-sim-encoder")
OTEL_EXPORTER_OTLP_ENDPOINT = os.getenv(
    "OTEL_EXPORTER_OTLP_ENDPOINT",
    "http://otel-collector.observability.svc.cluster.local:4318",
)
OTEL_SERVICE_NAME = os.getenv("OTEL_SERVICE_NAME", "model")
RNG = random.Random(int(os.getenv("MODEL_RANDOM_SEED", "7")))

REQUESTS_TOTAL = Counter("model_requests_total", "Model requests by outcome.", ["outcome"])
REQUEST_LATENCY = Histogram(
    "model_request_latency_seconds",
    "Model latency as seen by the gateway.",
    buckets=(0.05, 0.1, 0.2, 0.35, 0.5, 0.75, 1.0, 1.5, 2.5, 4.0, 8.0),
)
INFLIGHT_REQUESTS = Gauge("model_inflight_requests", "Current inflight model requests.")


def configure_tracing(app: FastAPI) -> Any:
    if TracerProvider is None:
        return None

    resource = Resource.create({"service.name": OTEL_SERVICE_NAME})
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(
        BatchSpanProcessor(
            OTLPSpanExporter(
                endpoint=f"{OTEL_EXPORTER_OTLP_ENDPOINT}/v1/traces",
                timeout=5,
            )
        )
    )
    trace.set_tracer_provider(provider)
    FastAPIInstrumentor.instrument_app(app)
    return trace.get_tracer(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield


app = FastAPI(title="ai-lab-model", version="0.1.0", lifespan=lifespan)
app.state.tracer = configure_tracing(app)


class PredictionRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=4096)
    tokens: int = Field(default=128, ge=8, le=2048)
    priority: str = Field(default="standard", pattern="^(standard|interactive|batch)$")


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/metrics")
async def metrics() -> PlainTextResponse:
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/v1/predict")
async def predict(request: PredictionRequest, x_request_id: str | None = Header(default=None)) -> dict[str, Any]:
    start = time.perf_counter()
    INFLIGHT_REQUESTS.inc()
    tracer = app.state.tracer
    span_cm = tracer.start_as_current_span("model.predict") if tracer else None

    jitter = RNG.randint(0, MODEL_JITTER_MS)
    priority_multiplier = 0.8 if request.priority == "interactive" else 1.2 if request.priority == "batch" else 1.0
    latency_ms = (BASE_LATENCY_MS + request.tokens * TOKEN_COST_MS + jitter) * priority_multiplier
    latency_ms *= 1.0 + (MODEL_SLOWDOWN_PERCENT / 100.0)

    try:
        if span_cm:
            span_cm.__enter__()
        await asyncio.sleep(latency_ms / 1000.0)
        if RNG.random() < (MODEL_FAILURE_PERCENT / 100.0):
            REQUESTS_TOTAL.labels(outcome="error").inc()
            raise HTTPException(status_code=503, detail="simulated model saturation")
    finally:
        duration = time.perf_counter() - start
        REQUEST_LATENCY.observe(duration)
        INFLIGHT_REQUESTS.dec()
        if span_cm:
            span_cm.__exit__(None, None, None)

    REQUESTS_TOTAL.labels(outcome="success").inc()
    return {
        "model_name": MODEL_NAME,
        "request_id": x_request_id,
        "tokens_processed": request.tokens,
        "model_latency_ms": round(duration * 1000.0, 2),
        "classification": "healthy" if MODEL_SLOWDOWN_PERCENT == 0 else "degraded",
    }
