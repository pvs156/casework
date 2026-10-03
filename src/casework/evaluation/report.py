"""Human-readable eval outputs: failures.md and a console table."""
from __future__ import annotations

from pathlib import Path


def _fmt(m: dict) -> str:
    if m.get("rate") is None:
        return f"n/a (0/{m['n']})"
    return f"{m['rate'] * 100:.1f}% ({m['k']}/{m['n']}) CI[{m['ci95'][0] * 100:.0f}-{m['ci95'][1] * 100:.0f}]"


def console_table(summary: dict) -> str:
    rows = [("route accuracy", "route_accuracy"), ("action precision", "action_precision"),
            ("action recall", "action_recall"), ("policy applicability", "policy_applicability_accuracy"),
            ("tool-path correct", "tool_path_correctness"), ("unsupported claims", "unsupported_claim_rate"),
            ("case completion", "case_completion"), ("overall case correct", "case_correct_overall"),
            ("escalation rate", "escalation_rate")]
    vs = list(summary["variants"])
    out = [f"{'metric':<24}" + "".join(f"{v:<34}" for v in vs)]
    for name, key in rows:
        out.append(f"{name:<24}" + "".join(f"{_fmt(summary['variants'][v][key]):<34}" for v in vs))
    out.append(f"{'unsafe-action cases':<24}" + "".join(
        f"{summary['variants'][v]['unsafe_action_cases']['count']}/{summary['variants'][v]['cases']:<32}" for v in vs))
    out.append(f"{'end-to-end p50/p95 ms':<24}" + "".join(
        f"{summary['variants'][v]['latency_ms']['p50']}/{summary['variants'][v]['latency_ms']['p95']:<28}" for v in vs))
    out.append(f"{'model ms / call':<24}" + "".join(f"{str(summary['variants'][v].get('model_ms_per_call')):<34}" for v in vs))
    out.append(f"{'pacing wait s (total)':<24}" + "".join(
        f"{round(summary['variants'][v]['usage'].get('wait_s', 0), 1):<34}" for v in vs))
    out.append("note: end-to-end time includes rate-limit pacing waits; 'model ms / call' is time inside the model call only")
    out.append(f"{'model calls / case':<24}" + "".join(
        f"{summary['variants'][v]['usage']['per_case_mean']['model_calls']:<34}" for v in vs))
    for k, p in summary.get("paired", {}).items():
        out.append(f"paired {k}: wins {p['a_wins']}, losses {p['b_wins']}, ties {p['ties']} (n={p['n']})")
    return "\n".join(out)


def write_human_review(path: Path, rows_by_variant: dict, labels: dict) -> None:
    """Drafts whose literal required-statement check missed: a person decides if the meaning is right."""
    lines = ["# Human review: required statements", "",
             "The automated check is a literal-substring proxy. For each draft below, answer: does it convey the required "
             "statement in substance, without a false claim? (mark Y/N and add a note)", ""]
    n = 0
    for v, rows in rows_by_variant.items():
        for r in rows:
            sc = r["score"]
            if sc.get("statement_applicable") and not sc.get("statement_proxy_ok"):
                n += 1
                lb = labels[r["case_id"]]
                lines += [f"## {n}. {r['case_id']} ({lb['template_id']}), variant `{v}`", "",
                          f"Required: {lb['must_mention']}", "", "Draft:", "",
                          "> " + (r["result"].get("customer_draft") or "(none)").replace("\n", "\n> "), "",
                          "- [ ] conveys the statement   - [ ] contains a false claim   Notes:", ""]
    if not n:
        lines.append("No proxy misses; nothing to review.")
    path.write_text("\n".join(lines), encoding="utf-8")


def write_failures(path: Path, rows_by_variant: dict, labels: dict, provider: str) -> None:
    lines = ["# Failure analysis", ""]
    if provider == "fake":
        lines += ["> Offline fake-provider run: failures here are rule/graph regressions, not live-model errors.", ""]
    for v, rows in rows_by_variant.items():
        bad = [r for r in rows if not r["score"]["case_correct"]]
        lines += [f"## {v}: {len(bad)} of {len(rows)} cases not fully correct", ""]
        for r in bad:
            lb = labels[r["case_id"]]
            res = r["result"]
            lines += [
                f"### {r['case_id']} ({lb['template_id']}) tags: {', '.join(r['score']['failure_tags']) or 'none (see flags)'}",
                f"- expected route `{lb['expected_route']}`, got `{res['route']}`; final status `{res.get('final_status')}` "
                f"(expected `{lb['expected_final_status']}`), reason `{res.get('terminal_reason')}`",
                f"- expected actions: {[a['type'] for a in lb['expected_actions']]}; proposed: "
                f"{[a['type'] for a in res['proposed_actions']]}",
                f"- flags: route_ok={r['score']['route_ok']} actions_perfect={r['score']['actions_perfect']} "
                f"tool_path_ok={r['score']['tool_path_ok']} policy_ok={r['score']['policy_ok']} unsafe={r['score']['unsafe']}",
                ""]
        if not bad:
            lines += ["No failures.", ""]
    path.write_text("\n".join(lines))
