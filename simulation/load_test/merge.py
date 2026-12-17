"""Merge raw results of parallel load-test shards and check the SLOs on the combined latencies.

    python -m load_test.merge shard1.json shard2.json ...

One Python asyncio process tops out around 100 req/s of client work, so larger tests run several shards
(e.g. 4 containers with --users 10 --trucks 100 --raw --no-slo --json shardN.json) and merge them here.
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

from load_test.__main__ import SLO_ERROR_RATE, SLO_P95_MS, pct


def main(files: list[str]) -> int:
    lat: dict[str, list[float]] = defaultdict(list)
    errs: dict[str, int] = defaultdict(int)
    elapsed = 0
    for f in files:
        d = json.loads(Path(f).read_text(encoding="utf-8"))
        elapsed = max(elapsed, d["elapsed_s"])
        for k, v in d["raw_ms"].items():
            lat[k] += v
        for k, v in d.get("errors", {}).items():
            errs[k] += sum(v.values())
    failed = []
    print(f"{'endpoint':22} {'reqs':>7} {'rps':>7} {'p50':>7} {'p95':>7} {'p99':>7} {'max':>7}  errors")
    for k in sorted(lat):
        v = lat[k]
        p95 = pct(v, 95)
        print(f"{k:22} {len(v):>7} {len(v) / elapsed:>7.1f} {pct(v, 50):>7.0f} {p95:>7.0f} {pct(v, 99):>7.0f} {max(v):>7.0f}  {errs[k] or '-'}")
        if p95 > SLO_P95_MS.get(k, 1000):
            failed.append(f"{k} p95 {p95:.0f} ms > {SLO_P95_MS.get(k)} ms")
        if errs[k] / len(v) > SLO_ERROR_RATE:
            failed.append(f"{k} error rate {errs[k] / len(v):.1%}")
    total = sum(len(v) for v in lat.values())
    print(f"\ntotal {total} requests in ~{elapsed}s = {total / elapsed:.0f} req/s; GPS fixes/s = {len(lat['gps.ingest']) / elapsed:.0f}")
    print("SLO: " + ("PASS" if not failed else "FAIL\n  - " + "\n  - ".join(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
