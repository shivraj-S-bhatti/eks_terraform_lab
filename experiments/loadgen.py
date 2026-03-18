#!/usr/bin/env python3
"""Dependency-free load generator for the ai-lab gateway."""

from __future__ import annotations

import argparse
import csv
import json
import random
import statistics
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


def profile_rate(profile: str, second: int) -> int:
    if profile == "steady":
        return 8
    if profile == "staircase":
        return 6 + (second // 90) * 3

    rate = 6
    if 60 <= second < 140:
        rate += 8
    if 200 <= second < 260:
        rate += 16
    if 320 <= second < 350:
        rate += 10
    if 420 <= second < 470:
        rate += 22
    return rate


def send_request(url: str, timeout: float, rng: random.Random) -> tuple[float, int]:
    body = json.dumps(
        {
            "prompt": "classify request hot path",
            "tokens": rng.choice([64, 128, 256, 512]),
            "priority": rng.choice(["interactive", "standard", "standard", "batch"]),
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response.read()
            status = response.status
    except urllib.error.HTTPError as exc:
        status = exc.code
    except urllib.error.URLError:
        status = 599
    latency_ms = (time.perf_counter() - start) * 1000.0
    return latency_ms, status


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="Gateway infer URL.")
    parser.add_argument("--duration", type=int, default=600, help="Run length in seconds.")
    parser.add_argument("--profile", choices=["bursty", "steady", "staircase"], default="bursty")
    parser.add_argument("--timeout", type=float, default=8.0)
    parser.add_argument("--workers", type=int, default=48)
    parser.add_argument("--output", default="loadgen-results.csv")
    args = parser.parse_args()

    rng = random.Random(17)
    rows: list[list[str | int | float]] = []
    latencies: list[float] = []
    success_count = 0

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for second in range(args.duration):
            rate = profile_rate(args.profile, second)
            tick_start = time.perf_counter()
            futures = [pool.submit(send_request, args.url, args.timeout, rng) for _ in range(rate)]
            for future in as_completed(futures):
                latency_ms, status = future.result()
                latencies.append(latency_ms)
                success_count += int(200 <= status < 300)
                rows.append([second, rate, round(latency_ms, 3), status])

            sleep_for = max(0.0, 1.0 - (time.perf_counter() - tick_start))
            time.sleep(sleep_for)

    output_path = Path(args.output)
    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["second", "scheduled_rps", "latency_ms", "status"])
        writer.writerows(rows)

    ordered = sorted(latencies)
    p50 = statistics.median(ordered) if ordered else 0.0
    p95_index = max(0, int(len(ordered) * 0.95) - 1)
    p95 = ordered[p95_index] if ordered else 0.0
    success_rate = (success_count / len(rows) * 100.0) if rows else 0.0

    print(f"wrote {output_path}")
    print(f"requests={len(rows)} success_rate={success_rate:.2f}% p50={p50:.1f}ms p95={p95:.1f}ms")


if __name__ == "__main__":
    main()
