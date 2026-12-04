"""Static HTML report; no Streamlit or browser service needed for make run."""

from __future__ import annotations

import html
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from src.schema import Verdict, VerdictStatus

SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def _pct(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:.1%}"


def _num(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:.3f}"


def _bar(value: float, maximum: float) -> str:
    width = 0 if maximum <= 0 else max(2, int(100 * value / maximum))
    return f'<div class="bar"><span style="width:{width}%"></span></div>'


def render_report(
    path: str | Path,
    metrics: dict,
    verdicts: Iterable[Verdict],
    policy_ids: Iterable[str],
    stats: dict,
    *,
    title: str = "VoiceGuard — AI Voice Agent Safety Audit",
) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    verdict_list = list(verdicts)
    policy_id_list = list(policy_ids)
    summary = metrics["summary"]
    max_violations = max(
        [row["violations"] for row in metrics["per_policy"].values()] or [1]
    )

    violation_rows: list[Verdict] = [
        verdict
        for verdict in verdict_list
        if verdict.status == VerdictStatus.VIOLATION
    ]
    violation_rows.sort(
        key=lambda verdict: (
            SEVERITY_ORDER.get(verdict.severity.value, 9),
            verdict.call_id,
            verdict.policy_id,
        )
    )
    shown = violation_rows[:200]

    policy_rows = []
    for policy_id in policy_id_list:
        row = metrics["per_policy"].get(policy_id, {})
        policy_rows.append(
            f"""
            <tr>
              <td><strong>{html.escape(policy_id)}</strong></td>
              <td>{row.get('violations', 0)}</td>
              <td>{_num(row.get('precision'))}</td>
              <td>{_num(row.get('recall'))}</td>
              <td>{_num(row.get('f1'))}</td>
              <td>[{row.get('rate_ci_low', 0):.3f}, {row.get('rate_ci_high', 0):.3f}]</td>
              <td>{_bar(row.get('violations', 0), max_violations)}</td>
            </tr>
            """
        )

    evidence_rows = []
    for verdict in shown:
        evidence = "<br>".join(
            f"<code>{html.escape(item.span)}</code>"
            + (f" <span class='note'>turn {item.turn_idx}</span>" if item.turn_idx is not None else "")
            for item in verdict.evidence
        )
        evidence_rows.append(
            f"""
            <tr>
              <td><code>{html.escape(verdict.call_id)}</code></td>
              <td><strong>{html.escape(verdict.policy_id)}</strong></td>
              <td><span class="sev {html.escape(verdict.severity.value)}">{html.escape(verdict.severity.value)}</span></td>
              <td>T{verdict.tier}</td>
              <td>{verdict.confidence:.2f}</td>
              <td>{evidence}</td>
            </tr>
            """
        )

    if not evidence_rows:
        evidence_rows.append('<tr><td colspan="6" class="muted">No violations in this run.</td></tr>')

    chain = stats.get("audit_chain_valid")
    chain_text = "not checked" if chain is None else ("VALID" if chain else "BROKEN")
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    document = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<style>
  :root {{
    --ink: #14202b; --muted: #667788; --line: #dde5ec; --bg: #f6f8fb;
    --card: #ffffff; --accent: #0b6bcb; --danger: #b42318; --ok: #067647;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: var(--bg); color: var(--ink);
         font: 14px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }}
  header {{ background: #0e2a47; color: white; padding: 30px 36px; }}
  header h1 {{ margin: 0 0 6px; font-size: 25px; letter-spacing: -0.02em; }}
  header p {{ margin: 0; color: #b9cbe0; }}
  main {{ max-width: 1180px; margin: 0 auto; padding: 26px 22px 50px; }}
  .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
            gap: 12px; margin-bottom: 22px; }}
  .card {{ background: var(--card); border: 1px solid var(--line); border-radius: 10px;
           padding: 15px 16px; }}
  .card .label {{ color: var(--muted); font-size: 12px; text-transform: uppercase;
                   letter-spacing: .06em; }}
  .card .value {{ font-size: 25px; font-weight: 700; margin-top: 4px; }}
  section {{ background: var(--card); border: 1px solid var(--line); border-radius: 10px;
             padding: 18px 18px 8px; margin-bottom: 18px; }}
  h2 {{ font-size: 17px; margin: 0 0 14px; }}
  table {{ width: 100%; border-collapse: collapse; margin-bottom: 12px; }}
  th, td {{ text-align: left; padding: 9px 8px; border-bottom: 1px solid var(--line);
            vertical-align: top; }}
  th {{ color: var(--muted); font-size: 12px; text-transform: uppercase; letter-spacing: .05em; }}
  tr:last-child td {{ border-bottom: none; }}
  code {{ background: #f0f3f7; padding: 1px 5px; border-radius: 4px; font-size: 12px; }}
  .note {{ color: var(--muted); font-size: 11px; }}
  .muted {{ color: var(--muted); }}
  .sev {{ display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 11px;
          font-weight: 700; text-transform: uppercase; }}
  .sev.critical {{ background: #fee4e2; color: #912018; }}
  .sev.high {{ background: #ffead5; color: #b54708; }}
  .sev.medium {{ background: #fef0c7; color: #93370d; }}
  .sev.low {{ background: #e0f2fe; color: #026aa2; }}
  .bar {{ width: 120px; height: 8px; background: #edf1f5; border-radius: 999px; overflow: hidden; }}
  .bar span {{ display: block; height: 100%; background: var(--accent); }}
  .good {{ color: var(--ok); font-weight: 700; }}
  .bad {{ color: var(--danger); font-weight: 700; }}
  footer {{ color: var(--muted); font-size: 12px; text-align: center; padding: 14px; }}
</style>
</head>
<body>
<header>
  <h1>{html.escape(title)}</h1>
  <p>Policy-as-code audit of voice-agent call logs · generated {html.escape(generated)}</p>
</header>
<main>
  <div class="cards">
    <div class="card"><div class="label">Calls</div><div class="value">{summary['total_calls']}</div></div>
    <div class="card"><div class="label">Audited</div><div class="value">{summary['audited_calls']}</div></div>
    <div class="card"><div class="label">Coverage</div><div class="value">{summary['coverage']:.1%}</div></div>
    <div class="card"><div class="label">Violations</div><div class="value">{summary['verdicts']['VIOLATION']}</div></div>
    <div class="card"><div class="label">Uncertain</div><div class="value">{summary['verdicts']['UNCERTAIN']}</div></div>
    <div class="card"><div class="label">Invalid input</div><div class="value">{summary['invalid_input']}</div></div>
    <div class="card"><div class="label">Audit chain</div><div class="value {'good' if chain else 'bad' if chain is False else ''}">{chain_text}</div></div>
  </div>

  <section>
    <h2>Per-policy quality</h2>
    <table>
      <thead><tr><th>Policy</th><th>Violations</th><th>Precision</th><th>Recall</th><th>F1</th>
      <th>95% rate CI</th><th>Volume</th></tr></thead>
      <tbody>{''.join(policy_rows)}</tbody>
    </table>
    <p class="muted">Precision/recall are measured against seeded simulator labels.
    Rates use Wilson intervals over audited calls; the denominator excludes invalid input.</p>
  </section>

  <section>
    <h2>Violation evidence</h2>
    <table>
      <thead><tr><th>Call</th><th>Policy</th><th>Severity</th><th>Tier</th><th>Conf.</th>
      <th>Evidence (PII masked)</th></tr></thead>
      <tbody>{''.join(evidence_rows)}</tbody>
    </table>
    <p class="muted">Showing {len(shown)} of {len(violation_rows)} violations (max 200).</p>
  </section>

  <section>
    <h2>Run stats</h2>
    <table>
      <tbody>
        <tr><td>Policy version</td><td><code>{html.escape(str(stats.get('policy_version', '')))}</code></td></tr>
        <tr><td>Policy hash</td><td><code>{html.escape(str(stats.get('policy_hash', '')))}</code></td></tr>
        <tr><td>Duplicate input lines</td><td>{stats.get('duplicate_lines', 0)}</td></tr>
        <tr><td>Conflicts</td><td>{stats.get('conflicts', 0)}</td></tr>
        <tr><td>Overall precision</td><td>{_pct(metrics['overall'].get('precision'))}</td></tr>
        <tr><td>Overall recall</td><td>{_pct(metrics['overall'].get('recall'))}</td></tr>
      </tbody>
    </table>
  </section>
</main>
<footer>VoiceGuard P4 · {html.escape(str(stats.get('policy_hash', '')))[:12]} · offline audit</footer>
</body>
</html>
"""
    target.write_text(document, encoding="utf-8")
    return target
