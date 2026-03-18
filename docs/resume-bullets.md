# Resume Bullets

## Best Version

```tex
\resumeProjectHeading
  {\textbf{EKS Infrastructure and Observability Lab} $|$ \emph{AWS EKS, Terraform, Prometheus, Grafana, OpenTelemetry, KEDA}}
  {\textit{In Progress}}
\resumeItemListStart
  \resumeItem{Built a repeatable \textbf{AWS EKS} lab with \textbf{Terraform}, cluster bootstrap, service deployment, and observability wiring so AI-style microservices could be exercised under realistic rollout, scaling, and failure scenarios instead of static demo traffic.}
  \resumeItem{Compared CPU-only autoscaling with an \textbf{SLO-aware} policy driven by \textbf{Prometheus} signals and \textbf{KEDA}, using \textbf{Grafana}, \textbf{Alertmanager}, and \textbf{OpenTelemetry} to surface latency regressions, saturation, and trace-linked failures faster during burst and slowdown experiments.}
\resumeItemListEnd
```

## If You Get Stronger Numbers

Use a quantified version once you have real EKS measurements:

```tex
\resumeItem{Implemented an SLO-aware scaling policy using inflight demand and latency signals, improving p95 latency and recovery time under burst traffic compared with CPU-only HPA while keeping pod-seconds within an acceptable cost envelope.}
```

## Why This Framing Works

- it focuses on operational payoff rather than tool listing
- it sounds like platform engineering, not a tutorial
- it makes observability part of a control loop, not a dashboard side quest
