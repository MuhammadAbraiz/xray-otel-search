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

## Run it

You need Linux arm64, Python 3.12, `jq`, AWS Emulator 1.0.826 and OpenTelemetry Collector contrib 0.166.0.

1. Download `otelcol-contrib_0.166.0_linux_arm64.tar.gz` from the
   [v0.166.0 release](https://github.com/open-telemetry/opentelemetry-collector-releases/releases/tag/v0.166.0). Check that its SHA-256 is
   `595e0f99e24d6e161f6fb4a0deea28ac18c4b93c5a4ee482fd3c0f85cbf15582`, then extract `otelcol-contrib` into `vendor/otelcol-0.166.0/`.
2. `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`
3. `EMULATOR_ENV=/path/to/emulator-env.sh ./run.sh my-run`
4. `./show_segment.sh results/raw/my-run sdk default indexed enduser`

`EMULATOR_ENV` is a file that sets `EMU_HOME`, `EMU_BIN`, `EMU_FILES`, `EMU_PORT`, `AWS_ENDPOINT_URL`, the Region and the emulator's
credentials. `results/` has four runs of the same code.

## Cost and cleanup

This project never connects to real AWS, so there are no AWS charges or resources to delete. The Collector download is about 104 MB.
Each run starts an empty emulator, then stops it and the Collector at the end. To remove the local files, delete `.venv/`, `vendor/` and
`results/raw/`. If a run is killed, check that both programs have stopped.

## Licence

[MIT](LICENSE), Abraiz Bashir.
