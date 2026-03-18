#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OBSERVABILITY_NS="${OBSERVABILITY_NS:-observability}"

helm repo add prometheus-community https://prometheus-community.github.io/helm-charts >/dev/null
helm repo add kedacore https://kedacore.github.io/charts >/dev/null
helm repo update >/dev/null

kubectl create namespace "${OBSERVABILITY_NS}" --dry-run=client -o yaml | kubectl apply -f -

helm upgrade --install kube-prom-stack prometheus-community/kube-prometheus-stack \
  --namespace "${OBSERVABILITY_NS}" \
  --values "${ROOT_DIR}/platform/observability/kube-prometheus-stack-values.yaml"

helm upgrade --install keda kedacore/keda \
  --namespace keda \
  --create-namespace

kubectl apply -f "${ROOT_DIR}/platform/observability/otel-collector.yaml"
kubectl apply -f "${ROOT_DIR}/platform/observability/prometheus-rules.yaml"

cat <<EOF
Observability stack installed.

Next steps:
  kubectl apply -k ${ROOT_DIR}/deploy/overlays/eks-cpu
  kubectl apply -k ${ROOT_DIR}/deploy/overlays/eks-slo
EOF
