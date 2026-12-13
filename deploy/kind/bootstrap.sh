#!/usr/bin/env bash
set -euo pipefail

# Bootstrap a local kind cluster and install HeatCheck via Helm.
# Prerequisites: docker, kind, kubectl, helm.

kind create cluster --config deploy/kind/cluster.yaml
docker build -t heatcheck/core-api:0.1.0 ./core-api
docker build -t heatcheck/ml-service:0.1.0 ./ml-service
docker build -t heatcheck/web:0.1.0 ./web

kind load docker-image heatcheck/core-api:0.1.0 --name heatcheck-local
kind load docker-image heatcheck/ml-service:0.1.0 --name heatcheck-local
kind load docker-image heatcheck/web:0.1.0 --name heatcheck-local

helm upgrade --install heatcheck deploy/helm/heatcheck --namespace heatcheck --create-namespace
kubectl -n heatcheck rollout status deployment/heatcheck-web --timeout=120s
