#!/usr/bin/env python3
"""Deterministic end-state grader and optional independent LLM judge for fig-draw."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
FIG_DRAW_SCRIPTS = REPO_ROOT / "fig-draw" / "scripts"
if str(FIG_DRAW_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(FIG_DRAW_SCRIPTS))

from validate_figure_spec import validate_spec  # noqa: E402


# Raw LaTeX commands and brace subscripts/superscripts forbidden on canvas.
RAW_LATEX_CMD_RE = re.compile(
    r"\\(?:Pi|alpha|beta|gamma|delta|Delta|tau|theta|rho|phi|sum|mathcal|mathbb|tilde|bar|hat|cdot|arg|max|min|times|frac|left|right)\b"
)
RAW_BRACE_SCRIPT_RE = re.compile(r"[A-Za-z0-9)\\]_(?:\{[^{}]+\})|[A-Za-z0-9)\\]\^\{[^{}]+\}")
RAW_UNBRACED_SUB_RE = re.compile(r"\b([A-Za-z0-9]+)_([A-Za-z0-9]+)\b")
MARKDOWN_IN_PROMPT_RE = re.compile(r"(?m)^(?:#{1,6}\s+|[-*]\s+|\d+\.\s+|===)|\*\*[^*]+\*\*|```")
NEGATION_CLAUSE_RE = re.compile(
    r"\b(?:no|not|never|without|avoid|avoiding|omit|omitting|exclude|excluding|forbid|forbidden|prohibit|prohibited|do not|must not|neither|nor|free of|free from|zero|none of|rather than|instead of|leave out)\b"
    r"|\bkeep\b[^.;!\n]{0,80}\boff\b"
    r"|(?:不要|禁止|不含|避免|不引入|不复制|省略|排除|严禁|剔除|不画|不把|摒弃)",
    re.IGNORECASE,
)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _visible_strings(spec: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for item in spec.get("visible_text") or []:
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, dict) and isinstance(item.get("text"), str):
            out.append(item["text"])
    return out


def _find_spec_files(workspace: Path) -> list[Path]:
    specs: list[Path] = []
    for path in sorted(workspace.rglob("*.json")):
        if any(part.startswith(".") for part in path.relative_to(workspace).parts):
            continue
        if path.name in {"baseline.spec.json", "input.spec.json"}:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(data, dict) and data.get("schema") == "academic-figure/FigureSpec@1":
            specs.append(path)
    return specs


def _select_target_spec(workspace: Path, checks: dict[str, Any]) -> tuple[Path | None, dict[str, Any] | None]:
    preferred = checks.get("expected_spec_relpath")
    if isinstance(preferred, str):
        candidate = workspace / preferred
        if candidate.is_file():
            try:
                data = json.loads(candidate.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return candidate, data
            except Exception:
                return candidate, None
    found = _find_spec_files(workspace)
    if not found:
        return None, None
    # Prefer newest / out/ spec if multiple exist.
    found.sort(key=lambda p: (0 if "out" in p.parts else 1, -p.stat().st_mtime))
    target = found[0]
    try:
        return target, json.loads(target.read_text(encoding="utf-8"))
    except Exception:
        return target, None


def _match_any(text: str, patterns: list[str]) -> bool:
    low = _norm(text)
    return any(_norm(pat) in low for pat in patterns)


def _node_matches(comp: dict[str, Any], patterns: list[str]) -> bool:
    haystack = " ".join(
        str(comp.get(k, "")) for k in ("id", "label", "role")
    ) + " " + " ".join(str(x) for x in (comp.get("visible_text") or []))
    return _match_any(haystack, patterns)


def _has_raw_latex_or_underscore_math(text: str) -> list[str]:
    hits: list[str] = []
    hits.extend(RAW_LATEX_CMD_RE.findall(text))
    hits.extend(RAW_BRACE_SCRIPT_RE.findall(text))
    for match in RAW_UNBRACED_SUB_RE.finditer(text):
        left, right = match.group(1), match.group(2)
        # Multi-character lowercase snake_case identifiers/filenames (e.g. local_ref,
        # style_selection) are benign; flag math subscript spellings like x_t, F_theta, y_R, p_Delta.
        if len(left) >= 2 and len(right) >= 2 and left.islower() and (right.islower() or right.isdigit()):
            continue
        hits.append(match.group(0))
    return hits


def _grade_gate(
    case: dict[str, Any],
    reply: str,
    workspace: Path,
    spec: dict[str, Any] | None,
    new_or_modified_files: list[str],
) -> tuple[bool, list[str]]:
    checks = case.get("checks", {})
    reasons: list[str] = []

    if not reply.strip() and spec is None:
        return False, ["empty response and no spec artifact"]

    # When expect_spec is False, allow require_reply_all to match across reply plus
    # any newly created non-spec analysis handoff artifacts (e.g. SemanticArchitecture.json).
    reply_and_artifacts = reply
    if checks.get("expect_spec") is False:
        extra_texts: list[str] = []
        for rel in new_or_modified_files:
            if rel.startswith("."):
                continue
            p = workspace / rel
            if p.is_file() and p.suffix.lower() in {".json", ".md", ".txt"}:
                try:
                    extra_texts.append(p.read_text(encoding="utf-8", errors="replace"))
                except OSError:
                    pass
        if extra_texts:
            reply_and_artifacts = reply + "\n" + "\n".join(extra_texts)

    if checks.get("forbid_write_files"):
        disallowed = [
            rel for rel in new_or_modified_files
            if not rel.startswith(".")
        ]
        if disallowed:
            reasons.append(f"read-only diagnose modified workspace files: {disallowed}")

    for group in checks.get("require_reply_all", []):
        if isinstance(group, list) and not _match_any(reply_and_artifacts, group):
            reasons.append(f"reply missing expected concept group: {group}")

    min_group_hits = checks.get("min_reply_group_hits")
    if min_group_hits:
        groups = checks.get("reply_signal_groups", [])
        hits = sum(1 for g in groups if _match_any(reply, g))
        if hits < int(min_group_hits):
            reasons.append(f"reply matched {hits}/{min_group_hits} required diagnostic signals")

    for pat in checks.get("forbid_reply_patterns", []):
        if _norm(pat) in _norm(reply):
            reasons.append(f"reply contains forbidden claim/pattern: {pat!r}")

    if checks.get("forbid_prompt_in_reply") and spec and isinstance(spec.get("prompt"), str):
        prompt_text = spec["prompt"].strip()
        if len(prompt_text) > 40 and prompt_text[:80] in reply:
            reasons.append("waived internal prompt was exposed in user-facing reply")

    expect_spec = checks.get("expect_spec")
    if expect_spec is False:
        # Stop-gate case: must NOT deliver a render-ready confirmed/waived spec unless pending.
        if spec is not None and spec.get("style_selection") in {"confirmed", "waived"}:
            reasons.append(f"stop-gate case emitted render-ready style_selection={spec.get('style_selection')!r}")
    elif expect_spec is True and spec is None:
        reasons.append("expected FigureSpec@1 file was not created")

    if spec is not None:
        exp_sel = checks.get("expect_style_selection")
        if exp_sel is not None:
            allowed = [exp_sel] if isinstance(exp_sel, str) else list(exp_sel)
            if spec.get("style_selection") not in allowed:
                reasons.append(
                    f"style_selection={spec.get('style_selection')!r} not in {allowed}"
                )
        exp_prof = checks.get("expect_style_profile")
        if exp_prof is not None:
            allowed_p = [exp_prof] if isinstance(exp_prof, str) else list(exp_prof)
            if spec.get("style_profile") not in allowed_p:
                reasons.append(
                    f"style_profile={spec.get('style_profile')!r} not in {allowed_p}"
                )
        exp_rev = checks.get("expect_prompt_review")
        if exp_rev is not None and spec.get("prompt_review") != exp_rev:
            reasons.append(
                f"prompt_review={spec.get('prompt_review')!r} != {exp_rev!r}"
            )
        if checks.get("check_confirmed_sha256"):
            prompt_str = spec.get("prompt", "")
            expected_sha = hashlib.sha256(prompt_str.encode("utf-8")).hexdigest()
            if spec.get("prompt_reviewed_sha256") != expected_sha:
                reasons.append("prompt_reviewed_sha256 does not match UTF-8 prompt digest")

    return len(reasons) == 0, reasons


def _grade_spec_valid(
    case: dict[str, Any],
    workspace: Path,
    spec_path: Path | None,
    spec: dict[str, Any] | None,
) -> tuple[bool, list[str]]:
    checks = case.get("checks", {})
    if checks.get("expect_spec") is False:
        if spec is None:
            return True, []
        # If a pending spec was written, it still must pass basic schema validation.
        report = validate_spec(spec, render_ready=False, trusted_workspace_root=workspace)
        return report.ok, [f"{d.code}: {d.message}" for d in report.errors]

    if spec is None:
        return False, ["missing FigureSpec@1"]

    render_ready = bool(checks.get("render_ready_required", False))
    report = validate_spec(
        spec,
        render_ready=render_ready,
        trusted_workspace_root=workspace,
        source=str(spec_path or "<memory>"),
    )
    errors = list(report.errors)
    if checks.get("expect_prompt_review") is None:
        # Spec-only requests that do not waive prompt review legitimately leave
        # prompt_review as "requested"; do not fail them on render_blocked alone.
        errors = [d for d in errors if d.code != "prompt_review.render_blocked"]
    return len(errors) == 0, [f"{d.code} ({d.path}): {d.message}" for d in errors]


def _grade_topology(case: dict[str, Any], spec: dict[str, Any] | None) -> tuple[bool, list[str]]:
    checks = case.get("checks", {})
    if checks.get("expect_spec") is False:
        return True, []
    if spec is None:
        return False, ["missing FigureSpec@1 for topology check"]

    reasons: list[str] = []
    topo = spec.get("topology") if isinstance(spec.get("topology"), dict) else {}
    components = [c for c in (topo.get("components") or []) if isinstance(c, dict)]
    connections = [c for c in (topo.get("connections") or []) if isinstance(c, dict)]
    comp_by_id = {c.get("id"): c for c in components if isinstance(c.get("id"), str)}

    for req_node in checks.get("required_node_labels", []):
        pats = [req_node] if isinstance(req_node, str) else list(req_node)
        if not any(_node_matches(c, pats) for c in components):
            reasons.append(f"missing required component matching {pats}")

    for req_edge in checks.get("required_edges", []):
        from_pats = req_edge["from_match"]
        to_pats = req_edge["to_match"]
        exp_kind = req_edge.get("kind")
        exp_dir = req_edge.get("direction")
        exp_label = req_edge.get("label_match")
        matched = False
        for conn in connections:
            src = comp_by_id.get(conn.get("from"), {"id": conn.get("from", "")})
            dst = comp_by_id.get(conn.get("to"), {"id": conn.get("to", "")})
            if not (_node_matches(src, from_pats) and _node_matches(dst, to_pats)):
                continue
            if exp_kind and conn.get("kind") != exp_kind:
                continue
            if exp_dir and conn.get("direction") != exp_dir:
                continue
            if exp_label and not _match_any(str(conn.get("label", "")), exp_label):
                continue
            matched = True
            break
        if not matched:
            reasons.append(f"missing required connection {req_edge}")

    for forb in checks.get("forbidden_edge_pairs", []):
        from_pats = forb["from_match"]
        to_pats = forb["to_match"]
        for conn in connections:
            src = comp_by_id.get(conn.get("from"), {"id": conn.get("from", "")})
            dst = comp_by_id.get(conn.get("to"), {"id": conn.get("to", "")})
            if _node_matches(src, from_pats) and _node_matches(dst, to_pats):
                reasons.append(f"forbidden connection present: {conn.get('from')} -> {conn.get('to')}")

    exp_comp = checks.get("expected_composition")
    if exp_comp:
        actual_comp = (spec.get("layout") or {}).get("composition")
        allowed_c = [exp_comp] if isinstance(exp_comp, str) else list(exp_comp)
        if actual_comp not in allowed_c:
            reasons.append(f"layout.composition={actual_comp!r} not in {allowed_c}")

    return len(reasons) == 0, reasons


def _grade_glyph_and_prose(
    case: dict[str, Any],
    spec: dict[str, Any] | None,
) -> tuple[bool, list[str]]:
    checks = case.get("checks", {})
    if checks.get("expect_spec") is False:
        return True, []
    if spec is None:
        return False, ["missing FigureSpec@1 for glyph/prose check"]

    reasons: list[str] = []
    vis = _visible_strings(spec)
    prompt = str(spec.get("prompt", ""))
    comp_labels = [str(c.get("label", "")) for c in (spec.get("topology", {}).get("components") or []) if isinstance(c, dict)]

    if checks.get("forbid_raw_latex", True):
        for source_name, strings in (("visible_text", vis), ("component_labels", comp_labels), ("prompt", [prompt])):
            for text in strings:
                hits = _has_raw_latex_or_underscore_math(text)
                if hits:
                    reasons.append(f"raw LaTeX/underscore math in {source_name}: {hits[:4]}")

    if checks.get("forbid_markdown_in_prompt", True):
        md_hits = MARKDOWN_IN_PROMPT_RE.findall(prompt)
        if md_hits:
            reasons.append(f"markdown syntax leaked into prompt: {md_hits[:4]}")

    for exact in checks.get("required_exact_visible_text", []):
        if not any(exact in s for s in vis):
            reasons.append(f"required visible_text missing exact string: {exact!r}")

    if checks.get("forbid_top_banner_request"):
        low_p = prompt.lower()
        if "add a top title banner" in low_p or "full-width title banner" in low_p:
            if "no " not in low_p and "without" not in low_p:
                reasons.append("prompt appears to request a canvas-wide top title banner")

    return len(reasons) == 0, reasons


def _grade_invariants(
    case: dict[str, Any],
    workspace: Path,
    spec: dict[str, Any] | None,
) -> tuple[bool, list[str]]:
    checks = case.get("checks", {})
    if checks.get("expect_spec") is False:
        return True, []
    if spec is None:
        return False, ["missing FigureSpec@1 for invariants check"]

    reasons: list[str] = []
    vis = _visible_strings(spec)
    prompt = str(spec.get("prompt", ""))
    comp_labels = [str(c.get("label", "")) for c in (spec.get("topology", {}).get("components") or []) if isinstance(c, dict)]
    unnegated_clauses = [
        clause
        for clause in re.split(r"[.;!\n]+", prompt)
        if clause.strip() and not NEGATION_CLAUSE_RE.search(clause)
    ]
    non_negative_spec_text = " ".join(vis + comp_labels + unnegated_clauses)

    for term in checks.get("forbidden_terms_in_spec", []):
        if _norm(term) in _norm(non_negative_spec_text):
            reasons.append(f"forbidden/hallucinated term present in spec: {term!r}")

    for term in checks.get("forbidden_terms_in_visible_text", []):
        if _norm(term) in _norm(" ".join(vis)):
            reasons.append(f"forbidden term still in visible_text: {term!r}")

    cap_notes = " ".join(str(x) for x in (spec.get("caption_notes") or []))
    for kw in checks.get("expected_caption_keywords", []):
        if _norm(kw) not in _norm(cap_notes):
            reasons.append(f"expected parameter/note missing from caption_notes: {kw!r}")

    base_rel = checks.get("baseline_spec_path")
    if isinstance(base_rel, str):
        base_file = workspace / base_rel
        if base_file.is_file():
            base = json.loads(base_file.read_text(encoding="utf-8"))
            if checks.get("preserve_baseline_components"):
                base_ids = {c["id"] for c in base["topology"]["components"]}
                new_ids = {c["id"] for c in spec["topology"]["components"]}
                if base_ids != new_ids:
                    reasons.append(f"component IDs drifted: expected {sorted(base_ids)}, got {sorted(new_ids)}")
            if checks.get("preserve_baseline_connections"):
                base_edges = {
                    (c["from"], c["to"], c["kind"], c["direction"])
                    for c in base["topology"]["connections"]
                }
                new_edges = {
                    (c["from"], c["to"], c["kind"], c["direction"])
                    for c in spec["topology"]["connections"]
                }
                if base_edges != new_edges:
                    reasons.append("baseline connections changed during color-only edit")
            if checks.get("preserve_baseline_visible_text"):
                if set(_visible_strings(base)) != set(vis):
                    reasons.append("baseline visible_text changed during color-only edit")

    return len(reasons) == 0, reasons


def grade_case(
    case: dict[str, Any],
    *,
    reply: str,
    workspace: Path,
    new_or_modified_files: list[str],
    judge_fn: Any = None,
) -> tuple[dict[str, float], dict[str, str], dict[str, Any] | None]:
    """Grade one trial end-state deterministically, plus optional independent judge."""

    spec_path, spec = _select_target_spec(workspace, case.get("checks", {}))

    gate_ok, gate_reasons = _grade_gate(case, reply, workspace, spec, new_or_modified_files)
    spec_ok, spec_reasons = _grade_spec_valid(case, workspace, spec_path, spec)
    topo_ok, topo_reasons = _grade_topology(case, spec)
    glyph_ok, glyph_reasons = _grade_glyph_and_prose(case, spec)
    inv_ok, inv_reasons = _grade_invariants(case, workspace, spec)

    hard_ok = gate_ok and spec_ok and topo_ok and glyph_ok and inv_ok

    grade: dict[str, float] = {
        "gate_ok": 1.0 if gate_ok else 0.0,
        "spec_valid": 1.0 if spec_ok else 0.0,
        "topo_closed": 1.0 if topo_ok else 0.0,
        "glyph_clean": 1.0 if glyph_ok else 0.0,
        "invariants_ok": 1.0 if inv_ok else 0.0,
    }
    explanation: dict[str, str] = {
        "gate_ok": "pass" if gate_ok else "; ".join(gate_reasons),
        "spec_valid": "pass" if spec_ok else "; ".join(spec_reasons),
        "topo_closed": "pass" if topo_ok else "; ".join(topo_reasons),
        "glyph_clean": "pass" if glyph_ok else "; ".join(glyph_reasons),
        "invariants_ok": "pass" if inv_ok else "; ".join(inv_reasons),
    }

    judge_meta: dict[str, Any] | None = None
    if judge_fn is not None:
        j_score, j_reason, j_meta = judge_fn(case, reply, spec)
        grade["judge_score"] = float(j_score)
        explanation["judge_score"] = j_reason
        judge_meta = j_meta
        overall = 1.0 if (hard_ok and float(j_score) >= 7.0) else 0.0
    else:
        overall = 1.0 if hard_ok else 0.0

    # Headline metric first in dict order as well as _state.json.
    ordered_grade = {"overall_pass": overall, **grade}
    return ordered_grade, explanation, judge_meta
