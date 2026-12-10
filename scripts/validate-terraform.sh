#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "==> Checking Terraform formatting across infrastructure/"
terraform fmt -check -recursive "${ROOT_DIR}/infrastructure"

for env in dev prod mock; do
  env_dir="${ROOT_DIR}/infrastructure/environments/${env}"
  echo "==> Initializing & validating environment: ${env}"
  terraform -chdir="${env_dir}" init -backend=false -input=false -no-color >/dev/null
  terraform -chdir="${env_dir}" validate -no-color
done

echo "==> Running mock Terraform plans for dev and prod profiles"
terraform -chdir="${ROOT_DIR}/infrastructure/environments/mock" plan -var-file="dev.tfvars" -input=false -no-color >/dev/null
terraform -chdir="${ROOT_DIR}/infrastructure/environments/mock" plan -var-file="prod.tfvars" -input=false -no-color >/dev/null

echo "All Terraform format, validate, and mock plan checks passed."
