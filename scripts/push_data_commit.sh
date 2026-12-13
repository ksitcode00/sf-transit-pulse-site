#!/usr/bin/env bash
set -euo pipefail

push_log="$(mktemp)"
trap 'rm -f "${push_log}"' EXIT
previous_error=

# Keep one full diagnostic for each consecutive group of identical failures.
report_error() {
  if [[ "$1" != "${previous_error}" ]]; then
    printf '%s\n' "$1" >&2
    previous_error="$1"
  fi
}

# Back off after transient GitHub failures or main-branch races; never force-push.
for attempt in 1 2 3 4 5; do
  if git fetch origin main 2>"${push_log}"; then
    if ! git rebase origin/main; then
      git rebase --abort || true
      echo "Data commit conflicts with a newer main commit; review required." >&2
      exit 1
    fi
    if git push origin HEAD:main 2>"${push_log}"; then
      cat "${push_log}" >&2
      exit 0
    fi
  fi

  git_error="$(<"${push_log}")"
  report_error "${git_error}"
  case "${git_error}" in
    *"Permission to "*denied*|*"Permission denied"*|*"requested URL returned error: 401"*|*"requested URL returned error: 403"*)
      echo "GitHub denied data publication. Check workflow token permissions and branch rules." >&2
      exit 1
      ;;
  esac

  if [ "${attempt}" -lt 5 ]; then
    case "${attempt}" in
      1) delay=5 ;;
      2) delay=10 ;;
      3) delay=20 ;;
      4) delay=30 ;;
    esac
    echo "Data publication attempt ${attempt} failed; retrying in ${delay}s." >&2
    sleep "${delay}"
  fi
done

echo "Could not publish the data commit after five safe attempts." >&2
exit 1
