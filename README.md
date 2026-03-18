# EKS Terraform Lab

An end-to-end platform engineering lab for **SLO-aware autoscaling and failure isolation of AI-style microservices on AWS EKS**.

This repo is designed to tell a stronger story than "I set up infra and observability." The project focuses on the operational payoff:

- shorten time to deploy and debug services
- catch regressions before they become user-facing incidents
- compare CPU-only autoscaling with workload-aware scaling signals
- create a repeatable environment for rollout, scaling, and failure experiments

## Project Idea

The lab models a small AI-style request path:

- a `gateway` service accepts inference requests and records latency, error, and inflight metrics
- a `model` service simulates bursty, long-tail request handling
- Prometheus, Grafana, Alertmanager, and OpenTelemetry provide metrics, alerts, dashboards, and traces
- KEDA consumes Prometheus signals to scale from **SLO-relevant demand** instead of CPU alone
- Terraform provisions the underlying EKS cluster and network

The goal is to demonstrate something concrete:

> CPU-based HPA often reacts too slowly to bursty, high-variance workloads. A policy based on inflight demand and latency symptoms can hold tail latency down, recover faster from faults, and avoid blind overprovisioning.

## Architecture

```mermaid
flowchart LR
    User["Load Generator"] --> Gateway["gateway API"]
    Gateway --> Model["model service"]
    Gateway --> OTel["OpenTelemetry Collector"]
    Model --> OTel
    Gateway --> Prom["Prometheus scrape"]
    Model --> Prom
    Prom --> Grafana["Grafana dashboards"]
    Prom --> Alert["Alertmanager"]
    Prom --> KEDA["KEDA scaler"]
    KEDA --> Gateway
    TF["Terraform"] --> EKS["AWS EKS cluster"]
    EKS --> Gateway
    EKS --> Model
```

More diagrams and rollout views live in [docs/architecture.md](docs/architecture.md).

## What Makes This Repo Useful

This repo includes both the cloud deployment path **and** a local simulation path:

- `infra/terraform/`: AWS VPC + EKS provisioning
- `deploy/`: Kubernetes manifests, ServiceMonitors, HPA, and KEDA scaling
- `apps/`: Python services for the gateway and model workloads
- `platform/observability/`: Prometheus rules, OpenTelemetry config, and Helm values
- `experiments/`: a no-cloud simulator plus a load generator for collecting before/after evidence
- `docs/`: tutorial, diagrams, experiment design, and resume-ready framing

That means you can:

1. run the simulator locally to generate charts and explain the idea
2. deploy the same architecture to EKS
3. inject faults and compare autoscaling strategies under load

## Quick Start

### 1. Generate local comparison charts

```bash
make simulate
```

This writes SVG charts into `docs/assets/simulator/` so the repo already has visual evidence for the scaling story.

### 2. Provision EKS

```bash
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform plan
terraform apply
```

### 3. Install observability and deploy the app stack

```bash
scripts/bootstrap_cluster.sh
kubectl apply -k deploy/overlays/eks-cpu
```

### 4. Run a bursty load test

```bash
python3 experiments/loadgen.py --url http://<gateway-address>:8000/v1/infer --duration 600 --profile bursty
```

### 5. Inject faults and compare recovery

```bash
scripts/fault_injection.sh slowdown
scripts/fault_injection.sh recover
scripts/fault_injection.sh restart-model
```

Switch to the SLO-aware policy when you are ready to compare:

```bash
kubectl delete hpa -n ai-lab model-cpu
kubectl apply -k deploy/overlays/eks-slo
```

## Suggested Experiments

Run the same workload twice:

1. with CPU-only HPA enabled
2. with the KEDA Prometheus-based policy enabled

Compare:

- p95 and p99 latency during traffic bursts
- queue or inflight pressure during scale-up
- recovery time after a downstream slowdown
- error rate during rollouts or pod restarts
- pod-seconds as a cost proxy

The simulator already renders an illustrative version of this comparison in:

- `docs/assets/simulator/p95-latency.svg`
- `docs/assets/simulator/replicas.svg`
- `docs/assets/simulator/queue-depth.svg`
- `docs/assets/simulator/summary.svg`

![Simulator summary](docs/assets/simulator/summary.svg)

## Resume Framing

The point of the project is not just that EKS and observability were set up. The stronger framing is:

- the platform became reusable for realistic rollout, scaling, and failure testing
- signals turned into actionable alerts and dashboards
- autoscaling decisions became aligned with service behavior, not just machine saturation

Suggested bullets are in [docs/resume-bullets.md](docs/resume-bullets.md).

## Docs

- [docs/tutorial.md](docs/tutorial.md): end-to-end build and experiment walkthrough
- [docs/architecture.md](docs/architecture.md): architecture, request path, and scaling loops
- [docs/experiments.md](docs/experiments.md): how to gather evidence and report results
- [docs/resume-bullets.md](docs/resume-bullets.md): polished bullets for resumes or portfolio writeups
