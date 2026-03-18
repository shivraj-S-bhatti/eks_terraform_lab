from __future__ import annotations

import os
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

import httpx
from fastapi import FastAPI, HTTPException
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


MODEL_URL = os.getenv("MODEL_URL", "http://model.ai-lab.svc.cluster.local:8000/v1/predict")
REQUEST_TIMEOUT_SECONDS = float(os.getenv("REQUEST_TIMEOUT_SECONDS", "8"))
OTEL_EXPORTER_OTLP_ENDPOINT = os.getenv(
    "OTEL_EXPORTER_OTLP_ENDPOINT",
    "http://otel-collector.observability.svc.cluster.local:4318",
)
OTEL_SERVICE_NAME = os.getenv("OTEL_SERVICE_NAME", "gateway")

REQUESTS_TOTAL = Counter("gateway_requests_total", "Gateway requests by outcome.", ["outcome"])
REQUEST_LATENCY = Histogram(
    "gateway_request_latency_seconds",
    "End-to-end gateway latency.",
    buckets=(0.05, 0.1, 0.2, 0.35, 0.5, 0.75, 1.0, 1.5, 2.5, 4.0, 8.0),
)
INFLIGHT_REQUESTS = Gauge("gateway_inflight_requests", "Current gateway inflight requests.")


class InferenceRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=4096)
    tokens: int = Field(default=128, ge=8, le=2048)
    priority: str = Field(default="standard", pattern="^(standard|interactive|batch)$")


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
async def lifespan(_: FastAPI) -> AsyncIterator[dict[str, Any]]:
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS) as client:
        yield {"client": client}


app = FastAPI(title="ai-lab-gateway", version="0.1.0", lifespan=lifespan)
app.state.tracer = configure_tracing(app)


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/metrics")
async def metrics() -> PlainTextResponse:
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/v1/infer")
async def infer(request: InferenceRequest) -> dict[str, Any]:
    request_id = str(uuid.uuid4())
    tracer = app.state.tracer
    span_cm = tracer.start_as_current_span("gateway.infer") if tracer else None
    start = time.perf_counter()
    INFLIGHT_REQUESTS.inc()
    payload: dict[str, Any] | None = None

    try:
        if span_cm:
            span_cm.__enter__()
        response = await app.state.client.post(
            MODEL_URL,
            json=request.model_dump(),
            headers={"x-request-id": request_id},
        )
        response.raise_for_status()
        payload = response.json()
        REQUESTS_TOTAL.labels(outcome="success").inc()
    except httpx.HTTPError as exc:
        REQUESTS_TOTAL.labels(outcome="error").inc()
        raise HTTPException(status_code=502, detail=f"model dependency failed: {exc}") from exc
    finally:
        latency_seconds = time.perf_counter() - start
        REQUEST_LATENCY.observe(latency_seconds)
        INFLIGHT_REQUESTS.dec()
        if span_cm:
            span_cm.__exit__(None, None, None)
    assert payload is not None
    payload["request_id"] = request_id
    payload["gateway_latency_ms"] = round(latency_seconds * 1000.0, 2)
    return payload
