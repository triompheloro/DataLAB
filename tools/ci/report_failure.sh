#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Opens or updates the issue of a failing scheduled suite (ci-cd.md, "Scheduled runs").
# Usage: report_failure.sh SUITE WORKFLOW_FILE. Needs GH_TOKEN with issues: write and actions: read.
# The comment records the first failing commit range: from the last successful run of the
# workflow to the failing commit.
set -euo pipefail

suite="$1"
workflow="$2"
title="Scheduled suite failing: $suite"
run_url="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID"
last_success="$(gh run list --workflow "$workflow" --branch main --status success --limit 1 --json headSha --jq '.[0].headSha // empty')"
range="${last_success:-(no successful run yet)}..$GITHUB_SHA"
body="The $suite run failed on commit $GITHUB_SHA: $run_url. Commit range since the last success: $range"

gh label create "$suite" --color B60205 --description "Failures of the $suite scheduled run" --force
existing="$(gh issue list --label "$suite" --state open --search "in:title \"$title\"" --json number --jq '.[0].number // empty')"
if [[ -n "$existing" ]]; then
  gh issue comment "$existing" --body "$body"
else
  gh issue create --title "$title" --label "$suite" --body "$body"
fi
