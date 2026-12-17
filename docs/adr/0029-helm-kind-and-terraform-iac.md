# ADR-0029: Local Kubernetes (Helm + kind) and AWS Reference Terraform (Validated, Not Deployed)

Status: Accepted

## Context
HeatCheck targets Nike ITC platform/backend engineering standards, which include container orchestration (Kubernetes/Helm) and Infrastructure as Code (Terraform on AWS). We need reproducible, linted, security-scanned manifests without incurring cloud spend or falsely claiming an AWS deployment that did not happen.

## Decision
1. **Helm Chart & `kind` (`deploy/helm/heatcheck/`, `deploy/kind/`):**
   - Provide a Helm chart deploying `core-api`, `ml-service`, and `web` with readiness/liveness probes, CPU/memory requests and limits, non-root security contexts, ConfigMaps, and an `HorizontalPodAutoscaler` (`HPA`) on `core-api`.
   - Validate in CI via `helm lint` and `helm template`. Run on a local `kind` cluster in Phase 7b if `kind`/`kubectl`/`helm` are available; otherwise state honestly that it was linted/templated in CI and not deployed to `kind`.
2. **AWS Reference Terraform (`deploy/terraform/`):**
   - Define a modular AWS reference architecture (VPC with public/private subnets, ECS Fargate services for `core-api`, `ml-service`, and `web`, RDS PostgreSQL 16, ElastiCache Redis 7, and an architecture note on MSK vs. self-managed Redpanda/Kafka; zero hardcoded secrets).
   - Validate in GitHub Actions CI via `terraform fmt -check`, `terraform validate`, `tflint`, and `trivy config`.
   - Explicitly document across README and docs as **"IaC validated, not deployed"** unless actually applied to an AWS account.

## Alternatives Considered
- **Live AWS deployment:** Incurs ongoing RDS/ECS/NAT Gateway costs for a portfolio repo.
- **Skipping IaC:** Leaves a gap against platform engineering expectations.

## Consequences
- **Positive:** Clean, static-analysis-verified Kubernetes and AWS IaC artifacts in CI at zero cloud cost.
- **Negative:** Live AWS runtime behavior (IAM edge cases, RDS failover, ALB TLS) is not exercised and will not be claimed.
