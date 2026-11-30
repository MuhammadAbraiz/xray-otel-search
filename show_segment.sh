#!/usr/bin/env bash
# Show how the status-200 order was stored. Usage: ./show_segment.sh RUN_FOLDER VARIANT...
run=$1; shift
for v in "$@"; do
  echo "== $v"
  jq -c '.[] | select(.http.response.status == 200) | {user, annotations, metadata: (.metadata.default // null)}' "$run/segments-$v.json"
done
