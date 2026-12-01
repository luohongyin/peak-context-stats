#!/usr/bin/env python3
"""Per-task peak context length statistics for SWE-bench agent runs.

Supports two output layouts (auto-detected per run directory):

* SWE-agent      -- <run>/[shard*/]<instance>/<instance>.debug.log
                    Each LLM call logs the server's usage as
                    ``usage=Usage(completion_tokens=X, prompt_tokens=Y, ...)``.
                    If an instance was retried, only the LAST attempt is used
                    (attempts are delimited by the "does not support function
                    calling" warning SWE-agent prints when an attempt starts).
* mini-swe-agent -- <run>/[shard*/]<instance>/<instance>.traj.json
                    Each assistant message carries the raw server response in
                    ``extra.response.usage``.

"Context length" of a call = the server-reported ``prompt_tokens`` (what the
inference server actually prefilled/attended over, chat template and tool
schema included; post-pruning when the server prunes context server-side).
A task's peak = max over its calls. Optionally ``--include-completion`` uses
prompt_tokens + completion_tokens instead.

Usage:
    peak_ctx.py RUN_DIR [RUN_DIR ...] [--labels a,b] [--csv out.csv] [--json out.json]
                [--include-completion] [--by-resolved] [--workers N]
"""

from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import re
import statistics as st
import sys
from concurrent.futures import ProcessPoolExecutor

USAGE_RE = re.compile(r"usage=Usage\(completion_tokens=(\d+), prompt_tokens=(\d+)")
ATTEMPT_MARK = "does not support function calling"


def _swe_agent_calls(path: str):
    s = open(path, errors="ignore").read()
    i = s.rfind(ATTEMPT_MARK)
    if i > 0:
        s = s[s.rfind("\n", 0, i) + 1 :]
    return [(int(p), int(c)) for c, p in USAGE_RE.findall(s)]


def _mini_calls(path: str):
    d = json.load(open(path))
    out = []
    for m in d.get("messages", []):
        if m.get("role") != "assistant":
            continue
        u = (m.get("extra") or {}).get("response", {}) or {}
        u = u.get("usage") if isinstance(u, dict) else None
        if u and u.get("prompt_tokens") is not None:
            out.append((int(u["prompt_tokens"]), int(u.get("completion_tokens") or 0)))
    return out


def _one(args):
    kind, path, inc = args
    try:
        calls = _swe_agent_calls(path) if kind == "swe-agent" else _mini_calls(path)
    except Exception as e:  # unreadable / partial file
        return None, f"{path}: {e}"
    if not calls:
        return None, None
    iid = os.path.basename(os.path.dirname(path))
    ctx = [p + c if inc else p for p, c in calls]
    return {
        "instance_id": iid,
        "peak": max(ctx),
        "n_calls": len(calls),
        "sum_prompt": sum(p for p, _ in calls),
        "sum_completion": sum(c for _, c in calls),
        "final": ctx[-1],
    }, None


def detect(run: str):
    pats = {
        "swe-agent": ["*/*.debug.log", "*/*/*.debug.log"],
        "mini-swe-agent": ["*/*.traj.json", "*/*/*.traj.json"],
    }
    for kind, ps in pats.items():
        files = [f for p in ps for f in glob.glob(os.path.join(run, p))]
        if files:
            return kind, sorted(files)
    return None, []


def resolved_ids(run: str):
    for name in ("eval_report.json", "eval_report_partial.json"):
        f = os.path.join(run, name)
        if os.path.exists(f):
            return set(json.load(open(f)).get("resolved_ids", []))
    return None


def pct(xs, q):
    return xs[min(len(xs) - 1, int(q * len(xs)))]


def summarize(rows):
    pk = sorted(r["peak"] for r in rows)
    if not pk:
        return {}
    return {
        "n": len(pk),
        "mean": st.mean(pk),
        "median": st.median(pk),
        "p90": pct(pk, 0.90),
        "p99": pct(pk, 0.99),
        "max": pk[-1],
        "calls_per_task": st.mean(r["n_calls"] for r in rows),
        "sum_prompt_M": sum(r["sum_prompt"] for r in rows) / 1e6,
        "sum_completion_M": sum(r["sum_completion"] for r in rows) / 1e6,
    }


def fmt(label, s):
    if not s:
        return f"{label:<40s}  (no data)"
    k = lambda v: f"{v / 1e3:.1f}k"
    return (
        f"{label:<40s} n={s['n']:<4d} mean={k(s['mean']):>7s} med={k(s['median']):>7s} "
        f"p90={k(s['p90']):>7s} p99={k(s['p99']):>7s} max={k(s['max']):>7s} "
        f"calls/task={s['calls_per_task']:.1f} prompt={s['sum_prompt_M']:.0f}M compl={s['sum_completion_M']:.1f}M"
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="+", help="run output directories")
    ap.add_argument("--labels", help="comma-separated labels (default: dir basename)")
    ap.add_argument("--include-completion", action="store_true", help="context = prompt + completion tokens")
    ap.add_argument("--by-resolved", action="store_true", help="also split by resolved/unresolved using eval_report.json in the run dir")
    ap.add_argument("--csv", help="write per-task rows (all runs) to this CSV")
    ap.add_argument("--json", help="write summaries + per-task rows to this JSON")
    ap.add_argument("--workers", type=int, default=min(32, os.cpu_count() or 4))
    a = ap.parse_args()

    labels = a.labels.split(",") if a.labels else [os.path.basename(os.path.normpath(r)) for r in a.runs]
    if len(labels) != len(a.runs):
        sys.exit("--labels must have one entry per run")

    out, all_rows = {}, []
    with ProcessPoolExecutor(a.workers) as ex:
        for label, run in zip(labels, a.runs):
            kind, files = detect(run)
            if not kind:
                print(f"{label:<40s}  no SWE-agent *.debug.log or mini-swe-agent *.traj.json found under {run}", file=sys.stderr)
                continue
            rows, errs = [], []
            for r, e in ex.map(_one, [(kind, f, a.include_completion) for f in files], chunksize=8):
                if r:
                    rows.append(r)
                if e:
                    errs.append(e)
            no_usage = len(files) - len(rows) - len(errs)
            s = summarize(rows)
            print(fmt(f"{label} [{kind}]", s))
            if errs or no_usage:
                print(f"    skipped: {len(errs)} unreadable, {no_usage} without usage records")
            entry = {"run": run, "kind": kind, "summary": s}
            if a.by_resolved:
                res = resolved_ids(run)
                if res is None:
                    print("    (no eval_report.json; --by-resolved skipped)")
                else:
                    # unresolved = every task with usage data that is not resolved
                    # (failed tests, eval errors, empty/unapplicable patches)
                    for name, keep in (("resolved", True), ("unresolved", False)):
                        ss = summarize([r for r in rows if (r["instance_id"] in res) == keep])
                        entry[name] = ss
                        print("    " + fmt(name, ss))
            out[label] = entry
            for r in rows:
                all_rows.append({"run": label, **r})

    if a.csv:
        with open(a.csv, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["run", "instance_id", "peak", "final", "n_calls", "sum_prompt", "sum_completion"])
            w.writeheader()
            w.writerows(all_rows)
    if a.json:
        json.dump({"runs": out, "tasks": all_rows}, open(a.json, "w"), indent=1)


if __name__ == "__main__":
    main()
