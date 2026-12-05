#!/usr/bin/env python3
"""Build trajectory/scores.tsv, report.md, and an inert CSP-locked dashboard.html (Simplified Chinese default)."""

from __future__ import annotations

import argparse
import html
import json
import math
import os
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


VARIANT_RE = re.compile(r"^(baseline|v\d+)$")
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)

SPLIT_LABELS = {
    "zh": {"train": "训练集 (train)", "test": "留出测试集 (test)", "val": "验证集 (val)"},
    "en": {"train": "train", "test": "test", "val": "val"},
}

STATUS_LABELS = {
    "zh": {"pass": "通过", "partial": "部分通过", "fail": "未通过"},
    "en": {"pass": "PASS", "partial": "PARTIAL", "fail": "FAIL"},
}


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _tsv_cell(value: Any) -> str:
    flat = re.sub(r"[\t\n\r]+", " ", str(value))
    return ("'" + flat) if flat and flat[0] in "=+-@" else flat


def _read_text_safe(flow_root: Path, path: Path) -> str:
    if not path.exists() or path.is_symlink():
        return ""
    try:
        resolved = path.resolve(strict=True)
        if not resolved.is_relative_to(flow_root):
            return ""
        fd = os.open(str(path), os.O_RDONLY | NOFOLLOW)
        try:
            st = os.fstat(fd)
            if st.st_nlink > 1:
                return ""
            with os.fdopen(fd, "r", encoding="utf-8", closefd=False) as fh:
                return fh.read()
        finally:
            os.close(fd)
    except OSError:
        return ""


def _write_text_safe(flow_root: Path, path: Path, content: str) -> None:
    if path.parent.is_symlink() or (path.exists() and path.is_symlink()):
        raise ValueError(f"Refusing to write through symlink: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.parent.resolve().is_relative_to(flow_root):
        raise ValueError(f"Refusing to write outside flow root: {path}")
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | NOFOLLOW, 0o644)
    try:
        st = os.fstat(fd)
        if st.st_nlink > 1:
            raise ValueError(f"Refusing to write hard-linked file: {path}")
        os.ftruncate(fd, 0)
        data = content.encode("utf-8")
        offset = 0
        while offset < len(data):
            written = os.write(fd, data[offset:])
            if written <= 0:
                raise OSError(f"Short write on {path}")
            offset += written
    finally:
        os.close(fd)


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
        if target.exists() and target.stat().st_nlink > 1:
            return None
    except (OSError, RuntimeError, ValueError):
        return None
    return rel


def _load_jsonl(flow_root: Path, path: Path) -> list[dict[str, Any]]:
    raw = _read_text_safe(flow_root, path)
    if not raw:
        return []
    rows: list[dict[str, Any]] = []
    for line in raw.splitlines():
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
        p
        for p in flow_root.iterdir()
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


def _resolve_splits(state: dict[str, Any]) -> dict[str, str]:
    splits: dict[str, str] = {}
    raw_map = state.get("splits")
    if isinstance(raw_map, dict):
        for k, v in raw_map.items():
            splits[str(k)] = str(v)
    for sp in ("train", "val", "test"):
        ids = state.get(f"{sp}_ids")
        if isinstance(ids, list):
            for cid in ids:
                splits[str(cid)] = sp
    return splits


def _metric_short(metric_id: str, metric_labels: dict[str, str]) -> str:
    label = metric_labels.get(metric_id)
    if label:
        return label
    return (
        metric_id.replace("_ok", "")
        .replace("_valid", "")
        .replace("_closed", "")
        .replace("_clean", "")
        .replace("_score", "")
    )


def _format_paired(paired: dict[str, Any] | None, lang: str, for_html: bool = False) -> str:
    if not paired:
        return "基线" if (lang == "zh" and for_html) else "—"
    delta_txt = f"{paired['mean']*100:+.1f}pp [{paired['ci_lo']*100:+.1f}, {paired['ci_hi']*100:+.1f}]"
    if lang == "zh":
        tag = "（统计显著 *）" if paired["significant"] else "（噪声范围内）"
    else:
        tag = " *" if paired["significant"] else " (within noise)"
    return delta_txt + tag


def build_report(
    flow_dir: Path,
    *,
    lang: str = "zh",
    also_report_html: bool = False,
) -> tuple[Path, Path, Path]:
    if lang not in ("zh", "en"):
        raise ValueError(f"Unsupported lang={lang!r}; expected 'zh' or 'en'.")
    if flow_dir.is_symlink():
        raise ValueError(f"Refusing symlinked flow directory: {flow_dir}")

    flow_root = flow_dir.resolve()
    state_raw = _read_text_safe(flow_root, flow_root / "_state.json")
    state = json.loads(state_raw) if state_raw else {}
    metrics = state.get("metrics") or [
        {"id": "overall_pass", "label": "总通过率" if lang == "zh" else "Overall Pass", "kind": "binary", "better": "higher"}
    ]
    metric_labels = {str(m["id"]): str(m.get("label") or m["id"]) for m in metrics if isinstance(m, dict) and "id" in m}
    metric_kinds = {str(m["id"]): str(m.get("kind") or "binary") for m in metrics if isinstance(m, dict) and "id" in m}
    primary_metric = next((m["id"] for m in metrics if m.get("kind") == "binary"), metrics[0]["id"])
    primary_label = metric_labels.get(primary_metric, primary_metric)
    splits = _resolve_splits(state)

    variants = _variant_dirs(flow_root)
    variant_data: dict[str, dict[str, Any]] = {}
    all_case_ids: list[str] = []
    seen_ids: set[str] = set()
    case_meta: dict[str, dict[str, Any]] = {}

    for vdir in variants:
        vname = vdir.name
        rows = _load_jsonl(flow_root, vdir / "results.jsonl")
        errs = _load_jsonl(flow_root, vdir / "errors.jsonl")
        err_by_class = Counter(str(e.get("failure_class") or "error") for e in errs)
        change_md = _read_text_safe(flow_root, vdir / "change.md")
        change_line = next(
            (ln.strip().lstrip("#").strip() for ln in change_md.splitlines() if ln.strip() and not ln.strip().startswith("#")),
            "基线版本" if (vname == "baseline" and lang == "zh") else vname,
        )
        change_patch = _read_text_safe(flow_root, vdir / "change.patch")

        by_case: dict[str, list[dict[str, Any]]] = {}
        truncated = 0
        model_tally: Counter[str] = Counter()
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
                    "split": str(row.get("split") or splits.get(cid) or "train"),
                    "tags": [str(t) for t in (row.get("tags") or ["untagged"])],
                    "prompt": str(row.get("prompt") or ""),
                },
            )
            if isinstance(row.get("model"), str) and row["model"].strip():
                model_tally[row["model"].strip()] += 1
            if row.get("status", "ok") != "ok":
                if row.get("status") == "truncated":
                    truncated += 1
                continue
            by_case.setdefault(cid, []).append(row)

        case_means: dict[str, dict[str, float]] = {}
        case_checks: dict[str, dict[str, bool]] = {}
        case_expl: dict[str, dict[str, str]] = {}
        case_traces: dict[str, list[tuple[int, str]]] = {}
        latencies: list[float] = []
        in_toks: list[int] = []
        out_toks: list[int] = []
        tool_calls: list[int] = []

        for cid, reps in by_case.items():
            case_means[cid] = {}
            for m in metrics:
                mid = m["id"]
                vals = [float(r["grade"][mid]) for r in reps if isinstance(r.get("grade"), dict) and mid in r["grade"]]
                if vals:
                    case_means[cid][mid] = sum(vals) / len(vals)
            chk_dicts = [r["checks"] for r in reps if isinstance(r.get("checks"), dict)]
            if chk_dicts:
                case_checks[cid] = {
                    str(k): all(bool(cd.get(k)) for cd in chk_dicts if k in cd)
                    for k in chk_dicts[-1]
                }
            if isinstance(reps[-1].get("explanation"), dict):
                case_expl[cid] = {str(k): str(v) for k, v in reps[-1]["explanation"].items()}
            rep_links: list[tuple[str, str]] = []
            seen_rel: set[str] = set()
            for r in sorted(reps, key=lambda x: int(x.get("rep", 0))):
                if isinstance(r.get("latency_s"), (int, float)):
                    latencies.append(float(r["latency_s"]))
                u = r.get("usage") or {}
                in_toks.append(int(u.get("input_tokens") or 0))
                out_toks.append(int(u.get("output_tokens") or 0))
                tool_calls.append(int(r.get("tool_calls") or 0))
                rel = _safe_rel_path(flow_root, r.get("trace_path"))
                if rel and rel not in seen_rel:
                    seen_rel.add(rel)
                    rep_links.append((f"rep{int(r.get('rep', 0))}", rel))
                img_rel = _safe_rel_path(flow_root, (r.get("meta") or {}).get("image_path"))
                if img_rel and img_rel not in seen_rel:
                    seen_rel.add(img_rel)
                    rep_links.append((f"{'图' if lang == 'zh' else 'img'}{int(r.get('rep', 0))}", img_rel))
            case_traces[cid] = rep_links

        primary_vals = [case_means[cid][primary_metric] for cid in by_case if primary_metric in case_means[cid]]
        mean_primary, ci_lo, ci_hi = _wald_ci(primary_vals)

        sub_means: dict[str, float] = {}
        for m in metrics:
            mid = m["id"]
            vals = [case_means[cid][mid] for cid in by_case if mid in case_means[cid]]
            if vals:
                sub_means[mid] = sum(vals) / len(vals)

        split_stats: dict[str, dict[str, Any]] = {}
        for sp in ("train", "val", "test"):
            sp_vals = [
                case_means[cid][primary_metric]
                for cid in by_case
                if primary_metric in case_means[cid] and case_meta[cid]["split"] == sp
            ]
            if sp_vals:
                sp_mean, sp_lo, sp_hi = _wald_ci(sp_vals)
                split_stats[sp] = {"n": len(sp_vals), "mean": sp_mean, "ci_lo": sp_lo, "ci_hi": sp_hi}

        if not model_tally:
            model_summary = "—"
        elif len(model_tally) == 1:
            model_summary = next(iter(model_tally))
        else:
            top_m = model_tally.most_common(1)[0][0]
            model_summary = f"{top_m} (+{len(model_tally) - 1})"

        variant_data[vname] = {
            "name": vname,
            "model": model_summary,
            "change_line": change_line,
            "change_patch": change_patch,
            "case_means": case_means,
            "case_checks": case_checks,
            "case_expl": case_expl,
            "mean_primary": mean_primary,
            "ci_lo": ci_lo,
            "ci_hi": ci_hi,
            "n_cases": len(primary_vals),
            "sub_means": sub_means,
            "split_stats": split_stats,
            "errors": len(errs),
            "err_by_class": dict(err_by_class),
            "truncated": truncated,
            "avg_latency_s": (sum(latencies) / len(latencies)) if latencies else 0.0,
            "avg_in_tok": (sum(in_toks) / len(in_toks)) if in_toks else 0.0,
            "avg_out_tok": (sum(out_toks) / len(out_toks)) if out_toks else 0.0,
            "avg_tools": (sum(tool_calls) / len(tool_calls)) if tool_calls else 0.0,
            "traces": case_traces,
        }

    # Write trajectory/scores.tsv
    traj_dir = flow_root / "trajectory"
    traj_dir.mkdir(parents=True, exist_ok=True)
    tsv_path = traj_dir / "scores.tsv"
    tsv_lines = ["variant\tn_cases\tprimary_metric\tmean\tci_lo\tci_hi\terrors\ttruncated\tavg_latency_s"]
    for vname, vd in variant_data.items():
        tsv_lines.append(
            f"{_tsv_cell(vname)}\t{vd['n_cases']}\t{_tsv_cell(primary_metric)}\t{vd['mean_primary']:.4f}\t"
            f"{vd['ci_lo']:.4f}\t{vd['ci_hi']:.4f}\t{vd['errors']}\t{vd['truncated']}\t{vd['avg_latency_s']:.3f}"
        )
    _write_text_safe(flow_root, tsv_path, "\n".join(tsv_lines) + "\n")

    # Paired deltas vs baseline (overall + per split)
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
        for sp in ("train", "val", "test"):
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

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    vnames = list(variant_data.keys())
    sub_order = [m["id"] for m in metrics if m["id"] != primary_metric]
    sp_labels = SPLIT_LABELS[lang]
    st_labels = STATUS_LABELS[lang]

    # Build report.md
    if lang == "zh":
        md_lines = [
            f"# 评测报告：{flow_root.name}",
            "",
            f"生成时间：{now_iso} | 核心指标：`{primary_metric}`（{primary_label}，越高越好） | 共 {len(vnames)} 个版本 · {len(all_case_ids)} 道题",
            "",
            "## 版本汇总对比",
            "",
            "| 版本 | 变更说明 | 模型 | 题数 | 均值 (95% CI) | 较基线配对差值 | 未计分异常 | 平均耗时 | 平均 Token (输入/输出) | 平均工具调用 |",
            "|---|---|---|---:|---:|---|---:|---:|---:|---:|",
        ]
    else:
        md_lines = [
            f"# Eval Report: {flow_root.name}",
            "",
            f"Generated: {now_iso} | Primary metric: `{primary_metric}` (higher is better)",
            "",
            "## Variant Summary",
            "",
            "| Variant | Change | Model | N | Mean (95% CI) | Paired vs Baseline | Errors | Avg Latency | Avg Tokens (in/out) | Avg Tools |",
            "|---|---|---|---:|---:|---|---:|---:|---:|---:|",
        ]

    summary_rows_html: list[str] = []
    for vname, vd in variant_data.items():
        paired_md = _format_paired(vd.get("paired"), lang, for_html=False)
        paired_html = _format_paired(vd.get("paired"), lang, for_html=True)
        err_detail = ", ".join(f"{k}: {c}" for k, c in sorted(vd["err_by_class"].items()))
        err_str = f"{vd['errors']} ({err_detail})" if err_detail else str(vd["errors"])
        mean_pct = f"{vd['mean_primary']*100:.1f}%"
        lo_pct = f"{vd['ci_lo']*100:.1f}%"
        hi_pct = f"{vd['ci_hi']*100:.1f}%"
        lat_s = f"{vd['avg_latency_s']:.2f}s"
        tok_str = f"{vd['avg_in_tok']:.0f} / {vd['avg_out_tok']:.0f}"
        tools_str = f"{vd['avg_tools']:.1f}"

        md_lines.append(
            f"| `{vname}` | {vd['change_line']} | `{vd['model']}` | {vd['n_cases']} | "
            f"{mean_pct} [{lo_pct}, {hi_pct}] | {paired_md} | {err_str} | {lat_s} | {tok_str} | {tools_str} |"
        )
        summary_rows_html.append(
            "<tr>"
            f"<td><code>{_esc(vname)}</code></td>"
            f"<td>{_esc(vd['change_line'])}</td>"
            f"<td><code>{_esc(vd['model'])}</code></td>"
            f"<td class=\"num\">{_esc(vd['n_cases'])}</td>"
            f"<td class=\"num\"><strong>{_esc(mean_pct)}</strong> [{_esc(lo_pct)}, {_esc(hi_pct)}]</td>"
            f"<td>{_esc(paired_html)}</td>"
            f"<td>{_esc(err_str)}</td>"
            f"<td class=\"num\">{_esc(lat_s)}</td>"
            f"<td class=\"num\">{_esc(tok_str)}</td>"
            f"<td class=\"num\">{_esc(tools_str)}</td>"
            "</tr>"
        )

    if lang == "zh":
        md_lines.extend(
            [
                "",
                "## 数据集切分对比（训练集 vs 留出测试集）",
                "",
                "| 版本 | 切分 | 题数 | 均值 (95% CI) | 较基线配对差值 |",
                "|---|---|---:|---:|---|",
            ]
        )
    else:
        md_lines.extend(
            [
                "",
                "## Split Breakdown (Train vs Held-out Test)",
                "",
                "| Variant | Split | N | Mean (95% CI) | Paired vs Baseline |",
                "|---|---|---:|---:|---|",
            ]
        )

    split_rows_html: list[str] = []
    for vname, vd in variant_data.items():
        for sp in ("train", "val", "test"):
            sp_st = vd.get("split_stats", {}).get(sp)
            if not sp_st:
                continue
            sp_paired = vd.get("paired_splits", {}).get(sp)
            sp_paired_md = _format_paired(sp_paired, lang, for_html=False)
            sp_paired_html = _format_paired(sp_paired, lang, for_html=True)
            sp_mean_pct = f"{sp_st['mean']*100:.1f}%"
            sp_lo_pct = f"{sp_st['ci_lo']*100:.1f}%"
            sp_hi_pct = f"{sp_st['ci_hi']*100:.1f}%"
            sp_name = sp_labels.get(sp, sp)
            md_lines.append(
                f"| `{vname}` | {sp_name} | {sp_st['n']} | "
                f"{sp_mean_pct} [{sp_lo_pct}, {sp_hi_pct}] | {sp_paired_md} |"
            )
            split_rows_html.append(
                "<tr>"
                f"<td><code>{_esc(vname)}</code></td>"
                f"<td>{_esc(sp_name)}</td>"
                f"<td class=\"num\">{_esc(sp_st['n'])}</td>"
                f"<td class=\"num\"><strong>{_esc(sp_mean_pct)}</strong> [{_esc(sp_lo_pct)}, {_esc(sp_hi_pct)}]</td>"
                f"<td>{_esc(sp_paired_html)}</td>"
                "</tr>"
            )

    # Sub-metrics summary table when multiple metrics exist
    sub_section_html = ""
    if len(metrics) > 1:
        sub_head_md = "| " + ("版本" if lang == "zh" else "Variant") + " | " + " | ".join(_metric_short(m["id"], metric_labels) for m in metrics) + " |"
        sub_sep_md = "|---|" + "|".join(["---:"] * len(metrics)) + "|"
        md_lines.extend(["", "## 子指标分项汇总" if lang == "zh" else "## Sub-Metric Breakdown", "", sub_head_md, sub_sep_md])
        sub_rows_html: list[str] = []
        for vname, vd in variant_data.items():
            row_vals_md: list[str] = []
            row_cells_html: list[str] = [f"<td><code>{_esc(vname)}</code></td>"]
            for m in metrics:
                mid = m["id"]
                val = vd["sub_means"].get(mid)
                if val is None:
                    cell_txt = "—"
                elif m.get("kind") == "binary":
                    cell_txt = f"{val*100:.1f}%"
                else:
                    scale = m.get("scale")
                    cell_txt = f"{val:.2f}/{scale}" if scale else f"{val:.2f}"
                row_vals_md.append(cell_txt)
                row_cells_html.append(f"<td class=\"num\">{_esc(cell_txt)}</td>")
            md_lines.append(f"| `{vname}` | " + " | ".join(row_vals_md) + " |")
            sub_rows_html.append("<tr>" + "".join(row_cells_html) + "</tr>")
        sub_th = "".join(f"<th class=\"num\">{_esc(_metric_short(m['id'], metric_labels))}</th>" for m in metrics)
        sub_title = "子指标分项汇总" if lang == "zh" else "Sub-Metric Breakdown"
        first_col = "版本" if lang == "zh" else "Variant"
        sub_section_html = (
            f"<h2>{_esc(sub_title)}</h2>"
            f"<table><thead><tr><th>{_esc(first_col)}</th>{sub_th}</tr></thead>"
            f"<tbody>{''.join(sub_rows_html)}</tbody></table>"
        )

    # Per-case results table
    if lang == "zh":
        md_lines.extend(["", "## 逐题评测明细", ""])
        header = "| 题目 ID | 分类标签 | 切分 | " + " | ".join(f"{vn}（子指标）" for vn in vnames) + " | 对话轨迹 |"
    else:
        md_lines.extend(["", "## Per-Case Results", ""])
        header = "| Case ID | Category | Split | " + " | ".join(f"{vn} (Sub-metrics)" for vn in vnames) + " | Trace |"
    sep = "|---|---|---|" + "|".join(["---"] * len(vnames)) + "|---|"
    md_lines.extend([header, sep])

    case_rows_html: list[str] = []
    sorted_ids = sorted(all_case_ids, key=lambda k: (case_meta[k]["tags"][0], k))
    for cid in sorted_ids:
        meta = case_meta[cid]
        split_code = meta["split"]
        split_disp = sp_labels.get(split_code, split_code)
        scores_cols_md: list[str] = []
        trace_links_md: list[str] = []
        cells_html: list[str] = []
        traces_html_parts: list[str] = []

        for vn in vnames:
            cmeans = variant_data[vn]["case_means"].get(cid, {})
            cchecks = variant_data[vn].get("case_checks", {}).get(cid, {})
            val = cmeans.get(primary_metric)
            if val is None:
                scores_cols_md.append("—")
                cells_html.append("<td data-v=\"-1\">—</td>")
            else:
                parts: list[str] = []
                for sm in sub_order:
                    if sm not in cmeans:
                        continue
                    short = _metric_short(sm, metric_labels)
                    mkind = metric_kinds.get(sm, "binary")
                    if sm == "judge_score":
                        parts.append(f"{short}:{cmeans[sm]:.1f}/10")
                    elif sm in cchecks:
                        mark = "✓" if cchecks[sm] else "✗"
                        if mkind == "continuous":
                            parts.append(f"{short}:{cmeans[sm]:.2f}{mark}")
                        else:
                            parts.append(f"{short}:{mark}")
                    elif mkind == "continuous":
                        parts.append(f"{short}:{cmeans[sm]:.2f}")
                    else:
                        mark = "✓" if cmeans[sm] >= 1.0 else "✗"
                        parts.append(f"{short}:{mark}")
                pct_str = f"{val*100:.0f}%"
                summary_str = f"{pct_str} ({', '.join(parts)})" if parts else pct_str
                scores_cols_md.append(summary_str)

                if val >= 1.0:
                    badge_cls, badge_txt = "pill pass", st_labels["pass"]
                elif val > 0.0:
                    badge_cls, badge_txt = "pill warn", st_labels["partial"]
                else:
                    badge_cls, badge_txt = "pill fail", st_labels["fail"]

                expl_html = ""
                if split_code != "test":
                    expl = variant_data[vn]["case_expl"].get(cid)
                    if expl:
                        if lang == "zh":
                            detail = "；".join(f"{_metric_short(k, metric_labels)}: {v}" for k, v in expl.items() if v != "pass") or "全部检查通过"
                            sum_label = "查看判分说明"
                        else:
                            detail = "; ".join(f"{k}: {v}" for k, v in expl.items() if v != "pass") or "all checks passed"
                            sum_label = "Judge & grader notes"
                        expl_html = (
                            f"<details class=\"notes\"><summary>{_esc(sum_label)}</summary>"
                            f"<div class=\"note-body\">{_esc(detail)}</div></details>"
                        )
                sub_line = f"<div class=\"sub\">{_esc(', '.join(parts))}</div>" if parts else ""
                cells_html.append(
                    f"<td data-v=\"{val:.4f}\">"
                    f"<span class=\"{badge_cls}\">{_esc(badge_txt)} {_esc(pct_str)}</span>"
                    f"{sub_line}{expl_html}</td>"
                )

            tr_list = variant_data[vn]["traces"].get(cid, [])
            if tr_list:
                trace_links_md.extend(f"[{vn}#{label}]({rel})" for label, rel in tr_list)
                html_rep_links = " ".join(f"<a href=\"{_esc(rel)}\">{_esc(label)}</a>" for label, rel in tr_list)
                traces_html_parts.append(f"<div><code>{_esc(vn)}</code>: {html_rep_links}</div>")

        md_lines.append(
            f"| `{cid}` | `{meta['tags'][0]}` | `{split_code}` | "
            + " | ".join(scores_cols_md)
            + " | "
            + (", ".join(trace_links_md) if trace_links_md else "—")
            + " |"
        )

        tags_html = " ".join(f"<span class=\"pill tag\">{_esc(t)}</span>" for t in meta["tags"])
        prompt_text = meta["prompt"]
        prompt_preview = (prompt_text.splitlines()[0] if prompt_text else cid)[:48]
        prompt_html = (
            f"<td class=\"prompt\"><details><summary>{_esc(prompt_preview)}…</summary>"
            f"<pre>{_esc(prompt_text)}</pre></details></td>"
        )
        case_rows_html.append(
            f"<tr data-split=\"{_esc(split_code)}\">"
            f"<td class=\"id\"><code>{_esc(cid)}</code></td>"
            f"<td>{tags_html}</td>"
            f"<td>{_esc(split_disp)}</td>"
            + "".join(cells_html)
            + f"<td class=\"traces\">{''.join(traces_html_parts) if traces_html_parts else '—'}</td>"
            + prompt_html
            + "</tr>"
        )

    # Train-only grader/judge explanations in report.md (held-out test strictly omitted).
    train_ids = [cid for cid in sorted(all_case_ids) if case_meta[cid]["split"] != "test"]
    if train_ids:
        expl_heading = "## 训练集判分明细（已严格隐藏留出测试集详情）" if lang == "zh" else "## Train Split Explanations (Held-out Test Omitted)"
        md_lines.extend(["", expl_heading, ""])
        for cid in train_ids:
            for vn in vnames:
                expl = variant_data[vn]["case_expl"].get(cid)
                if expl:
                    if lang == "zh":
                        detail = "；".join(f"{_metric_short(k, metric_labels)}: {v}" for k, v in expl.items() if v != "pass") or "全部检查通过"
                    else:
                        detail = "; ".join(f"{k}: {v}" for k, v in expl.items() if v != "pass") or "all checks passed"
                    md_lines.append(f"- `{cid}` (`{vn}`): {detail}")

    report_md = flow_root / "report.md"
    _write_text_safe(flow_root, report_md, "\n".join(md_lines) + "\n")

    # Inert CSP-locked dashboard.html
    html_lang = "zh-CN" if lang == "zh" else "en"
    if lang == "zh":
        page_title = f"评测看板 — {flow_root.name}"
        heading_text = f"评测看板：{flow_root.name}"
        meta_line = (
            f"生成时间：{now_iso} · 核心指标：{primary_metric}（{primary_label}，越高越好）"
            f" · 共 {len(vnames)} 个版本 · {len(all_case_ids)} 道评测题 · 留出测试集详情已隐藏"
        )
        h_summary = "版本汇总对比"
        h_splits = "数据集切分对比（训练集 vs 留出测试集）"
        h_cases = "逐题评测明细"
        hint_cases = "点击任意表头可升序/降序排序；支持按数据集切分筛选。留出测试集仅展示得分与轨迹链接，不展开判分细节。"
        sum_headers = [("版本", "s"), ("变更说明", "s"), ("模型", "s"), ("题数", "n"), ("总通过率 (95% CI)", "n"), ("较基线配对差值", "s"), ("未计分异常", "n"), ("平均耗时", "n"), ("平均 Token (输入/输出)", "s"), ("平均工具调用", "n")]
        sp_headers = [("版本", "s"), ("切分", "s"), ("题数", "n"), ("均值 (95% CI)", "n"), ("较基线配对差值", "s")]
        case_head_fixed = [("题目 ID", "s"), ("分类标签", "s"), ("切分", "s")]
        case_head_tail = [("对话轨迹", "s"), ("输入题目", "s")]
        filter_bar_html = (
            "<div class=\"filters\" role=\"group\" aria-label=\"数据集切分筛选\">"
            "<button type=\"button\" class=\"fbtn active\" data-filter=\"all\">全部</button>"
            "<button type=\"button\" class=\"fbtn\" data-filter=\"train\">仅看训练集 (train)</button>"
            "<button type=\"button\" class=\"fbtn\" data-filter=\"test\">仅看留出测试集 (test)</button>"
            "</div>"
        )
    else:
        page_title = f"Eval Dashboard — {flow_root.name}"
        heading_text = f"Eval Dashboard: {flow_root.name}"
        meta_line = (
            f"Generated {now_iso} · Primary metric: {primary_metric} (higher is better)"
            f" · {len(vnames)} variant(s) · {len(all_case_ids)} cases"
        )
        h_summary = "Variant Summary"
        h_splits = "Split Breakdown (Train vs Held-out Test)"
        h_cases = "Per-Case Results"
        hint_cases = "Click any column header to sort. Held-out test explanations stay omitted."
        sum_headers = [("Variant", "s"), ("Change", "s"), ("Model", "s"), ("N", "n"), ("Mean (95% CI)", "n"), ("Paired vs Baseline", "s"), ("Errors", "n"), ("Avg Latency", "n"), ("Avg Tokens (in/out)", "s"), ("Avg Tools", "n")]
        sp_headers = [("Variant", "s"), ("Split", "s"), ("N", "n"), ("Mean (95% CI)", "n"), ("Paired vs Baseline", "s")]
        case_head_fixed = [("Case ID", "s"), ("Tags", "s"), ("Split", "s")]
        case_head_tail = [("Traces", "s"), ("Prompt", "s")]
        filter_bar_html = (
            "<div class=\"filters\" role=\"group\" aria-label=\"Filter by split\">"
            "<button type=\"button\" class=\"fbtn active\" data-filter=\"all\">All</button>"
            "<button type=\"button\" class=\"fbtn\" data-filter=\"train\">Train</button>"
            "<button type=\"button\" class=\"fbtn\" data-filter=\"test\">Held-out Test</button>"
            "</div>"
        )

    def _ths(cols: list[tuple[str, str]]) -> str:
        return "".join(f"<th data-k=\"{_esc(k)}\">{_esc(lbl)}</th>" for lbl, k in cols)

    sum_ths = _ths(sum_headers)
    sp_ths = _ths(sp_headers)
    case_ths = (
        _ths(case_head_fixed)
        + "".join(f"<th data-k=\"n\">{_esc(vn)}</th>" for vn in vnames)
        + _ths(case_head_tail)
    )

    ui_js = (
        "document.querySelectorAll('th[data-k]').forEach(function(th){th.addEventListener('click',function(){"
        "var t=th.closest('table'),tb=t.tBodies[0],i=Array.prototype.indexOf.call(th.parentNode.children,th);"
        "var asc=!th.classList.contains('asc');t.querySelectorAll('th').forEach(function(h){h.classList.remove('asc','desc')});"
        "th.classList.add(asc?'asc':'desc');var num=th.dataset.k==='n';"
        "var rows=Array.prototype.slice.call(tb.rows);rows.sort(function(a,b){var x=a.cells[i],y=b.cells[i];"
        "var u=num?parseFloat('v' in x.dataset?x.dataset.v:x.textContent):x.textContent.trim().toLowerCase();"
        "var w=num?parseFloat('v' in y.dataset?y.dataset.v:y.textContent):y.textContent.trim().toLowerCase();"
        "if(num){if(isNaN(u))u=-Infinity;if(isNaN(w))w=-Infinity;}return (u<w?-1:u>w?1:0)*(asc?1:-1);});"
        "rows.forEach(function(r){tb.appendChild(r);});});});"
        "document.querySelectorAll('.fbtn').forEach(function(btn){btn.addEventListener('click',function(){"
        "document.querySelectorAll('.fbtn').forEach(function(b){b.classList.remove('active');});btn.classList.add('active');"
        "var f=btn.dataset.filter;document.querySelectorAll('#cases tbody tr').forEach(function(tr){"
        "tr.style.display=(f==='all'||tr.dataset.split===f)?'':'none';});});});"
    )

    html_doc = f"""<!doctype html>
<html lang="{_esc(html_lang)}">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:" />
  <title>{_esc(page_title)}</title>
  <style>
    :root {{ color-scheme: light dark; --fg:#0f172a; --bg:#ffffff; --muted:#475569; --line:#cbd5e1; --th:#f8fafc; --code:#f1f5f9; --pass-bg:#dcfce7; --pass-fg:#166534; --warn-bg:#fef3c7; --warn-fg:#92400e; --fail-bg:#fee2e2; --fail-fg:#991b1b; --tag-bg:#e2e8f0; --tag-fg:#334155; --accent:#2563eb; }}
    @media (prefers-color-scheme: dark) {{
      :root {{ --fg:#e2e8f0; --bg:#0f172a; --muted:#94a3b8; --line:#334155; --th:#1e293b; --code:#1e293b; --pass-bg:#14532d; --pass-fg:#bbf7d0; --warn-bg:#78350f; --warn-fg:#fde68a; --fail-bg:#7f1d1d; --fail-fg:#fecaca; --tag-bg:#334155; --tag-fg:#cbd5e1; --accent:#60a5fa; }}
    }}
    body {{ font-family: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 24px auto; max-width: 1440px; padding: 0 16px; color: var(--fg); background: var(--bg); line-height: 1.5; }}
    h1 {{ font-size: 22px; margin: 0 0 8px; }}
    h2 {{ font-size: 17px; margin: 26px 0 10px; }}
    .meta, .hint {{ color: var(--muted); margin-bottom: 14px; font-size: 13px; }}
    table {{ border-collapse: collapse; width: 100%; margin-bottom: 20px; font-size: 13px; }}
    th, td {{ border: 1px solid var(--line); padding: 8px 10px; text-align: left; vertical-align: top; }}
    th {{ background: var(--th); cursor: pointer; user-select: none; white-space: nowrap; }}
    th.asc::after {{ content: " ▲"; font-size: 11px; }}
    th.desc::after {{ content: " ▼"; font-size: 11px; }}
    td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
    code {{ background: var(--code); padding: 2px 5px; border-radius: 4px; font-size: 12px; }}
    .pill {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; font-weight: 600; white-space: nowrap; }}
    .pill.pass {{ background: var(--pass-bg); color: var(--pass-fg); }}
    .pill.warn {{ background: var(--warn-bg); color: var(--warn-fg); }}
    .pill.fail {{ background: var(--fail-bg); color: var(--fail-fg); }}
    .pill.tag {{ background: var(--tag-bg); color: var(--tag-fg); font-weight: 500; margin: 1px 2px; }}
    .sub {{ font-size: 12px; color: var(--muted); margin-top: 4px; }}
    .notes, .prompt details {{ margin-top: 6px; }}
    summary {{ cursor: pointer; color: var(--accent); font-size: 12px; }}
    .note-body {{ font-size: 12px; color: var(--muted); margin-top: 4px; max-width: 360px; }}
    .traces {{ white-space: nowrap; font-size: 12px; }}
    .traces a {{ color: var(--accent); margin-right: 6px; }}
    .prompt pre {{ white-space: pre-wrap; max-width: 420px; font-size: 12px; background: var(--code); padding: 8px; border-radius: 6px; margin: 6px 0 0; }}
    .filters {{ margin-bottom: 10px; display: flex; gap: 8px; flex-wrap: wrap; }}
    .fbtn {{ border: 1px solid var(--line); background: var(--th); color: var(--fg); padding: 4px 10px; border-radius: 6px; cursor: pointer; font-size: 12px; }}
    .fbtn.active {{ border-color: var(--accent); color: var(--accent); font-weight: 600; }}
  </style>
</head>
<body>
  <h1>{_esc(heading_text)}</h1>
  <div class="meta">{_esc(meta_line)}</div>
  <h2>{_esc(h_summary)}</h2>
  <table>
    <thead><tr>{sum_ths}</tr></thead>
    <tbody>{''.join(summary_rows_html)}</tbody>
  </table>
  <h2>{_esc(h_splits)}</h2>
  <table>
    <thead><tr>{sp_ths}</tr></thead>
    <tbody>{''.join(split_rows_html)}</tbody>
  </table>
  {sub_section_html}
  <h2>{_esc(h_cases)}</h2>
  <div class="hint">{_esc(hint_cases)}</div>
  {filter_bar_html}
  <table id="cases">
    <thead><tr>{case_ths}</tr></thead>
    <tbody>{''.join(case_rows_html)}</tbody>
  </table>
  <script>{ui_js}</script>
</body>
</html>
"""
    dashboard_html = flow_root / "dashboard.html"
    _write_text_safe(flow_root, dashboard_html, html_doc)
    if also_report_html:
        _write_text_safe(flow_root, flow_root / "report.html", html_doc)
    return tsv_path, report_md, dashboard_html


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("flow_dir", type=Path, help="Path to eval flow directory (e.g. .evals/<flow>/ or .claude/hillclimb/<flow>/)")
    parser.add_argument("--lang", choices=("zh", "en"), default="zh", help="Report language (default: zh)")
    parser.add_argument("--also-report-html", action="store_true", help="Also write report.html alongside dashboard.html")
    args = parser.parse_args(argv)
    tsv, md, html_path = build_report(args.flow_dir, lang=args.lang, also_report_html=args.also_report_html)
    print(f"Wrote {tsv}\nWrote {md}\nWrote {html_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
