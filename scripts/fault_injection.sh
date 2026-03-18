#!/usr/bin/env bash
set -euo pipefail

NAMESPACE="${NAMESPACE:-ai-lab}"
ACTION="${1:-}"
VALUE="${2:-180}"

if [[ -z "${ACTION}" ]]; then
  echo "usage: $0 {slowdown|error-spike|recover|restart-model|bad-rollout}"
  exit 1
fi

case "${ACTION}" in
  slowdown)
    kubectl -n "${NAMESPACE}" set env deployment/model MODEL_SLOWDOWN_PERCENT="${VALUE}"
    ;;
  error-spike)
    kubectl -n "${NAMESPACE}" set env deployment/model MODEL_FAILURE_PERCENT="${VALUE}"
    ;;
  recover)
    kubectl -n "${NAMESPACE}" set env deployment/model MODEL_SLOWDOWN_PERCENT="0" MODEL_FAILURE_PERCENT="0"
    ;;
  restart-model)
    kubectl -n "${NAMESPACE}" rollout restart deployment/model
    ;;
  bad-rollout)
    kubectl -n "${NAMESPACE}" set image deployment/model model=example.invalid/ai-lab/model:broken
    ;;
  *)
    echo "unknown action: ${ACTION}"
    exit 1
    ;;
esac

kubectl -n "${NAMESPACE}" rollout status deployment/model --timeout=180s
