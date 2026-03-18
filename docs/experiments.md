# Experiments

This document defines what evidence to collect and how to explain it.

## Primary Question

Does scaling on service-level demand and latency signals improve behavior for bursty AI-style traffic compared with CPU-only HPA?

## Success Criteria

- p95 latency stays closer to a 900 ms target during bursts
- queue growth is lower during step-ups in traffic
- recovery from a slowdown or restart is faster
- error rate is lower under stress
- pod-seconds do not grow disproportionately

## Recommended Experiment Matrix

| Variant | Scaling input | Expectation |
| --- | --- | --- |
| CPU baseline | CPU utilization only | Slower reaction, larger backlog |
| SLO-aware | Prometheus signals via KEDA | Faster reaction, lower tail latency |
| Faulted CPU baseline | CPU only + slowdown injected | Alert late, slower recovery |
| Faulted SLO-aware | KEDA + slowdown injected | Faster isolation and recovery |

## Illustrative Simulator Output

The committed SVGs are produced by `make simulate`. They are **illustrative local outputs**, not claims about a live EKS run.

| Policy | Peak p95 latency | Peak queue depth | Error rate | Recovery after biggest burst | Pod-seconds |
| --- | --- | --- | --- | --- | --- |
| CPU-only HPA | 28,090 ms | 1,382.5 | 10.63% | 95 s | 7,242 |
| SLO-aware | 5,158 ms | 249.7 | 1.80% | 65 s | 6,357 |

Even in this simple model, the point is visible:

- queue pressure becomes visible sooner
- p95 remains dramatically lower
- recovery happens faster after the largest burst
- capacity is not simply maxed out forever

## Real Cluster Metrics To Export

PromQL queries worth saving:

```promql
histogram_quantile(0.95, sum(rate(gateway_request_latency_seconds_bucket[5m])) by (le))
```

```promql
histogram_quantile(0.95, sum(rate(model_request_latency_seconds_bucket[5m])) by (le))
```

```promql
sum(model_inflight_requests)
```

```promql
sum(rate(gateway_requests_total{outcome="error"}[5m])) / sum(rate(gateway_requests_total[5m]))
```

```promql
sum(kube_deployment_status_replicas{deployment="model", namespace="ai-lab"})
```

## Error Budget And SLO Reporting

A lightweight starting point:

- availability SLO: 99% successful gateway responses
- latency SLO: p95 under 900 ms for interactive traffic

What makes the project stronger is the connection between those targets and the actual control loop:

- Prometheus rules page on the same latency target that the experiment cares about
- KEDA scales on metrics related to the same symptom
- the runbook explains what to inspect first when the alert fires

## Reporting Template

If you write up results after a real EKS run, keep the summary concise:

1. workload shape
2. scaling policy
3. peak p95
4. recovery time
5. error rate
6. pod-seconds
7. the debugging signal that made the fault obvious
