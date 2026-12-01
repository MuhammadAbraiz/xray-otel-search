"""EMULATOR ONLY. Send the same order through the X-Ray SDK and OpenTelemetry, then run the same searches.

It saves what each search found in report.json, even when that isn't what you'd want. Then regression.py compares
the report with the results I expect for each variant. If anything is different, the script exits with 1.

Usage: python lab/compare.py OUTPUT_FOLDER
"""
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import boto3

sys.path.insert(0, str(Path(__file__).resolve().parent))
from regression import verdict  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
COLLECTOR = ROOT / "vendor/otelcol-0.166.0/otelcol-contrib"
ACCOUNT = "000000000000"
OTLP_PORT = 4399
STATUSES = (200, 404, 429, 500)


def make_xray():
    endpoint = os.environ.get("AWS_ENDPOINT_URL", "")
    if urlparse(endpoint).hostname != "127.0.0.1":
        raise RuntimeError("This lab only runs on the local emulator")
    if any(k.startswith("AWS_ENDPOINT_URL_") for k in os.environ):
        raise RuntimeError("Per-service endpoints are set")
    sts = boto3.client("sts", region_name="us-west-2", endpoint_url=endpoint)
    if sts.get_caller_identity()["Account"] != ACCOUNT:
        raise RuntimeError("Not the emulator account")
    return boto3.client("xray", region_name="us-west-2", endpoint_url=endpoint)


# ---------- old path: X-Ray SDK -> UDP -> PutTraceSegments ----------
class UdpDaemon(threading.Thread):
    """Stands in for the X-Ray daemon: passes each segment on unchanged."""
    def __init__(self, xray):
        super().__init__(daemon=True)
        self.xray, self.sent, self.unprocessed = xray, [], []
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]

    def run(self):
        while True:
            data, _ = self.sock.recvfrom(65535)
            doc = data.decode().split("\n", 1)[1]
            r = self.xray.put_trace_segments(TraceSegmentDocuments=[doc])
            self.unprocessed += r["UnprocessedTraceSegments"]
            self.sent.append(json.loads(doc))


def send_sdk(xray):
    from aws_xray_sdk.core import xray_recorder
    d = UdpDaemon(xray)
    d.start()
    xray_recorder.configure(service="shop-sdk", sampling=False, daemon_address=f"127.0.0.1:{d.port}",
                            context_missing="RUNTIME_ERROR", plugins=())
    traces = {}
    for status in STATUSES:
        seg = xray_recorder.begin_segment("shop-sdk")
        seg.put_annotation("order_id", f"sdk-{status}")
        seg.put_annotation("shop.order_id", f"sdk-{status}")
        seg.set_user(f"user-sdk-{status}")
        seg.put_http_meta("method", "GET")
        seg.put_http_meta("url", "http://shop.test/order")
        seg.put_http_meta("status", status)
        traces[status] = seg.trace_id
        xray_recorder.end_segment()
    end = time.monotonic() + 15
    while len(d.sent) < len(STATUSES) and time.monotonic() < end:
        time.sleep(0.2)
    if len(d.sent) != len(STATUSES) or d.unprocessed:
        raise RuntimeError(f"SDK segments: {len(d.sent)} sent, unprocessed {d.unprocessed}")
    return traces


# ---------- new path: OpenTelemetry -> Collector -> awsxray exporter ----------
def send_otel(label, config, user_key, annotations, out):
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExportResult
    from opentelemetry.trace import SpanKind, Status, StatusCode

    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", OTLP_PORT)) == 0:
            raise RuntimeError("the OTLP port is in use")
    env = {k: v for k, v in os.environ.items() if k.startswith("AWS_") or k == "PATH"}
    env.update(OTLP_PORT=str(OTLP_PORT), HOME=str(out), SSL_CERT_FILE=os.environ["AWS_CA_BUNDLE"])
    results = []

    class Checked(OTLPSpanExporter):
        def export(self, spans):
            results.append(super().export(spans))
            return results[-1]

    with open(out / f"collector-{label}.log", "w") as log:
        proc = subprocess.Popen([COLLECTOR, "--config", ROOT / "lab" / config], env=env, stdout=log, stderr=log)
        try:
            end = time.monotonic() + 30
            while True:
                with socket.socket() as s:
                    if s.connect_ex(("127.0.0.1", OTLP_PORT)) == 0:
                        break
                if proc.poll() is not None or time.monotonic() > end:
                    raise RuntimeError("the Collector didn't start")
                time.sleep(0.2)
            provider = TracerProvider(resource=Resource({"service.name": f"shop-{label}"}))
            provider.add_span_processor(SimpleSpanProcessor(
                Checked(endpoint=f"http://127.0.0.1:{OTLP_PORT}/v1/traces")))
            tracer, traces = provider.get_tracer("shop"), {}
            for status in STATUSES:
                attrs = {"order_id": f"{label}-{status}", "shop.order_id": f"{label}-{status}",
                         user_key: f"user-{label}-{status}", "http.request.method": "GET",
                         "url.full": "http://shop.test/order", "http.response.status_code": status}
                if annotations:
                    attrs["aws.xray.annotations"] = annotations
                span = tracer.start_span("GET /order", kind=SpanKind.SERVER, attributes=attrs)
                if status >= 500:
                    span.set_status(Status(StatusCode.ERROR))
                t = f"{span.get_span_context().trace_id:032x}"
                traces[status] = f"1-{t[:8]}-{t[8:]}"
                span.end()
            provider.shutdown()
            if results != [SpanExportResult.SUCCESS] * len(STATUSES):
                raise RuntimeError(f"OTLP export results: {results}")
            time.sleep(3)
        finally:
            proc.terminate()
            proc.wait(15)
    return traces


def search(xray, expr, start):
    try:
        pages = xray.get_paginator("get_trace_summaries").paginate(
            StartTime=start, EndTime=time.time() + 5, FilterExpression=expr)
        return {t["Id"] for p in pages for t in p["TraceSummaries"]}
    except xray.exceptions.InvalidRequestException as e:
        return f"InvalidRequestException: {e.response['Error'].get('Message', '')}"


def checks(xray, label, traces, others, start):
    """Report what each search found: this variant's orders, other variants' traces and any trace this run didn't send."""
    mine = {t: status for status, t in traces.items()}
    exprs = {
        "annotation[order_id]": f'annotation[order_id] = "{label}-200"',
        "annotation[shop.order_id]": f'annotation[shop.order_id] = "{label}-200"',
        "annotation[shop_order_id]": f'annotation[shop_order_id] = "{label}-200"',
        "user": f'user = "user-{label}-200"',
        "service": f'service("shop-{label}")',
        "error = true": "error = true",
        "throttle = true": "throttle = true",
        "fault = true": "fault = true",
        "wrong value (control)": 'annotation[order_id] = "nothing-has-this"',
    }
    rows = {}
    for name, expr in exprs.items():
        got = search(xray, expr, start)
        if isinstance(got, str):
            rows[name] = {"expr": expr, "error": got}
            continue
        rows[name] = {"expr": expr, "found": sorted(mine[t] for t in got if t in mine),
                      "other_variants": len(got & others), "unknown": len(got - others - set(mine))}
    return rows


VARIANTS = [  # label, config, user attribute, aws.xray.annotations
    ("default", "collector.yaml", "user.id", None),
    ("indexed", "collector-indexed.yaml", "user.id", None),
    ("spanattr", "collector.yaml", "user.id", ["order_id", "shop.order_id"]),
    ("enduser", "collector-indexed.yaml", "enduser.id", None),
]


def main(out):
    xray, start = make_xray(), time.time() - 5
    sent = {"sdk": send_sdk(xray)}
    for label, config, user_key, annotations in VARIANTS:
        sent[label] = send_otel(label, config, user_key, annotations, out)
    time.sleep(5)
    report, every_id = {}, {t for traces in sent.values() for t in traces.values()}
    for label, traces in sent.items():
        stored = xray.batch_get_traces(TraceIds=list(traces.values()))
        docs = [json.loads(s["Document"]) for t in stored["Traces"] for s in t["Segments"]]
        (out / f"segments-{label}.json").write_text(json.dumps(docs, indent=2, sort_keys=True) + "\n")
        stored_ids = {t["Id"] for t in stored["Traces"]}
        missing = [status for status, t in traces.items() if t not in stored_ids]
        report[label] = {"sent": len(traces), "stored": len(traces) - len(missing), "missing": missing,
                         "searches": checks(xray, label, traces, every_id - set(traces.values()), start)}
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print("traces stored:", {k: f"{v['stored']}/{v['sent']}" for k, v in report.items()})
    print(f"{'search':<28}" + "".join(f"{k:<17}" for k in report))
    for name in report["sdk"]["searches"]:
        cells = []
        for v in report.values():
            r = v["searches"][name]
            cells.append("invalid" if "found" not in r else ",".join(map(str, r["found"])) or "none")
        print(f"{name:<28}" + "".join(f"{x:<17}" for x in cells))
    sys.exit(verdict(report))


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
