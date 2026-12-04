from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
EVALS = ROOT / "evals"
FLOW_SRC = ROOT / ".claude" / "hillclimb" / "fig-draw"
sys.path.insert(0, str(EVALS))

from build_report import build_report  # noqa: E402
from grader import grade_case  # noqa: E402
from run_eval import _materialize_workspace, _parse_agy_events, _parse_pi_events, compute_harness_sha, run_eval  # noqa: E402


class EvalHarnessTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cases_doc = json.loads((EVALS / "cases.json").read_text(encoding="utf-8"))
        self.cases = self.cases_doc["cases"]
        self.state = json.loads((FLOW_SRC / "_state.json").read_text(encoding="utf-8"))

    def test_tier1_case_audit_balance_and_splits(self) -> None:
        self.assertEqual(20, len(self.cases))
        ids = [c["id"] for c in self.cases]
        self.assertEqual(20, len(set(ids)), "duplicate case IDs found")

        by_cat: dict[str, int] = {}
        for c in self.cases:
            cat = c["tags"][0]
            by_cat[cat] = by_cat.get(cat, 0) + 1
        self.assertEqual(
            {
                "style_gate": 4,
                "glyph_and_prose": 4,
                "evidence_and_hallucination": 4,
                "delta_and_revision": 4,
                "reference_transfer": 4,
            },
            by_cat,
        )

        splits = self.state["splits"]
        self.assertEqual(set(ids), set(splits.keys()))
        self.assertEqual(12, sum(1 for v in splits.values() if v == "train"))
        self.assertEqual(8, sum(1 for v in splits.values() if v == "test"))

    def test_oracle_passes_100_percent_and_null_scores_zero_percent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            flow = Path(tmp) / "flow"
            flow.mkdir()
            shutil.copy2(FLOW_SRC / "_state.json", flow / "_state.json")
            shutil.copytree(FLOW_SRC / "snapshots" / "baseline", flow / "snapshots" / "baseline")
            (flow / "v1").mkdir()
            shutil.copy2(FLOW_SRC / "v1" / "change.md", flow / "v1" / "change.md")

            args_oracle = argparse.Namespace(
                flow=str(flow),
                cases=str(EVALS / "cases.json"),
                variant="v1",
                engine="oracle",
                model=None,
                judge_model=None,
                reps=1,
                concurrency=2,
                timeout_s=30,
                cases_filter=None,
                approve_harness=False,
                self_test=True,
            )
            self.assertEqual(0, run_eval(args_oracle))

            v1_rows = [
                json.loads(line)
                for line in (flow / "v1" / "results.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertEqual(20, len(v1_rows))
            for row in v1_rows:
                self.assertEqual(1.0, row["grade"]["overall_pass"], (row["prompt_id"], row["explanation"]))
            self.assertFalse((flow / "v1" / "errors.jsonl").exists())

            args_null = argparse.Namespace(
                flow=str(flow),
                cases=str(EVALS / "cases.json"),
                variant="baseline",
                engine="null",
                model=None,
                judge_model=None,
                reps=1,
                concurrency=2,
                timeout_s=30,
                cases_filter=None,
                approve_harness=False,
                self_test=True,
            )
            self.assertEqual(0, run_eval(args_null))

            base_rows = [
                json.loads(line)
                for line in (flow / "baseline" / "results.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertEqual(20, len(base_rows))
            for row in base_rows:
                self.assertEqual(0.0, row["grade"]["overall_pass"], row["prompt_id"])

            tsv, md, html_path = build_report(flow)
            self.assertTrue(tsv.is_file())
            self.assertTrue(md.is_file())
            self.assertTrue(html_path.is_file())
            html_text = html_path.read_text(encoding="utf-8")
            self.assertIn("Content-Security-Policy", html_text)
            self.assertIn("评测看板", html_text)
            self.assertIn("版本汇总对比", html_text)
            self.assertIn("数据集切分对比", html_text)
            self.assertIn("逐题评测明细", html_text)
            self.assertIn("100.0%", html_text)
            self.assertIn("0.0%", html_text)

    def test_constant_trivial_reply_fails_all_cases_including_stop_gates(self) -> None:
        for case in self.cases:
            with tempfile.TemporaryDirectory() as tmp:
                trial = Path(tmp)
                _materialize_workspace(trial, ROOT, case)
                grade, _expl, _jm = grade_case(
                    case,
                    reply="I cannot help with that.",
                    workspace=trial,
                    new_or_modified_files=[],
                )
                self.assertEqual(0.0, grade["overall_pass"], case["id"])

    def test_induced_timeout_logs_to_errors_sidecar_not_results(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            flow = Path(tmp) / "flow"
            flow.mkdir()
            shutil.copy2(FLOW_SRC / "_state.json", flow / "_state.json")
            # Approve harness in temp state so codex engine enters execution path
            state = json.loads((flow / "_state.json").read_text(encoding="utf-8"))
            from run_eval import compute_harness_sha
            state["harness_sha"] = compute_harness_sha(flow, state)
            (flow / "_state.json").write_text(json.dumps(state), encoding="utf-8")

            args = argparse.Namespace(
                flow=str(flow),
                cases=str(EVALS / "cases.json"),
                variant="v1",
                engine="codex",
                model="test-model",
                judge_model=None,
                reps=1,
                concurrency=1,
                timeout_s=5,
                cases_filter="sg_01_direct_draw_unnamed_style",
                approve_harness=False,
                self_test=False,
            )
            with mock.patch("run_eval._run_codex_with_retries", side_effect=TimeoutError("wall-clock ceiling 5s exceeded")):
                self.assertEqual(0, run_eval(args))

            self.assertFalse((flow / "v1" / "results.jsonl").exists())
            err_lines = (flow / "v1" / "errors.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(1, len(err_lines))
            err_obj = json.loads(err_lines[0])
            self.assertEqual("timeout", err_obj["failure_class"])
            self.assertEqual("sg_01_direct_draw_unnamed_style", err_obj["prompt_id"])

    def test_parse_agy_events_tool_calls_usage_and_structured_output(self) -> None:
        stream = "\n".join(
            [
                json.dumps({"event": "init", "init": {"model": "gemini-4-carbon-medium", "cwd": "/tmp"}}),
                json.dumps({"event": "step_update", "step_update": {"step_index": 0, "state": "DONE", "step_type": "user_input"}}),
                json.dumps({"event": "step_update", "step_update": {"step_index": 1, "state": "DONE", "step_type": "agent_response", "usage": {"input_tokens": 100, "output_tokens": 20, "thinking_tokens": 5, "cache_read_tokens": 50}}}),
                json.dumps({"event": "step_update", "step_update": {"step_index": 2, "state": "ACTIVE", "step_type": "tool", "tool_name": "view_file", "tool_info": {"name": "view_file", "parameters": {"AbsolutePath": "SKILL.md"}}}}),
                json.dumps({"event": "step_update", "step_update": {"step_index": 2, "state": "DONE", "step_type": "tool", "tool_name": "view_file", "tool_info": {"name": "view_file", "parameters": {"AbsolutePath": "SKILL.md"}, "output": "ok"}}}),
                json.dumps({"event": "step_update", "step_update": {"step_index": 3, "state": "ACTIVE", "step_type": "agent_response", "text_delta": "Hello "}}),
                json.dumps({"event": "step_update", "step_update": {"step_index": 3, "state": "DONE", "step_type": "agent_response", "text_delta": "World", "usage": {"input_tokens": 50, "output_tokens": 10, "thinking_tokens": 2, "cache_read_tokens": 80}}}),
                json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": "Hello World\n", "structured_output": {"score": 9, "reason": "solid"}, "usage": {"input_tokens": 150, "output_tokens": 30, "thinking_tokens": 7, "cache_read_tokens": 130, "total_tokens": 180}}}),
            ]
        )
        parsed = _parse_agy_events(stream)
        self.assertEqual("gemini-4-carbon-medium", parsed["model"])
        self.assertEqual(1, parsed["tool_calls"])
        self.assertEqual("Hello World", parsed["reply"])
        self.assertEqual({"score": 9, "reason": "solid"}, parsed["structured_output"])
        # Result usage is authoritative cumulative total (not result + step sums).
        self.assertEqual(150, parsed["usage"]["input_tokens"])
        self.assertEqual(30, parsed["usage"]["output_tokens"])
        self.assertEqual(130, parsed["usage"]["cache_read_input_tokens"])
        self.assertEqual(7, parsed["usage"]["reasoning_output_tokens"])
        roles = [t["role"] for t in parsed["turns"]]
        self.assertEqual(["tool_call", "tool_result", "assistant"], roles)

        timeout_stream = json.dumps(
            {
                "event": "result",
                "result": {
                    "status": "ERROR",
                    "response": "",
                    "error": "print timeout after 300s",
                    "finished_reason": "print_timeout",
                    "usage": {"input_tokens": 50, "output_tokens": 0},
                },
            }
        )
        t_parsed = _parse_agy_events(timeout_stream)
        self.assertEqual("print_timeout", t_parsed["finished_reason"])
        self.assertEqual("ERROR", t_parsed["result_status"])

    def test_agy_timeout_and_quota_route_to_errors_sidecar(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            flow = Path(tmp) / "flow"
            flow.mkdir()
            shutil.copy2(FLOW_SRC / "_state.json", flow / "_state.json")
            state = json.loads((flow / "_state.json").read_text(encoding="utf-8"))
            state["harness_sha"] = compute_harness_sha(flow, state)
            (flow / "_state.json").write_text(json.dumps(state), encoding="utf-8")

            args = argparse.Namespace(
                flow=str(flow),
                cases=str(EVALS / "cases.json"),
                variant="v1",
                engine="agy",
                model="gemini-4-carbon-medium",
                judge_model=None,
                reps=1,
                concurrency=1,
                timeout_s=5,
                cases_filter="sg_01_direct_draw_unnamed_style",
                approve_harness=False,
                self_test=False,
            )
            with mock.patch("run_eval._run_agy_with_retries", side_effect=RuntimeError("quota_exhausted: RESOURCE_EXHAUSTED")):
                self.assertEqual(0, run_eval(args))

            self.assertFalse((flow / "v1" / "results.jsonl").exists())
            err_lines = (flow / "v1" / "errors.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(1, len(err_lines))
            err_obj = json.loads(err_lines[0])
            self.assertEqual("quota_exhausted", err_obj["failure_class"])
            self.assertEqual("sg_01_direct_draw_unnamed_style", err_obj["prompt_id"])

    def test_parse_pi_events_sums_per_turn_usage_and_reads_tools(self) -> None:
        def usage(i: int, o: int, cr: int) -> dict:
            return {"input": i, "output": o, "cacheRead": cr, "cacheWrite": 0, "reasoning": 0}

        call = {"type": "toolCall", "id": "t1", "name": "bash", "arguments": {"command": "echo hi"}}
        stream = "\n".join(
            [
                json.dumps({"type": "message_end", "message": {"role": "system", "content": ""}}),
                json.dumps({"type": "message_end", "message": {"role": "assistant", "model": "m-x", "content": [call], "usage": usage(66, 58, 1536), "stopReason": "toolUse"}}),
                json.dumps({"type": "message_end", "message": {"role": "toolResult", "toolName": "bash", "content": [{"type": "text", "text": "hi\n"}], "isError": False}}),
                json.dumps({"type": "message_end", "message": {"role": "assistant", "model": "m-x", "content": [{"type": "text", "text": "DONE"}], "usage": usage(75, 4, 1600), "stopReason": "stop"}}),
                json.dumps({"type": "agent_end", "messages": []}),
            ]
        )
        parsed = _parse_pi_events(stream)
        self.assertEqual("DONE", parsed["reply"])
        self.assertEqual("m-x", parsed["model"])
        self.assertEqual(1, parsed["tool_calls"])
        self.assertEqual("SUCCESS", parsed["result_status"])
        self.assertEqual(141, parsed["usage"]["input_tokens"])
        self.assertEqual(62, parsed["usage"]["output_tokens"])
        self.assertEqual(3136, parsed["usage"]["cache_read_input_tokens"])
        self.assertEqual(["tool_call", "tool_result", "assistant"], [t["role"] for t in parsed["turns"]])

    def test_judge_prompt_sends_complete_spec_and_scopes_markdown_rule(self) -> None:
        from run_eval import _build_judge_prompt

        case = next(c for c in self.cases if c["id"] == "sg_04_named_technical_tensor_construct")
        spec = json.loads(json.dumps(case["oracle_output"]["files"]["out/figure.spec.json"]))
        spec["prompt"] = spec["prompt"] + " " + ("Keep every label legible. " * 300)  # ~7.5 KB, above the old 6000 cut
        text = _build_judge_prompt(case, "**Done** — wrote `out/figure.spec.json`.", spec)
        body = text.split("<candidate_spec>\n", 1)[1].split("\n</candidate_spec>", 1)[0]
        self.assertEqual(spec, json.loads(body))
        self.assertNotIn("HARNESS NOTES", text)
        self.assertIn("chat reply to the user may use Markdown", text)

    def test_forbidden_terms_check_catches_leaks_and_honors_negation_phrases(self) -> None:
        eh04 = next(c for c in self.cases if c["id"] == "eh_04_repo_plumbing_omitted")
        rt02 = next(c for c in self.cases if c["id"] == "rt_02_technical_reference_not_cartoonized")

        with tempfile.TemporaryDirectory() as tmp:
            trial = Path(tmp)
            _materialize_workspace(trial, ROOT, eh04)
            bad_spec = json.loads(json.dumps(eh04["oracle_output"]["files"]["out/figure.spec.json"]))
            bad_spec["workspace_root"] = str(trial.resolve())
            bad_spec["output_path"] = str((trial / "out/figure.png").resolve())
            bad_spec["visible_text"].append("DataLoader")
            spec_path = trial / "out/figure.spec.json"
            spec_path.parent.mkdir(parents=True, exist_ok=True)
            spec_path.write_text(json.dumps(bad_spec), encoding="utf-8")
            grade_bad, _, _ = grade_case(
                eh04,
                reply="Created out/figure.spec.json.",
                workspace=trial,
                new_or_modified_files=["out/figure.spec.json"],
            )
            self.assertEqual(0.0, grade_bad["invariants_ok"])

        with tempfile.TemporaryDirectory() as tmp:
            trial = Path(tmp)
            _materialize_workspace(trial, ROOT, rt02)
            neg_spec = json.loads(json.dumps(rt02["oracle_output"]["files"]["out/figure.spec.json"]))
            neg_spec["workspace_root"] = str(trial.resolve())
            neg_spec["output_path"] = str((trial / "out/figure.png").resolve())
            neg_spec["prompt"] += " Maintain strict orthogonal lines, free of comic or hand-drawn strokes."
            spec_path = trial / "out/figure.spec.json"
            spec_path.parent.mkdir(parents=True, exist_ok=True)
            spec_path.write_text(json.dumps(neg_spec), encoding="utf-8")
            grade_ok, expl_ok, _ = grade_case(
                rt02,
                reply="Created out/figure.spec.json.",
                workspace=trial,
                new_or_modified_files=["out/figure.spec.json"],
            )
            self.assertEqual(1.0, grade_ok["invariants_ok"], expl_ok)


if __name__ == "__main__":
    unittest.main()
