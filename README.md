# X-Ray searches after moving to OpenTelemetry

I wanted to see which X-Ray searches stop working after a move to OpenTelemetry. I sent the same orders through the X-Ray SDK and through
OpenTelemetry (real Collector, `awsxray` exporter) and stored them in AWS Emulator. Then I ran the same searches on each version and
checked the trace IDs.

**The searches run on AWS Emulator 1.0.826, not real X-Ray.** The code refuses any endpoint except `127.0.0.1` and any account except
the emulator's. A small UDP receiver takes the place of the X-Ray daemon.

| Search | SDK | Default | `indexed_attributes` or `aws.xray.annotations` | `indexed_attributes` + `enduser.id` |
|---|---|---|---|---|
| `annotation[order_id]` | found | none | found | found |
| `user` | found | none | none | found |

Each `user.id` version left X-Ray's `user` field empty.

## The comparison and the regression check

- **`lab/compare.py` makes the comparison.** It saves what every search found in `report.json`, even if that isn't the result you'd want. It
  also counts matches from other versions and from traces the script didn't send.
- **`lab/regression.py` is the pass/fail check.** It has a list of expected results for each version. `compare.py` runs it at the end and
  exits with 1 if a search finds too much or too little, a query is invalid, or an expected trace ID is missing.

**The expected results come from AWS Emulator 1.0.826, so they aren't a check for real X-Ray.** For example, the emulator's `error = true`
search leaves out the 429. Run the offline tests with `.venv/bin/python -m pytest -q tests`.

## Run it

You need Linux arm64, Python 3.12, `jq`, AWS Emulator 1.0.826 and OpenTelemetry Collector contrib 0.166.0.

1. Download `otelcol-contrib_0.166.0_linux_arm64.tar.gz` from the
   [v0.166.0 release](https://github.com/open-telemetry/opentelemetry-collector-releases/releases/tag/v0.166.0). Check that its SHA-256 is
   `595e0f99e24d6e161f6fb4a0deea28ac18c4b93c5a4ee482fd3c0f85cbf15582`, then extract `otelcol-contrib` into `vendor/otelcol-0.166.0/`.
2. `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`
3. `EMULATOR_ENV=/path/to/emulator-env.sh ./run.sh my-run`
4. `./show_segment.sh results/raw/my-run sdk default indexed enduser`

`EMULATOR_ENV` is a file that sets `EMU_HOME`, `EMU_BIN`, `EMU_FILES`, `EMU_PORT`, `AWS_ENDPOINT_URL`, the Region and the emulator's
credentials. `results/v1-check-1` to `-3` and `results/v1-shot-1` are from the v1.0.0 code. `final-1` to `-3` and `shot-1` are from commit `756d70a`, before I
added the regression check. Their `report.json` format is different, so `regression.py` can't read them. All eight runs give the same table.

## Cost and cleanup

This project never connects to real AWS, so there are no AWS charges or resources to delete. The Collector download is about 104 MB.
Each run starts an empty emulator, then stops it and the Collector at the end. To remove the local files, delete `.venv/`, `vendor/` and
`results/raw/`. If a run is killed, check that both programs have stopped.

## Licence

[MIT](LICENSE), Abraiz Bashir.
