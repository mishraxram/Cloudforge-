#!/usr/bin/env bash
# One-time repo setup: create the `development` integration branch and
# protect `main` so code can only land there via a PR with green CI.
#
# Run this ONCE from your own machine with an admin-authenticated gh CLI:
#     bash scripts/setup_protection.sh
#
# Requires: git, gh (authenticated as a repo admin). Idempotent: safe to
# re-run; it never force-pushes or deletes anything.
set -euo pipefail

REPO="mishraxram/Cloudforge-"

command -v gh >/dev/null || { echo "gh CLI not found: https://cli.github.com" >&2; exit 1; }
gh auth status >/dev/null || { echo "gh not authenticated. Run: gh auth login" >&2; exit 1; }

cd "$(git rev-parse --show-toplevel)"
git fetch origin main development --quiet || git fetch origin main --quiet

# 1) development branch (long-lived integration branch) -------------------
if git ls-remote --exit-code --heads origin development >/dev/null 2>&1; then
  echo "✓ branch 'development' already exists"
else
  git push origin origin/main:refs/heads/development
  echo "✓ created branch 'development' from main"
fi

# 2) protect main ----------------------------------------------------------
# Rules: PR required (0 approvals needed for a solo maintainer, stale
# approvals dismissed), the `all-green` CI gate must pass and be up to
# date, no force-pushes, no deletions. enforce_admins=false leaves the
# owner an emergency bypass; turn it on once the workflow is routine.
gh api -X PUT "repos/${REPO}/branches/main/protection" --input - <<'JSON'
{
  "required_status_checks": {
    "strict": true,
    "contexts": ["all-green"]
  },
  "enforce_admins": false,
  "required_pull_request_reviews": {
    "dismiss_stale_reviews": true,
    "require_code_owner_reviews": false,
    "required_approving_review_count": 0
  },
  "restrictions": null,
  "required_conversation_resolution": true,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON
echo "✓ main is now protected (PR + all-green required)"

# 3) verify ----------------------------------------------------------------
gh api "repos/${REPO}/branches/main/protection" \
  --jq '"required checks: " + (.required_status_checks.contexts | join(", "))'
echo
echo "Workflow from now on:"
echo "  feature branches off development -> PR -> development (CI green)"
echo "  -> release PR development -> main (protected, all-green gate)"
