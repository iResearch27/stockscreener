#!/usr/bin/env bash
# Decides whether a SCHEDULED run is still needed.
#
# GitHub runs scheduled workflows late (hours) or drops them. Each tracker therefore has three schedules a few hours apart, and
# every scheduled run first asks: did a run of this workflow already succeed since the last NSE session closed (15:45 IST)?
# If yes this run stops (skip=true) so there is one run and one email per trading day, whichever schedule GitHub fires first.
# A run that is late still counts for the session it belongs to: a run at 01:00 IST belongs to the previous day's session.
# Manual runs never come here. If the run history cannot be read the run goes ahead (better a duplicate than a gap).
#
# Needs: GH_TOKEN (the job's github.token, permission actions: read), GITHUB_REPOSITORY, GITHUB_WORKFLOW, GITHUB_OUTPUT.
# GATE_NOW can be set to a date string for testing.
set -u
export TZ=Asia/Kolkata
NOW="${GATE_NOW:-now}"
hm=$(date -d "$NOW" +%H%M)
d=$(date -d "$NOW" +%F)
if [ "$((10#$hm))" -lt 1545 ]; then d=$(date -d "$d -1 day" +%F); fi
while [ "$(date -d "$d" +%u)" -ge 6 ]; do d=$(date -d "$d -1 day" +%F); done
since=$(date -u -d "$d 15:45 +0530" +%Y-%m-%dT%H:%M:%SZ)
echo "Session being covered: $d (closed $since). Looking for a successful run since then."

n=$(gh run list --repo "$GITHUB_REPOSITORY" --workflow "$GITHUB_WORKFLOW" --status success --created ">=$since" --limit 50 --json databaseId --jq 'length' 2>/dev/null)
if ! [[ "$n" =~ ^[0-9]+$ ]]; then
  echo "Could not read the run history; running anyway."
  exit 0
fi
echo "Successful runs since then: $n"
if [ "$n" -gt 0 ]; then
  echo "This session has already been covered: skipping this run."
  echo "skip=true" >> "$GITHUB_OUTPUT"
fi
