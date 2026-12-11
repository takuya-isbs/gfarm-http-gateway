#!/usr/bin/env bash
set -euo pipefail

ref_name=${1:?Missing branch name}
label=${2:?Missing target label}

if git push origin "HEAD:${ref_name}"; then
    exit 0
fi

git fetch origin "${ref_name}"
non_bot=$(git log --format='%an' "HEAD..FETCH_HEAD" | grep -vx 'github-actions\[bot\]' || true)
other_files=$(git diff --name-only "HEAD..FETCH_HEAD" | grep -vxE 'server/requirements\.txt|server/frontend/app/react-app/package-lock\.json' || true)
if [[ -n "${non_bot}" || -n "${other_files}" ]]; then
    echo "::error::Failed to push ${label}. The branch advanced with non-lockfile or non-bot commits; re-run after the new push's tests complete." >&2
    exit 1
fi

git rebase FETCH_HEAD
git push origin "HEAD:${ref_name}"
