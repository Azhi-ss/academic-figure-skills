#!/usr/bin/env python3
"""Build trajectory/scores.tsv, report.md, and an inert CSP-locked dashboard.html."""

from __future__ import annotations

import argparse
import html
import json
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


VARIANT_RE = re.compile(r"^(baseline|v\d+)$")


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _safe_rel_path(flow_root: Path, rel: str | None) -> str | None:
    if not rel or not isinstance(rel, str):
        return None
    if os.path.isabs(rel) or ".." in Path(rel).parts:
        return None
    target = flow_root / rel
    try:
        if target.is_symlink():
            return None
        resolved = target.resolve(strict=False)
        if not resolved.is_relative_to(flow_root):
            return None
        if target.exists() and not target.is_file():
            return None
    except (OSError, RuntimeError, ValueError):
        return None
    return rel


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                rows.append(obj)
        except json.JSONDecodeError:
            continue
    return rows


def _variant_dirs(flow_root: Path) -> list[Path]:
    dirs = [
        p for p in flow_root.iterdir()
        if p.is_dir() and not p.is_symlink() and VARIANT_RE.match(p.name)
    ]
    dirs.sort(key=lambda p: (0 if p.name == "baseline" else 1, int(p.name[1:]) if p.name.startswith("v") else 0))
    return dirs


def _wald_ci(values: list[float]) -> tuple[float, float, float]:
    n = len(values)
    if n == 0:
        return 0.0, 0.0, 0.0
    mean = sum(values) / n
    if n == 1:
        return mean, mean, mean
    var = sum((x - mean) ** 2 for x in values) / (n - 1)
    se = math.sqrt(var / n)
    half = 1.96 * se
    return mean, mean - half, mean + half


def build_report(flow_dir: Path) -> tuple[Path, Path, Path]:
    flow_root = flow_dir.resolve()
    state_path = flow_root / "_state.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
    metrics = state.get("metrics") or [
        {"id": "overall_pass", "label": "Overall Pass", "kind": "binary", "better": "higher"}
    ]
    primary_metric = next((m["id"] for m in metrics if m.get("kind") == "binary"), metrics[0]["id"])
    splits = state.get("splits") or {}

    variants = _variant_dirs(flow_root)
    variant_data: dict[str, dict[str, Any]] = {}
    all_case_ids: list[str] = []
    seen_ids: set[str] = set()
    case_meta: dict[str, dict[str, Any]] = {}

    for vdir in variants:
        vname = vdir.name
        rows = _load_jsonl(vdir / "results.jsonl")
        errs = _load_jsonl(vdir / "errors.jsonl")
        change_md = (vdir / "change.md").read_text(encoding="utf-8") if (vdir / "change.md").is_file() else ""
        change_line = next(
            (ln.strip().lstrip("#").strip() for ln in change_md.splitlines() if ln.strip() and not ln.strip().startswith("#")),
            vname,
        )
        change_patch = (vdir / "change.patch").read_text(encoding="utf-8") if (vdir / "change.patch").is_file() else ""

        by_case: dict[str, list[dict[str, Any]]] = {}
        truncated = 0
        for row in rows:
            cid = str(row.get("prompt_id") or row.get("id") or row.get("case_id") or "")
            if not cid:
                continue
            if cid not in seen_ids:
                seen_ids.add(cid)
                all_case_ids.append(cid)
            case_meta.setdefault(
                cid,
                {
                    "id": cid,
                    "split": row.get("split") or splits.get(cid) or "train",
                    "tags": row.get("tags") or ["untagged"],
                    "prompt": row.get("prompt") or "",
                },
            )
            if row.get("status", "ok") != "ok":
                if row.get("status") == "truncated":
                    truncated += 1
                continue
            by_case.setdefault(cid, []).append(row)

        # Compute per-case means over status-ok reps.
        case_means: dict[str, dict[str, float]] = {}
        case_expl: dict[str, dict[str, str]] = {}
        latencies: list[float] = []
        in_toks: list[int] = []
        out_toks: list[int] = []
        tool_calls: list[int] = []
        traces: dict[str, str | None] = {}

        for cid, reps in by_case.items():
            case_means[cid] = {}
            for m in metrics:
                mid = m["id"]
                vals = [float(r["grade"][mid]) for r in reps if isinstance(r.get("grade"), dict) and mid in r["grade"]]
                if vals:
                    case_means[cid][mid] = sum(vals) / len(vals)
            if isinstance(reps[-1].get("explanation"), dict):
                case_expl[cid] = {str(k): str(v) for k, v in reps[-1]["explanation"].items()}
            for r in reps:
                if isinstance(r.get("latency_s"), (int, float)):
                    latencies.append(float(r["latency_s"]))
                u = r.get("usage") or {}
                in_toks.append(int(u.get("input_tokens") or 0))
                out_toks.append(int(u.get("output_tokens") or 0))
                tool_calls.append(int(r.get("tool_calls") or 0))
            traces[cid] = _safe_rel_path(flow_root, reps[-1].get("trace_path"))

        primary_vals = [case_means[cid][primary_metric] for cid in by_case if primary_metric in case_means[cid]]
        mean_primary, ci_lo, ci_hi = _wald_ci(primary_vals)
        split_stats: dict[str, dict[str, Any]] = {}
        for sp in ("train", "test"):
            sp_vals = [
                case_means[cid][primary_metric]
                for cid in by_case
                if primary_metric in case_means[cid] and case_meta[cid]["split"] == sp
            ]
            if sp_vals:
                sp_mean, sp_lo, sp_hi = _wald_ci(sp_vals)
                split_stats[sp] = {"n": len(sp_vals), "mean": sp_mean, "ci_lo": sp_lo, "ci_hi": sp_hi}
        variant_data[vname] = {
            "name": vname,
            "change_line": change_line,
            "change_patch": change_patch,
            "case_means": case_means,
            "case_expl": case_expl,
            "mean_primary": mean_primary,
            "ci_lo": ci_lo,
            "ci_hi": ci_hi,
            "n_cases": len(primary_vals),
            "split_stats": split_stats,
            "errors": len(errs),
            "truncated": truncated,
            "avg_latency_s": (sum(latencies) / len(latencies)) if latencies else 0.0,
            "avg_in_tok": (sum(in_toks) / len(in_toks)) if in_toks else 0.0,
            "avg_out_tok": (sum(out_toks) / len(out_toks)) if out_toks else 0.0,
            "avg_tools": (sum(tool_calls) / len(tool_calls)) if tool_calls else 0.0,
            "traces": traces,
        }

    # Write trajectory/scores.tsv
    traj_dir = flow_root / "trajectory"
    traj_dir.mkdir(parents=True, exist_ok=True)
    tsv_path = traj_dir / "scores.tsv"
    tsv_lines = ["variant\tn_cases\tprimary_metric\tmean\tci_lo\tci_hi\terrors\ttruncated\tavg_latency_s"]
    for vname, vd in variant_data.items():
        tsv_lines.append(
            f"{vname}\t{vd['n_cases']}\t{primary_metric}\t{vd['mean_primary']:.4f}\t"
            f"{vd['ci_lo']:.4f}\t{vd['ci_hi']:.4f}\t{vd['errors']}\t{vd['truncated']}\t{vd['avg_latency_s']:.3f}"
        )
    tsv_path.write_text("\n".join(tsv_lines) + "\n", encoding="utf-8")

    # Compute paired deltas vs baseline when baseline exists (overall + per split).
    base_means = (variant_data.get("baseline") or {}).get("case_means", {})
    for vname, vd in variant_data.items():
        if vname == "baseline" or not base_means:
            vd["paired"] = None
            vd["paired_splits"] = {}
            continue
        deltas = [
            vd["case_means"][cid][primary_metric] - base_means[cid][primary_metric]
            for cid in all_case_ids
            if primary_metric in vd["case_means"].get(cid, {}) and primary_metric in base_means.get(cid, {})
        ]
        if deltas:
            d_mean, d_lo, d_hi = _wald_ci(deltas)
            vd["paired"] = {
                "mean": d_mean,
                "ci_lo": d_lo,
                "ci_hi": d_hi,
                "n": len(deltas),
                "significant": (d_lo > 0) or (d_hi < 0),
            }
        else:
            vd["paired"] = None

        paired_splits: dict[str, dict[str, Any]] = {}
        for sp in ("train", "test"):
            sp_deltas = [
                vd["case_means"][cid][primary_metric] - base_means[cid][primary_metric]
                for cid in all_case_ids
                if case_meta[cid]["split"] == sp
                and primary_metric in vd["case_means"].get(cid, {})
                and primary_metric in base_means.get(cid, {})
            ]
            if sp_deltas:
                sd_mean, sd_lo, sd_hi = _wald_ci(sp_deltas)
                paired_splits[sp] = {
                    "mean": sd_mean,
                    "ci_lo": sd_lo,
                    "ci_hi": sd_hi,
                    "n": len(sp_deltas),
                    "significant": (sd_lo > 0) or (sd_hi < 0),
                }
        vd["paired_splits"] = paired_splits

    # Write report.md
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    md_lines = [
        f"# Eval Report: {flow_root.name}",
        "",
        f"Generated: {now_iso} | Primary metric: `{primary_metric}` (higher is better)",
        "",
        "## Variant Summary",
        "",
        "| Variant | Change | N | Mean (95% CI) | Paired vs Baseline | Errors | Avg Latency | Avg Tokens (in/out) |",
        "|---|---|---:|---:|---|---:|---:|---:|",
    ]
    for vname, vd in variant_data.items():
        paired = vd.get("paired")
        paired_str = (
            f"{paired['mean']*100:+.1f}pp [{paired['ci_lo']*100:+.1f}, {paired['ci_hi']*100:+.1f}]"
            + (" *" if paired["significant"] else " (within noise)")
            if paired
            else "—"
        )
        md_lines.append(
            f"| `{vname}` | {vd['change_line']} | {vd['n_cases']} | "
            f"{vd['mean_primary']*100:.1f}% [{vd['ci_lo']*100:.1f}%, {vd['ci_hi']*100:.1f}%] | "
            f"{paired_str} | {vd['errors']} | {vd['avg_latency_s']:.2f}s | "
            f"{vd['avg_in_tok']:.0f} / {vd['avg_out_tok']:.0f} |"
        )

    md_lines.extend(
        [
            "",
            "## Split Breakdown (Train vs Held-out Test)",
            "",
            "| Variant | Split | N | Mean (95% CI) | Paired vs Baseline |",
            "|---|---|---:|---:|---|",
        ]
    )
    split_rows_html = []
    for vname, vd in variant_data.items():
        for sp in ("train", "test"):
            sp_st = vd.get("split_stats", {}).get(sp)
            if not sp_st:
                continue
            sp_paired = vd.get("paired_splits", {}).get(sp)
            if sp_paired:
                sp_paired_str = (
                    f"{sp_paired['mean']*100:+.1f}pp [{sp_paired['ci_lo']*100:+.1f}, {sp_paired['ci_hi']*100:+.1f}]"
                    + (" *" if sp_paired["significant"] else " (within noise)")
                )
            else:
                sp_paired_str = "—" if vname == "baseline" else "—"
            sp_mean_pct = f"{sp_st['mean']*100:.1f}%"
            sp_lo_pct = f"{sp_st['ci_lo']*100:.1f}%"
            sp_hi_pct = f"{sp_st['ci_hi']*100:.1f}%"
            md_lines.append(
                f"| `{vname}` | `{sp}` | {sp_st['n']} | "
                f"{sp_mean_pct} [{sp_lo_pct}, {sp_hi_pct}] | {sp_paired_str} |"
            )
            split_rows_html.append(
                "<tr>"
                f"<td><code>{_esc(vname)}</code></td>"
                f"<td><code>{_esc(sp)}</code></td>"
                f"<td>{_esc(sp_st['n'])}</td>"
                f"<td><strong>{_esc(sp_mean_pct)}</strong> [{_esc(sp_lo_pct)}, {_esc(sp_hi_pct)}]</td>"
                f"<td>{_esc(sp_paired_str)}</td>"
                "</tr>"
            )

    md_lines.extend(["", "## Per-Case Results", ""])
    vnames = list(variant_data.keys())
    header = "| Case ID | Category | Split | " + " | ".join(f"{vn} (Sub-metrics)" for vn in vnames) + " | Trace |"
    sep = "|---|---|---|" + "|".join(["---"] * len(vnames)) + "|---|"
    md_lines.extend([header, sep])
    sub_order = [m["id"] for m in metrics if m["id"] != primary_metric]
    for cid in sorted(all_case_ids, key=lambda k: (case_meta[k]["tags"][0], k)):
        meta = case_meta[cid]
        scores_cols = []
        trace_links = []
        for vn in vnames:
            cmeans = variant_data[vn]["case_means"].get(cid, {})
            val = cmeans.get(primary_metric)
            if val is None:
                scores_cols.append("—")
            else:
                parts = []
                for sm in sub_order:
                    if sm not in cmeans:
                        continue
                    short = sm.replace("_ok", "").replace("_valid", "").replace("_closed", "").replace("_clean", "").replace("_score", "")
                    if sm == "judge_score":
                        parts.append(f"{short}:{cmeans[sm]:.1f}/10")
                    else:
                        parts.append(f"{short}:{'P' if cmeans[sm] >= 1.0 else 'F'}")
                scores_cols.append(f"{val*100:.0f}% ({', '.join(parts)})" if parts else f"{val*100:.0f}%")
            tr = variant_data[vn]["traces"].get(cid)
            if tr:
                trace_links.append(f"[{vn}]({tr})")
        md_lines.append(
            f"| `{cid}` | `{meta['tags'][0]}` | `{meta['split']}` | "
            + " | ".join(scores_cols)
            + " | "
            + (", ".join(trace_links) if trace_links else "—")
            + " |"
        )

    # Train-only grader/judge explanations (test-split details stay strictly held out).
    train_ids = [cid for cid in sorted(all_case_ids) if case_meta[cid]["split"] == "train"]
    if train_ids:
        md_lines.extend(["", "## Train Split Explanations (Held-out Test Omitted)", ""])
        for cid in train_ids:
            for vn in vnames:
                expl = variant_data[vn]["case_expl"].get(cid)
                if expl:
                    detail = "; ".join(f"{k}: {v}" for k, v in expl.items() if v != "pass") or "all checks passed"
                    md_lines.append(f"- `{cid}` (`{vn}`): {detail}")
    report_md = flow_root / "report.md"
    report_md.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    # Write inert, CSP-locked dashboard.html (per SCHEMA.md §Pages beyond report.html)
    summary_rows_html = []
    for vname, vd in variant_data.items():
        paired = vd.get("paired")
        paired_cell = "baseline"
        if paired:
            sig = "significant" if paired["significant"] else "within noise"
            paired_cell = f"{paired['mean']*100:+.1f}pp ({sig})"
        mean_pct = f"{vd['mean_primary']*100:.1f}%"
        lo_pct = f"{vd['ci_lo']*100:.1f}%"
        hi_pct = f"{vd['ci_hi']*100:.1f}%"
        lat_s = f"{vd['avg_latency_s']:.2f}s"
        summary_rows_html.append(
            "<tr>"
            f"<td><code>{_esc(vname)}</code></td>"
            f"<td>{_esc(vd['change_line'])}</td>"
            f"<td>{_esc(vd['n_cases'])}</td>"
            f"<td><strong>{_esc(mean_pct)}</strong> "
            f"[{_esc(lo_pct)}, {_esc(hi_pct)}]</td>"
            f"<td>{_esc(paired_cell)}</td>"
            f"<td>{_esc(vd['errors'])}</td>"
            f"<td>{_esc(lat_s)}</td>"
            "</tr>"
        )

    case_rows_html = []
    for cid in sorted(all_case_ids, key=lambda k: (case_meta[k]["tags"][0], k)):
        meta = case_meta[cid]
        cells = []
        traces_cell = []
        for vn in vnames:
            cmeans = variant_data[vn]["case_means"].get(cid, {})
            val = cmeans.get(primary_metric)
            if val is None:
                val_pct = "—"
            else:
                parts = []
                for sm in sub_order:
                    if sm not in cmeans:
                        continue
                    short = sm.replace("_ok", "").replace("_valid", "").replace("_closed", "").replace("_clean", "").replace("_score", "")
                    parts.append(f"{short}:{cmeans[sm]:.1f}" if sm == "judge_score" else f"{short}:{'P' if cmeans[sm] >= 1.0 else 'F'}")
                val_pct = f"{val*100:.0f}% ({', '.join(parts)})" if parts else f"{val*100:.0f}%"
            expl_html = ""
            if meta["split"] == "train":
                expl = variant_data[vn]["case_expl"].get(cid)
                if expl:
                    detail = "; ".join(f"{k}: {v}" for k, v in expl.items() if v != "pass") or "all checks passed"
                    expl_html = f"<div style=\"font-size:12px;color:#475569;margin-top:4px\">{_esc(detail)}</div>"
            cells.append(f"<td><strong>{_esc(val_pct)}</strong>{expl_html}</td>")
            tr = variant_data[vn]["traces"].get(cid)
            if tr:
                traces_cell.append(f"<a href=\"{_esc(tr)}\">{_esc(vn)}</a>")
        case_rows_html.append(
            "<tr>"
            f"<td><code>{_esc(cid)}</code></td>"
            f"<td>{_esc(meta['tags'][0])}</td>"
            f"<td>{_esc(meta['split'])}</td>"
            + "".join(cells)
            + f"<td>{' | '.join(traces_cell) if traces_cell else '—'}</td>"
            "</tr>"
        )

    dashboard_html = flow_root / "dashboard.html"
    html_doc = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:" />
  <title>Eval Dashboard — {_esc(flow_root.name)}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 24px; color: #1e293b; background: #fff; }}
    h1, h2 {{ margin: 0 0 12px; }}
    .meta {{ color: #475569; margin-bottom: 20px; font-size: 14px; }}
    table {{ border-collapse: collapse; width: 100%; margin-bottom: 24px; font-size: 14px; }}
    th, td {{ border: 1px solid #cbd5e1; padding: 8px 10px; text-align: left; }}
    th {{ background: #f8fafc; }}
    code {{ background: #f1f5f9; padding: 2px 5px; border-radius: 4px; }}
  </style>
</head>
<body>
  <h1>Eval Dashboard: {_esc(flow_root.name)}</h1>
  <div class="meta">Generated {_esc(now_iso)} · Primary metric: <code>{_esc(primary_metric)}</code> (higher is better)</div>
  <h2>Variant Summary</h2>
  <table>
    <thead><tr><th>Variant</th><th>Change</th><th>N</th><th>Mean (95% CI)</th><th>Paired vs Baseline</th><th>Errors</th><th>Avg Latency</th></tr></thead>
    <tbody>{''.join(summary_rows_html)}</tbody>
  </table>
  <h2>Split Breakdown (Train vs Held-out Test)</h2>
  <table>
    <thead><tr><th>Variant</th><th>Split</th><th>N</th><th>Mean (95% CI)</th><th>Paired vs Baseline</th></tr></thead>
    <tbody>{''.join(split_rows_html)}</tbody>
  </table>
  <h2>Per-Case Results</h2>
  <table>
    <thead><tr><th>Case ID</th><th>Category</th><th>Split</th>{''.join(f'<th>{_esc(v)}</th>' for v in vnames)}<th>Traces</th></tr></thead>
    <tbody>{''.join(case_rows_html)}</tbody>
  </table>
</body>
</html>
"""
    dashboard_html.write_text(html_doc, encoding="utf-8")
    return tsv_path, report_md, dashboard_html


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("flow_dir", type=Path, help="Path to .claude/hillclimb/<flow>/")
    args = parser.parse_args(argv)
    tsv, md, html_path = build_report(args.flow_dir)
    print(f"Wrote {tsv}\nWrote {md}\nWrote {html_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
