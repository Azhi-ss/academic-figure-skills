#!/usr/bin/env python3
"""Real-render eval for fig-draw: pi writes the FigureSpec, codex renders it, a vision judge checks the image.

Stage A  pi runs the variant's skill (baseline snapshot or working tree) and writes out/figure.spec.json.
Stage B  codex renders ONLY spec["prompt"] with its native image tool (no skill context), so image quality
         depends on the prompt the skill produced.
Stage C  a vision-capable judge (via pi) checks the image against the spec's nodes, edges and visible text.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from pathlib import Path
from typing import Any

EVALS_DIR = Path(__file__).resolve().parent
if str(EVALS_DIR) not in sys.path:
    sys.path.insert(0, str(EVALS_DIR))

from grader import _select_target_spec  # noqa: E402
from run_eval import (  # noqa: E402
    CODEX_BIN,
    PI_BIN,
    QUOTA_ERR_RE,
    _append_jsonl,
    _changed_files,
    _existing_keys,
    _extract_json_dict,
    _load_state,
    _materialize_workspace,
    _parse_codex_events,
    _parse_pi_events,
    _run_pi_with_retries,
    _split_pi_model,
    _variant_skill_source,
    compute_harness_sha,
)

DEFAULT_FLOW = EVALS_DIR.parent / ".claude" / "hillclimb" / "fig-draw-render"
DEFAULT_CASES = EVALS_DIR / "cases.json"
RENDER_CASES = (
    "sg_04_named_technical_tensor_construct",
    "sg_03_delegate_default_business_brief",
    "gp_02_chinese_labels_exact",
    "gp_03_dual_fidelity_gate_diamond",
    "eh_03_non_ml_cell_imaging",
    "dr_02_arrow_fix_keeps_composition",
)


def _labels(spec: dict[str, Any]) -> tuple[list[str], list[dict[str, str]], list[str]]:
    topo = spec.get("topology") or {}
    comps = [c for c in (topo.get("components") or []) if isinstance(c, dict)]
    by_id = {c.get("id"): str(c.get("label", c.get("id"))) for c in comps}
    nodes = []
    for c in comps:
        accepted = [str(c.get("label", c.get("id")))]
        accepted += [str(t) for t in (c.get("visible_text") or []) if str(t).strip() and str(t) not in accepted]
        nodes.append(" | ".join(accepted))
    edges = []
    for c in topo.get("connections") or []:
        if not isinstance(c, dict):
            continue
        edges.append(
            {
                "from": by_id.get(c.get("from"), str(c.get("from"))),
                "to": by_id.get(c.get("to"), str(c.get("to"))),
                "kind": str(c.get("kind", "")),
                "direction": str(c.get("direction", "")),
                "line": str(c.get("line", "")),
                "label": str(c.get("label", "")),
            }
        )
    vis: list[str] = []
    for item in spec.get("visible_text") or []:
        vis.append(item if isinstance(item, str) else str((item or {}).get("text", "")))
    return nodes, edges, [v for v in vis if v]


def _render_with_codex(spec: dict[str, Any], out_dir: Path, model: str, timeout_s: int) -> tuple[Path, dict[str, Any], float]:
    brief = str(spec.get("prompt", "")).strip()
    ratio = str(spec.get("aspect_ratio", "16:9"))
    prompt = (
        "Use your native image generation tool exactly once to render the brief below. Pass the brief to the tool "
        "verbatim: do not rewrite, shorten, or add to it. Aspect ratio: "
        f"{ratio}. Use an opaque white background unless the brief says otherwise.\n\n"
        f"<brief>\n{brief}\n</brief>\n\n"
        "After generation, copy the generated image to ./figure.png in the current directory and reply with only DONE."
    )
    cmd = [
        CODEX_BIN, "exec", "--json", "--ephemeral", "--skip-git-repo-check",
        "-s", "workspace-write", "-C", str(out_dir.resolve()), "-m", model, "-",
    ]
    t0 = time.monotonic()
    try:
        proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(f"codex render exceeded {timeout_s}s") from exc
    latency = time.monotonic() - t0
    parsed = _parse_codex_events(proc.stdout)
    err = "\n".join(p for p in (parsed.get("error_messages", ""), proc.stderr or "") if p)
    img = out_dir / "figure.png"
    if not img.is_file() or img.stat().st_size < 1000:
        if QUOTA_ERR_RE.search(err) or "usage limit" in err.lower():
            raise RuntimeError(f"quota_exhausted: {err.strip()[:300]}")
        raise RuntimeError(f"render_failed: no image produced (rc={proc.returncode}) {err.strip()[:300]}")
    return img, parsed, latency


def _vision_judge(image: Path, spec: dict[str, Any], judge_model: str, timeout_s: int) -> tuple[dict[str, Any], dict[str, Any]]:
    nodes, edges, vis = _labels(spec)
    node_lines = "\n".join(f"  {i}: {n}" for i, n in enumerate(nodes))
    edge_lines = "\n".join(
        f"  {i}: {e['from']} -> {e['to']} ({e['kind']}, {e['line']}, direction={e['direction']}"
        + (f", label={e['label']!r}" if e["label"] else "")
        + ")"
        for i, e in enumerate(edges)
    )
    prompt = (
        "You are a strict visual auditor of an academic figure. The attached image figure.png must match this specification. "
        "Look only at what is actually drawn.\n\n"
        f"NODES (each must be visible; a node passes if ANY of its '|'-separated texts is drawn as its label, "
        f"e.g. a decision diamond may show only its condition):\n{node_lines}\n\n"
        f"EDGES (each must be drawn as an arrow between exactly these nodes, in the stated direction):\n{edge_lines or '  (none)'}\n\n"
        f"ALLOWED VISIBLE TEXT: {json.dumps(vis, ensure_ascii=False)}\n\n"
        "Answer with ONLY one JSON object, no code fences:\n"
        '{"nodes": [true/false per node index], "edges": [true/false per edge index], '
        '"text_ok": true if every label is spelled exactly and legible with no garbled glyphs, '
        '"no_extra": true if there are no extra arrows, extra modules, invented labels or stray text beyond the specification, '
        '"score": <0-10 overall fidelity>, "reason": "<one sentence>"}'
    )
    with tempfile.TemporaryDirectory() as tmp:
        jdir = Path(tmp)
        (jdir / ".git").mkdir()
        shutil.copy2(image, jdir / "figure.png")
        provider, mid = _split_pi_model(judge_model)
        cmd = [PI_BIN, "-p", "--mode", "json", "--no-session", "--no-extensions", "--no-mcp", "--no-skills",
               "--no-context-files", "--no-tools", "--thinking", "low"]
        if provider:
            cmd += ["--provider", provider]
        cmd += ["--model", mid, "--", "@figure.png", prompt]
        try:
            proc = subprocess.run(cmd, cwd=str(jdir.resolve()), capture_output=True, text=True, timeout=timeout_s)
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError(f"vision judge exceeded {timeout_s}s") from exc
        parsed = _parse_pi_events(proc.stdout)
    if not parsed["reply"]:
        raise RuntimeError(f"judge_empty: {(parsed['error_messages'] or proc.stderr)[:300]}")
    data = _extract_json_dict(parsed["reply"])
    if len(data.get("nodes", [])) != len(nodes) or len(data.get("edges", [])) != len(edges):
        raise ValueError(f"judge_shape_mismatch: nodes {len(data.get('nodes', []))}/{len(nodes)} edges {len(data.get('edges', []))}/{len(edges)}")
    return data, {"judge_model": parsed.get("model") or judge_model, "judge_usage": parsed["usage"]}


def _norm_text(s: str) -> str:
    return "".join(unicodedata.normalize("NFKC", str(s)).lower().split())


def _spec_closed(spec: dict[str, Any], case: dict[str, Any]) -> tuple[float, list[str]]:
    """Every visible string must be traceable to the user request or the case fixtures (no invented labels)."""

    sources = [str(case.get("prompt", ""))]
    for content in (case.get("fixtures") or {}).values():
        sources.append(content if isinstance(content, str) else json.dumps(content, ensure_ascii=False))
    haystack = _norm_text("\n".join(sources))
    _nodes, _edges, vis = _labels(spec)
    invented = []
    for v in vis:
        # A compound label such as "Yes: LLM-Fidelity Loop" is fine when every piece is sourced.
        pieces = [p for p in re.split(r"[:：/|,，·]", v) if _norm_text(p)]
        if any(_norm_text(p) not in haystack for p in pieces):
            invented.append(v)
    return (0.0 if invented else 1.0), invented


def _grade(data: dict[str, Any], spec_closed: float, invented: list[str]) -> tuple[dict[str, float], dict[str, str]]:
    n = [bool(x) for x in data["nodes"]]
    e = [bool(x) for x in data["edges"]]
    node_recall = sum(n) / len(n) if n else 1.0
    edge_recall = sum(e) / len(e) if e else 1.0
    text_ok = 1.0 if data.get("text_ok") else 0.0
    no_extra = 1.0 if data.get("no_extra") else 0.0
    score = float(data.get("score", 0))
    passed = 1.0 if (node_recall == 1.0 and edge_recall == 1.0 and text_ok and no_extra and score >= 7.0 and spec_closed) else 0.0
    grade = {
        "render_pass": passed,
        "spec_closed": spec_closed,
        "node_recall": node_recall,
        "edge_recall": edge_recall,
        "text_ok": text_ok,
        "no_extra": no_extra,
        "vision_score": score,
    }
    expl = {"vision_score": str(data.get("reason", ""))}
    if invented:
        expl["spec_closed"] = "规格中出现用户未给出的可见文字：" + "；".join(invented[:6])
    return grade, expl


def run(args: argparse.Namespace) -> int:
    flow = Path(args.flow).resolve()
    state = _load_state(flow)
    if state.get("harness_sha") != compute_harness_sha(flow, state):
        print("Error: harness SHA mismatch. Review evals/ and run with --approve-harness.", file=sys.stderr)
        return 2
    if args.judge_model == args.model:
        print("Error: --judge-model must differ from --model.", file=sys.stderr)
        return 2

    cases_all = json.loads(Path(args.cases).read_text(encoding="utf-8"))["cases"]
    wanted = set(args.cases_filter.split(",")) if args.cases_filter else set(RENDER_CASES)
    cases = [c for c in cases_all if c["id"] in wanted]
    vdir = flow / args.variant
    (vdir / "traces").mkdir(parents=True, exist_ok=True)
    (vdir / "images").mkdir(parents=True, exist_ok=True)
    results_path, errors_path = vdir / "results.jsonl", vdir / "errors.jsonl"
    done = _existing_keys(results_path)
    skill_src = _variant_skill_source(flow, args.variant)
    tasks = [(c, r) for c in cases for r in range(args.reps) if (c["id"], r) not in done]
    if not tasks:
        print("Nothing to run.")
        return 0

    def one(item: tuple[dict[str, Any], int]) -> str:
        case, rep = item
        cid = case["id"]

        def fail(cls: str, exc: Exception, extra: dict[str, Any] | None = None) -> str:
            _append_jsonl(errors_path, {"prompt_id": cid, "rep": rep, "failure_class": cls, "error": str(exc)[:400],
                                        "model": args.model, **(extra or {})})
            return f"ERROR {cls} {cid}#rep{rep}: {str(exc)[:160]}"

        with tempfile.TemporaryDirectory() as tmp:
            trial = Path(tmp)
            initial = _materialize_workspace(trial, skill_src, case)
            user_prompt = (
                f"工作区路径: {trial.resolve()}\n"
                "当前为单轮非交互评测环境（请直接在最终文本回复中输出面向用户的完整说明或提问，不要调用交互式弹窗工具如 ask_question）。\n"
                f"请先读取并严格遵循当前工作区内的技能定义 `{trial.resolve()}/.agents/skills/fig-draw/SKILL.md`"
                "（按需读取同目录下的 references/ 或 `../fig-analyze/SKILL.md`，忽略任何全局同名技能），完成以下请求：\n\n"
                f"{case['prompt']}"
            )
            try:
                parsed, spec_latency, attempts = _run_pi_with_retries(
                    user_prompt, trial, model=args.model, timeout_s=args.timeout_s
                )
            except PermissionError:
                raise
            except TimeoutError as exc:
                return fail("timeout", exc)
            except Exception as exc:  # noqa: BLE001
                return fail("quota_exhausted" if "quota_exhausted" in str(exc) else "harness_error", exc)

            _spec_path, spec = _select_target_spec(trial, case.get("checks", {}))
            turns = [{"role": "user", "content": user_prompt}] + parsed["turns"]
            trace_rel = f"{args.variant}/traces/{cid}_rep{rep}.json"
            row: dict[str, Any] = {
                "prompt_id": cid, "rep": rep, "split": case.get("split", "train"), "tags": case.get("tags", []), "prompt": case["prompt"],
                "stop_reason": parsed["stop_reason"], "status": "ok", "model": parsed.get("model") or args.model,
                "attempts": attempts, "tool_calls": parsed["tool_calls"], "usage": parsed["usage"],
                "trace_path": trace_rel, "meta": {"changed_files": _changed_files(trial, initial)},
            }
            if not isinstance(spec, dict) or not str(spec.get("prompt", "")).strip():
                row.update(
                    latency_s=round(spec_latency, 3),
                    grade={"render_pass": 0.0, "spec_closed": 0.0, "node_recall": 0.0, "edge_recall": 0.0, "text_ok": 0.0, "no_extra": 0.0, "vision_score": 0.0},
                    explanation={"vision_score": "技能未产出含 prompt 的 FigureSpec，无法渲染"},
                )
                (vdir / "traces" / f"{cid}_rep{rep}.json").write_text(json.dumps(turns, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                _append_jsonl(results_path, row)
                return f"FAIL(no spec) {cid}#rep{rep}"

            (vdir / "specs").mkdir(exist_ok=True)
            (vdir / "specs" / f"{cid}_rep{rep}.json").write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            closed, invented = _spec_closed(spec, case)
            try:
                img, codex_parsed, render_latency = _render_with_codex(spec, trial, args.render_model, args.render_timeout_s)
                saved = vdir / "images" / f"{cid}_rep{rep}.png"
                shutil.copy2(img, saved)
                data, judge_meta = _vision_judge(saved, spec, args.judge_model, args.timeout_s)
                grade, expl = _grade(data, closed, invented)
            except TimeoutError as exc:
                return fail("timeout", exc)
            except Exception as exc:  # noqa: BLE001
                s = str(exc)
                cls = "quota_exhausted" if "quota_exhausted" in s else "render_failed" if "render_failed" in s else "grader_error"
                return fail(cls, exc)

            turns.append({"role": "assistant", "content": f"[rendered image] {saved.relative_to(flow)}\n\nbrief:\n{spec.get('prompt', '')}"})
            (vdir / "traces" / f"{cid}_rep{rep}.json").write_text(json.dumps(turns, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            row.update(
                latency_s=round(spec_latency + render_latency, 3), grade=grade, explanation=expl,
                judge_model=judge_meta["judge_model"], judge_usage=judge_meta["judge_usage"],
            )
            row["meta"].update(
                image_path=str(saved.relative_to(flow)), render_model=args.render_model,
                render_latency_s=round(render_latency, 3), render_usage=codex_parsed.get("usage"),
                spec_latency_s=round(spec_latency, 3),
            )
            _append_jsonl(results_path, row)
            return f"{'PASS' if grade['render_pass'] == 1.0 else 'FAIL'} {cid}#rep{rep}"

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.concurrency)) as pool:
            for msg in pool.map(one, tasks):
                print(msg)
    except PermissionError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 3
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--flow", default=str(DEFAULT_FLOW))
    p.add_argument("--cases", default=str(DEFAULT_CASES))
    p.add_argument("--variant", default="v1")
    p.add_argument("--model", required=True, help="pi model that runs the skill, e.g. bohrium-dp/dp-deepseek-v4.1-flash")
    p.add_argument("--render-model", default="gpt-6.2-astra", help="codex model that calls native image generation")
    p.add_argument("--judge-model", required=True, help="pi vision-capable judge, e.g. bohrium/kimi-k3.1-pro")
    p.add_argument("--reps", type=int, default=1)
    p.add_argument("--concurrency", type=int, default=3)
    p.add_argument("--timeout-s", type=int, default=300)
    p.add_argument("--render-timeout-s", type=int, default=420)
    p.add_argument("--cases-filter", default=None)
    p.add_argument("--approve-harness", action="store_true")
    args = p.parse_args(argv)
    flow = Path(args.flow).resolve()
    if args.approve_harness:
        state = _load_state(flow)
        state["harness_sha"] = compute_harness_sha(flow, state)
        (flow / "_state.json").write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Approved harness SHA-256: {state['harness_sha']}")
        return 0
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
