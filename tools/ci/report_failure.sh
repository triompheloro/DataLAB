#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Opens or updates the issue of a failing scheduled suite (ci-cd.md, "Scheduled runs").
# Usage: report_failure.sh SUITE. Needs GH_TOKEN with issues: write, and GITHUB_* variables.
set -euo pipefail

suite="$1"
title="Scheduled suite failing: $suite"
run_url="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID"
body="The $suite run failed on commit $GITHUB_SHA: $run_url"

gh label create "$suite" --color B60205 --description "Failures of the $suite scheduled run" --force
existing="$(gh issue list --label "$suite" --state open --search "in:title \"$title\"" --json number --jq '.[0].number // empty')"
if [[ -n "$existing" ]]; then
  gh issue comment "$existing" --body "$body"
else
  gh issue create --title "$title" --label "$suite" --body "$body"
fi
