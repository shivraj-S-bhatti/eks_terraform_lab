# Tutorial

This walkthrough takes the lab from zero to an experiment you can talk through in an interview.

## 1. Prerequisites

- AWS account with permission to create VPC, IAM, and EKS resources
- `terraform`, `aws`, `kubectl`, `helm`, and `docker`
- a container registry you can push to, such as GHCR or ECR

## 2. Provision the Cluster

```bash
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform plan
terraform apply
aws eks update-kubeconfig --region us-east-1 --name eks-terraform-lab-dev
```

Why this matters:

- the VPC and EKS layout are reproducible
- node sizing is explicit, which makes scaling experiments easier to compare later

## 3. Build and Push Service Images

Update the image references in:

- `deploy/base/gateway.yaml`
- `deploy/base/model.yaml`

Then build and push:

```bash
docker build -f apps/gateway/Dockerfile -t <registry>/gateway:latest .
docker build -f apps/model/Dockerfile -t <registry>/model:latest .
docker push <registry>/gateway:latest
docker push <registry>/model:latest
```

## 4. Install Observability

```bash
scripts/bootstrap_cluster.sh
```

This installs:

- `kube-prometheus-stack`
- `keda`
- the OpenTelemetry Collector
- alert rules for latency, error budget burn, and saturation

## 5. Deploy the CPU-Only Baseline

```bash
kubectl apply -k deploy/overlays/eks-cpu
kubectl get svc -n ai-lab gateway
```

Grab the `EXTERNAL-IP` from the `gateway` service and use it as the load target.

## 6. Run the Bursty Experiment

```bash
python3 experiments/loadgen.py \
  --url http://<gateway-address>:8000/v1/infer \
  --duration 600 \
  --profile bursty \
  --output cpu-baseline.csv
```

Watch:

- p95 latency
- model inflight requests
- replica count
- gateway error rate

## 7. Switch to SLO-Aware Scaling

```bash
kubectl delete hpa -n ai-lab model-cpu
kubectl apply -k deploy/overlays/eks-slo
```

Run the exact same load again:

```bash
python3 experiments/loadgen.py \
  --url http://<gateway-address>:8000/v1/infer \
  --duration 600 \
  --profile bursty \
  --output slo-aware.csv
```

The comparison is only meaningful if the workload, node pool, and service versions stay the same.

## 8. Failure Injection And Debugging

Simulate a downstream slowdown:

```bash
scripts/fault_injection.sh slowdown 180
```

Clear it:

```bash
scripts/fault_injection.sh recover
```

Restart the model pods:

```bash
scripts/fault_injection.sh restart-model
```

Useful things to inspect while the fault is active:

- `kubectl get pods -n ai-lab -w`
- Grafana panels for p95 latency and inflight requests
- Alertmanager firing alerts
- collector logs for trace spans crossing `gateway` and `model`

## 9. What To Capture For The Final Writeup

Screenshots or exported panel data for:

- p95 latency during the largest burst
- replica count over time
- recovery time after slowdown
- error rate during rollout or restart
- pod-seconds as a rough cost proxy

## 10. Interview-Ready Story

The strongest story is not that EKS, Prometheus, and Grafana were installed. It is:

1. CPU-based scaling hid a service-level problem until tail latency and queues were already bad.
2. Prometheus-exposed service signals made the problem visible.
3. KEDA let the system scale on those service signals directly.
4. Alerts and traces reduced guesswork during failure injection.
