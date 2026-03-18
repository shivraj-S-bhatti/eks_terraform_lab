# Architecture

This lab is intentionally small enough to run on a personal AWS account, but opinionated enough to produce meaningful platform-engineering evidence.

## System Layout

```mermaid
flowchart TD
    Terraform["Terraform"] --> VPC["VPC + subnets + routing"]
    Terraform --> EKS["EKS control plane + managed nodes"]
    EKS --> Gateway["gateway deployment"]
    EKS --> Model["model deployment"]
    EKS --> KEDA["KEDA"]
    EKS --> OTel["OpenTelemetry Collector"]
    EKS --> Prom["Prometheus"]
    EKS --> Grafana["Grafana"]
    EKS --> Alert["Alertmanager"]
    Gateway --> Model
    Gateway --> OTel
    Model --> OTel
    Gateway --> Prom
    Model --> Prom
    Prom --> KEDA
    Prom --> Grafana
    Prom --> Alert
```

## Request Path

```mermaid
sequenceDiagram
    participant L as Load generator
    participant G as gateway
    participant M as model
    participant P as Prometheus
    participant O as OTel collector

    L->>G: POST /v1/infer
    G->>G: record inflight gauge
    G->>M: POST /v1/predict
    M->>M: simulate token-dependent latency
    M-->>G: prediction + latency metadata
    G-->>L: response + gateway latency
    G->>P: /metrics scrape target
    M->>P: /metrics scrape target
    G->>O: OTLP spans
    M->>O: OTLP spans
```

## Autoscaling Control Loop

The interesting comparison in this project is not "manual scaling vs autoscaling." It is:

- CPU-only HPA: reacts after workers are already saturated
- SLO-aware scaling: reacts to inflight load and latency symptoms visible at the service boundary

```mermaid
flowchart LR
    Traffic["Bursty traffic"] --> Metrics["Service metrics"]
    Metrics --> CPU["CPU HPA"]
    Metrics --> SLO["KEDA Prometheus triggers"]
    CPU --> DecisionA["scale model slowly"]
    SLO --> DecisionB["scale model on demand and latency"]
    DecisionA --> OutcomeA["higher backlog and tail latency"]
    DecisionB --> OutcomeB["lower queue growth and faster recovery"]
```

## Failure Isolation

```mermaid
flowchart TD
    Fault["Injected slowdown or restart"] --> Model["model deployment"]
    Model --> Symptom1["higher p95 latency"]
    Model --> Symptom2["higher inflight requests"]
    Symptom1 --> Prom["Prometheus rule"]
    Symptom2 --> Prom
    Prom --> Alert["Alertmanager notification"]
    Prom --> KEDA["scale decision"]
    Alert --> Runbook["docs/tutorial.md runbook"]
    KEDA --> Recovery["more replicas until latency settles"]
```

## Visual Baseline

These charts are generated locally by `experiments/scale_simulator.py` and committed to the repo so the architecture discussion always has supporting visuals:

![p95 latency](assets/simulator/p95-latency.svg)

![replicas](assets/simulator/replicas.svg)

![summary](assets/simulator/summary.svg)
