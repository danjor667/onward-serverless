#!/usr/bin/env bash
# Build and deploy one environment. Email addresses are arguments, never stored in the repo.
#
#   scripts/deploy.sh <test|prod> <rider1,rider2,...> <sender>
#
# If the sender is already an SES identity in the target Region, it is reused, not created.
# The Amplify frontend is included when GITHUB_REPO_URL is set (default: this repo's origin).
set -euo pipefail
cd "$(dirname "$0")/.."

env="${1:?usage: scripts/deploy.sh <test|prod> <riders> <sender>}"
riders="${2:?rider emails, comma-separated}"
sender="${3:?sender email}"
region="$(sed -n "/^\[$env.deploy.parameters\]/,/^\[/s/^region *= *\"\(.*\)\"/\1/p" samconfig.toml)"
create_sender=true
aws sesv2 get-email-identity --region "$region" --email-identity "$sender" >/dev/null 2>&1 && create_sender=false
repo="${GITHUB_REPO_URL-$(git remote get-url origin 2>/dev/null | sed -E 's#^git@github.com:#https://github.com/#; s#\.git$##')}"

# Prefer the project virtualenv (.venv, gitignored), then sam on PATH.
SAM="${SAM:-$( [[ -x .venv/bin/sam ]] && echo .venv/bin/sam || echo sam )}"
"$SAM" build
"$SAM" deploy --config-env "$env" --no-confirm-changeset --parameter-overrides \
  "ProjectName=onward" "Stage=$env" "GitHubBranch=main" \
  "RiderEmails=$riders" "SenderEmail=$sender" \
  "CreateSenderIdentity=$create_sender" "GitHubRepositoryUrl=$repo"
