#!/usr/bin/env python3
"""Compare CPU-only HPA and SLO-aware autoscaling for a bursty AI-style workload.

The simulator is intentionally simple and dependency-free so it can run anywhere:

- traffic is modeled as requests per second with deterministic burst windows
- each replica has a fixed request-processing budget
- backlog growth increases queue depth and p95 latency
- policies observe the same workload but react on different signals

The output is a set of CSV files plus SVG charts suitable for documentation.
"""

from __future__ import annotations

import argparse
import csv
import math
from dataclasses import dataclass
from pathlib import Path


SIMULATION_SECONDS = 30 * 60
TARGET_P95_MS = 900
BASE_LATENCY_MS = 210
POD_RPS = 11.5


@dataclass(frozen=True)
class PolicyConfig:
    name: str
    min_replicas: int
    max_replicas: int
    scale_up_interval: int
    scale_down_interval: int
    max_up_step: int
    max_down_step: int
    cpu_target: float
    backlog_per_pod_target: float
    inflight_per_pod_target: float


@dataclass
class Point:
    second: int
    arrivals_rps: float
    replicas: int
    cpu_utilization: float
    queue_depth: float
    p95_latency_ms: float
    error_rate: float
    pod_seconds: int


CPU_POLICY = PolicyConfig(
    name="cpu-hpa",
    min_replicas=2,
    max_replicas=14,
    scale_up_interval=45,
    scale_down_interval=150,
    max_up_step=1,
    max_down_step=1,
    cpu_target=0.68,
    backlog_per_pod_target=18.0,
    inflight_per_pod_target=11.0,
)

SLO_POLICY = PolicyConfig(
    name="slo-aware",
    min_replicas=2,
    max_replicas=14,
    scale_up_interval=15,
    scale_down_interval=90,
    max_up_step=3,
    max_down_step=2,
    cpu_target=0.68,
    backlog_per_pod_target=12.0,
    inflight_per_pod_target=10.5,
)


def demand_at(second: int) -> float:
    baseline = 13.5 + 2.8 * math.sin(second / 55.0) + 1.4 * math.sin(second / 17.0)

    burst = 0.0
    if 180 <= second < 330:
        burst += 18.0
    if 620 <= second < 700:
        burst += 41.0
    if 735 <= second < 780:
        burst += 21.0
    if 1080 <= second < 1145:
        burst += 54.0
    if 1280 <= second < 1350:
        burst += 28.0

    return max(4.0, baseline + burst)


def clamp(value: int, lower: int, upper: int) -> int:
    return max(lower, min(upper, value))


def percentile_window(points: list[Point], size: int = 12) -> float:
    if not points:
        return BASE_LATENCY_MS
    window = points[-size:]
    latencies = sorted(point.p95_latency_ms for point in window)
    index = max(0, math.ceil(0.95 * len(latencies)) - 1)
    return latencies[index]


def simulate(policy: PolicyConfig) -> tuple[list[Point], dict[str, float]]:
    replicas = policy.min_replicas
    queue_depth = 0.0
    points: list[Point] = []
    pod_seconds = 0
    cumulative_errors = 0.0
    cumulative_requests = 0.0
    last_scale_up = -policy.scale_up_interval
    last_scale_down = -policy.scale_down_interval

    for second in range(SIMULATION_SECONDS):
        arrivals = demand_at(second)
        capacity = replicas * POD_RPS
        backlog_start = queue_depth + arrivals
        served = min(backlog_start, capacity)
        queue_depth = max(0.0, backlog_start - served)

        inflight = min(backlog_start, capacity * 1.45)
        cpu_utilization = min(1.0, backlog_start / max(capacity, 1.0))
        queue_wait_ms = 0.0 if capacity <= 0 else (queue_depth / capacity) * 1100.0
        contention_ms = max(0.0, (cpu_utilization - 0.82) * 950.0)
        p95_latency_ms = BASE_LATENCY_MS + queue_wait_ms + contention_ms
        error_rate = min(
            0.45,
            max(0.0, (p95_latency_ms - 1200.0) / 3800.0) + max(0.0, queue_depth - 25.0) / 900.0,
        )

        cumulative_errors += arrivals * error_rate
        cumulative_requests += arrivals
        pod_seconds += replicas

        points.append(
            Point(
                second=second,
                arrivals_rps=arrivals,
                replicas=replicas,
                cpu_utilization=cpu_utilization,
                queue_depth=queue_depth,
                p95_latency_ms=p95_latency_ms,
                error_rate=error_rate,
                pod_seconds=pod_seconds,
            )
        )

        desired = replicas
        if policy.name == "cpu-hpa":
            if second - last_scale_up >= policy.scale_up_interval:
                desired_cpu = math.ceil(replicas * (cpu_utilization / policy.cpu_target))
                if queue_depth > 10:
                    desired_cpu = max(desired_cpu, replicas + 1)
                desired = clamp(desired_cpu, policy.min_replicas, policy.max_replicas)
                if desired > replicas:
                    replicas += min(policy.max_up_step, desired - replicas)
                    last_scale_up = second
                    continue

            recent_p95 = percentile_window(points, size=18)
            if (
                second - last_scale_down >= policy.scale_down_interval
                and queue_depth < 3
                and recent_p95 < 450
                and cpu_utilization < 0.40
            ):
                replicas = clamp(replicas - policy.max_down_step, policy.min_replicas, policy.max_replicas)
                last_scale_down = second
        else:
            if second - last_scale_up >= policy.scale_up_interval:
                recent_p95 = percentile_window(points, size=8)
                demand_based = math.ceil(arrivals / (POD_RPS * 0.80))
                backlog_based = math.ceil(queue_depth / policy.backlog_per_pod_target)
                concurrency_signal = queue_depth + arrivals * 0.52
                inflight_based = math.ceil(concurrency_signal / policy.inflight_per_pod_target)
                latency_bonus = 0
                if recent_p95 > TARGET_P95_MS:
                    latency_bonus = math.ceil((recent_p95 - TARGET_P95_MS) / 280.0)
                desired = max(replicas, demand_based, backlog_based, inflight_based) + latency_bonus
                desired = clamp(desired, policy.min_replicas, policy.max_replicas)
                if desired > replicas:
                    replicas += min(policy.max_up_step, desired - replicas)
                    last_scale_up = second
                    continue

            recent_p95 = percentile_window(points, size=15)
            if (
                second - last_scale_down >= policy.scale_down_interval
                and queue_depth < 2
                and recent_p95 < 420
                and cpu_utilization < 0.45
            ):
                downshift = 1 if replicas <= 4 else policy.max_down_step
                replicas = clamp(replicas - downshift, policy.min_replicas, policy.max_replicas)
                last_scale_down = second

    summary = summarize(points, cumulative_errors / max(cumulative_requests, 1.0), pod_seconds)
    return points, summary


def summarize(points: list[Point], overall_error_rate: float, pod_seconds: int) -> dict[str, float]:
    p95_values = [point.p95_latency_ms for point in points]
    queue_values = [point.queue_depth for point in points]
    replicas = [point.replicas for point in points]

    over_target_seconds = sum(1 for value in p95_values if value > TARGET_P95_MS)
    peak_burst_start = 1080
    recovery_second = None
    for point in points[peak_burst_start + 65 :]:
        if point.p95_latency_ms < TARGET_P95_MS and point.queue_depth < 6:
            recovery_second = point.second - peak_burst_start
            break

    return {
        "peak_p95_ms": max(p95_values),
        "mean_p95_ms": sum(p95_values) / len(p95_values),
        "peak_queue_depth": max(queue_values),
        "over_target_seconds": float(over_target_seconds),
        "error_rate_pct": overall_error_rate * 100.0,
        "pod_seconds": float(pod_seconds),
        "max_replicas": float(max(replicas)),
        "recovery_seconds": float(recovery_second if recovery_second is not None else SIMULATION_SECONDS),
    }


def write_csv(path: Path, rows: list[Point]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "second",
                "arrivals_rps",
                "replicas",
                "cpu_utilization",
                "queue_depth",
                "p95_latency_ms",
                "error_rate",
                "pod_seconds",
            ]
        )
        for row in rows:
            writer.writerow(
                [
                    row.second,
                    f"{row.arrivals_rps:.3f}",
                    row.replicas,
                    f"{row.cpu_utilization:.4f}",
                    f"{row.queue_depth:.3f}",
                    f"{row.p95_latency_ms:.3f}",
                    f"{row.error_rate:.5f}",
                    row.pod_seconds,
                ]
            )


def render_line_chart(
    path: Path,
    title: str,
    y_label: str,
    cpu_values: list[float],
    slo_values: list[float],
    y_max: float,
) -> None:
    width = 980
    height = 420
    margin_left = 70
    margin_right = 30
    margin_top = 50
    margin_bottom = 45
    plot_width = width - margin_left - margin_right
    plot_height = height - margin_top - margin_bottom

    def to_svg_points(values: list[float]) -> str:
        pairs: list[str] = []
        for index, value in enumerate(values):
            x = margin_left + (index / max(len(values) - 1, 1)) * plot_width
            y = margin_top + plot_height - (min(value, y_max) / y_max) * plot_height
            pairs.append(f"{x:.2f},{y:.2f}")
        return " ".join(pairs)

    grid_lines = []
    labels = []
    for step in range(6):
        value = (y_max / 5.0) * step
        y = margin_top + plot_height - (value / y_max) * plot_height
        grid_lines.append(
            f'<line x1="{margin_left}" y1="{y:.2f}" x2="{width - margin_right}" y2="{y:.2f}" '
            'stroke="#d7dde5" stroke-width="1" />'
        )
        labels.append(
            f'<text x="{margin_left - 10}" y="{y + 4:.2f}" text-anchor="end" '
            'font-size="12" fill="#4a5565">{:.0f}</text>'.format(value)
        )

    x_labels = []
    for minute in range(0, 31, 5):
        x = margin_left + (minute * 60 / max(SIMULATION_SECONDS - 1, 1)) * plot_width
        x_labels.append(
            f'<text x="{x:.2f}" y="{height - 14}" text-anchor="middle" font-size="12" fill="#4a5565">{minute}m</text>'
        )

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
  <rect width="{width}" height="{height}" fill="#f8fafc" rx="18" />
  <text x="{margin_left}" y="28" font-size="20" font-family="Arial, Helvetica, sans-serif" fill="#102a43">{title}</text>
  <text x="{margin_left}" y="44" font-size="12" font-family="Arial, Helvetica, sans-serif" fill="#52606d">{y_label}</text>
  {''.join(grid_lines)}
  {''.join(labels)}
  <line x1="{margin_left}" y1="{margin_top + plot_height}" x2="{width - margin_right}" y2="{margin_top + plot_height}" stroke="#52606d" stroke-width="1.4" />
  <polyline fill="none" stroke="#c2410c" stroke-width="3" points="{to_svg_points(cpu_values)}" />
  <polyline fill="none" stroke="#0f766e" stroke-width="3" points="{to_svg_points(slo_values)}" />
  <rect x="{width - 235}" y="22" width="15" height="15" fill="#c2410c" rx="3" />
  <text x="{width - 214}" y="34" font-size="12" font-family="Arial, Helvetica, sans-serif" fill="#102a43">CPU-only HPA</text>
  <rect x="{width - 125}" y="22" width="15" height="15" fill="#0f766e" rx="3" />
  <text x="{width - 104}" y="34" font-size="12" font-family="Arial, Helvetica, sans-serif" fill="#102a43">SLO-aware</text>
  {''.join(x_labels)}
  <text x="26" y="{margin_top + plot_height / 2:.2f}" transform="rotate(-90 26 {margin_top + plot_height / 2:.2f})" font-size="12" font-family="Arial, Helvetica, sans-serif" fill="#52606d">{y_label}</text>
</svg>
"""
    path.write_text(svg, encoding="utf-8")


def render_summary_chart(path: Path, summaries: dict[str, dict[str, float]]) -> None:
    width = 980
    height = 460
    margin_left = 65
    margin_right = 35
    margin_top = 60
    margin_bottom = 70
    plot_width = width - margin_left - margin_right
    plot_height = height - margin_top - margin_bottom

    metrics = [
        ("Peak p95 (ms)", "peak_p95_ms"),
        ("Peak queue", "peak_queue_depth"),
        ("Error rate (%)", "error_rate_pct"),
        ("Recovery (s)", "recovery_seconds"),
        ("Pod-seconds", "pod_seconds"),
    ]

    normalizers = {
        key: max(summaries["cpu-hpa"][key], summaries["slo-aware"][key], 1.0)
        for _, key in metrics
    }

    bar_group_width = plot_width / len(metrics)
    bar_width = 46
    svg_parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect width="{width}" height="{height}" fill="#f8fafc" rx="18" />',
        '<text x="65" y="30" font-size="20" font-family="Arial, Helvetica, sans-serif" fill="#102a43">Outcome Summary</text>',
        '<text x="65" y="48" font-size="12" font-family="Arial, Helvetica, sans-serif" fill="#52606d">Lower is better for every metric except max replicas, which is intentionally omitted here.</text>',
    ]

    for step in range(6):
        y = margin_top + plot_height - (step / 5.0) * plot_height
        svg_parts.append(
            f'<line x1="{margin_left}" y1="{y:.2f}" x2="{width - margin_right}" y2="{y:.2f}" stroke="#d7dde5" stroke-width="1" />'
        )
        svg_parts.append(
            f'<text x="{margin_left - 8}" y="{y + 4:.2f}" text-anchor="end" font-size="12" fill="#4a5565">{step * 20}%</text>'
        )

    for index, (label, key) in enumerate(metrics):
        group_x = margin_left + index * bar_group_width + (bar_group_width - (bar_width * 2 + 12)) / 2
        cpu_norm = summaries["cpu-hpa"][key] / normalizers[key]
        slo_norm = summaries["slo-aware"][key] / normalizers[key]
        cpu_height = cpu_norm * plot_height
        slo_height = slo_norm * plot_height

        svg_parts.append(
            f'<rect x="{group_x:.2f}" y="{margin_top + plot_height - cpu_height:.2f}" width="{bar_width}" height="{cpu_height:.2f}" fill="#c2410c" rx="6" />'
        )
        svg_parts.append(
            f'<rect x="{group_x + bar_width + 12:.2f}" y="{margin_top + plot_height - slo_height:.2f}" width="{bar_width}" height="{slo_height:.2f}" fill="#0f766e" rx="6" />'
        )
        svg_parts.append(
            f'<text x="{group_x + bar_width / 2:.2f}" y="{margin_top + plot_height - cpu_height - 8:.2f}" text-anchor="middle" font-size="11" fill="#102a43">{summaries["cpu-hpa"][key]:.1f}</text>'
        )
        svg_parts.append(
            f'<text x="{group_x + bar_width + 12 + bar_width / 2:.2f}" y="{margin_top + plot_height - slo_height - 8:.2f}" text-anchor="middle" font-size="11" fill="#102a43">{summaries["slo-aware"][key]:.1f}</text>'
        )
        svg_parts.append(
            f'<text x="{group_x + bar_width + 6:.2f}" y="{height - 24}" text-anchor="middle" font-size="12" fill="#102a43">{label}</text>'
        )

    svg_parts.extend(
        [
            '<rect x="738" y="24" width="15" height="15" fill="#c2410c" rx="3" />',
            '<text x="760" y="36" font-size="12" font-family="Arial, Helvetica, sans-serif" fill="#102a43">CPU-only HPA</text>',
            '<rect x="848" y="24" width="15" height="15" fill="#0f766e" rx="3" />',
            '<text x="870" y="36" font-size="12" font-family="Arial, Helvetica, sans-serif" fill="#102a43">SLO-aware</text>',
            "</svg>",
        ]
    )
    path.write_text("\n".join(svg_parts), encoding="utf-8")


def write_summary_csv(path: Path, summaries: dict[str, dict[str, float]]) -> None:
    metric_order = [
        "peak_p95_ms",
        "mean_p95_ms",
        "peak_queue_depth",
        "error_rate_pct",
        "over_target_seconds",
        "recovery_seconds",
        "pod_seconds",
        "max_replicas",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["policy", *metric_order])
        for policy_name in ("cpu-hpa", "slo-aware"):
            summary = summaries[policy_name]
            writer.writerow([policy_name, *[f"{summary[key]:.3f}" for key in metric_order]])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        default="docs/assets/simulator",
        help="Directory that will receive CSV and SVG outputs.",
    )
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    cpu_points, cpu_summary = simulate(CPU_POLICY)
    slo_points, slo_summary = simulate(SLO_POLICY)
    summaries = {"cpu-hpa": cpu_summary, "slo-aware": slo_summary}

    write_csv(output_dir / "cpu-hpa.csv", cpu_points)
    write_csv(output_dir / "slo-aware.csv", slo_points)
    write_summary_csv(output_dir / "summary.csv", summaries)

    render_line_chart(
        output_dir / "p95-latency.svg",
        title="p95 Latency Under Bursty Traffic",
        y_label="milliseconds",
        cpu_values=[point.p95_latency_ms for point in cpu_points],
        slo_values=[point.p95_latency_ms for point in slo_points],
        y_max=max(cpu_summary["peak_p95_ms"], slo_summary["peak_p95_ms"]) * 1.05,
    )
    render_line_chart(
        output_dir / "replicas.svg",
        title="Replica Count Over Time",
        y_label="replicas",
        cpu_values=[float(point.replicas) for point in cpu_points],
        slo_values=[float(point.replicas) for point in slo_points],
        y_max=max(cpu_summary["max_replicas"], slo_summary["max_replicas"]) + 1.0,
    )
    render_line_chart(
        output_dir / "queue-depth.svg",
        title="Backlog Pressure Over Time",
        y_label="queued requests",
        cpu_values=[point.queue_depth for point in cpu_points],
        slo_values=[point.queue_depth for point in slo_points],
        y_max=max(cpu_summary["peak_queue_depth"], slo_summary["peak_queue_depth"]) * 1.08,
    )
    render_summary_chart(output_dir / "summary.svg", summaries)

    print("Wrote simulator artifacts to", output_dir)
    for name, summary in summaries.items():
        print(
            f"{name}: peak_p95={summary['peak_p95_ms']:.1f}ms "
            f"peak_queue={summary['peak_queue_depth']:.1f} "
            f"errors={summary['error_rate_pct']:.2f}% "
            f"recovery={summary['recovery_seconds']:.0f}s "
            f"pod_seconds={summary['pod_seconds']:.0f}"
        )


if __name__ == "__main__":
    main()
