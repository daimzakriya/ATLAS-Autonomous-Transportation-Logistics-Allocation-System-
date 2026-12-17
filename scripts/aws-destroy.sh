#!/usr/bin/env bash
# Removes ALL RoadOS AWS resources for the environment (data is deleted). Asks for confirmation.
set -euo pipefail
cd "$(dirname "$0")/../infrastructure/terraform/envs/staging"
read -r -p "Destroy roados-staging and all its data? Type 'destroy': " ok
[ "$ok" = "destroy" ] || { echo aborted; exit 1; }
helm -n roados uninstall roados || true   # removes the ALB created by the ingress first
terraform destroy -var "github_repository=${GITHUB_REPOSITORY:?set GITHUB_REPOSITORY=owner/repo}"
