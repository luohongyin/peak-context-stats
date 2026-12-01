# peak-context-stats

Per-task **peak context length** statistics for SWE-bench evaluation runs: for each task, the longest single input the inference server processed. Supports both SWE-agent and mini-swe-agent output layouts (auto-detected).

## Usage

```bash
python3 peak_ctx.py RUN_DIR [RUN_DIR ...] \
    [--labels a,b,...] [--by-resolved] [--include-completion] \
    [--csv per_task.csv] [--json out.json] [--workers 32]
```

You can pass any number of run directories; each one is summarized separately, so runs can be compared side by side. `--labels` gives each run a short name in the output, as a comma-separated list in the same order as the run directories (one label per run). Without `--labels`, each run is labeled by its directory name.

Example: comparing a baseline run with a Subconscious run on SWE-agent:

```bash
python3 peak_ctx.py \
  path/to/SWE-agent/trajectories/<baseline_run> \
  path/to/SWE-agent/trajectories/<subconscious_run> \
  --labels baseline,subconscious --by-resolved
```

Example: the same comparison on mini-swe-agent:

```bash
python3 peak_ctx.py \
  path/to/mini-swe-agent/outputs/<baseline_run> \
  path/to/mini-swe-agent/outputs/<subconscious_run> \
  --labels baseline,subconscious --by-resolved
```

Output: one line per run with the number of tasks, mean / median / p90 / p99 / max of the per-task peak, calls per task, and the total server-side prompt / completion tokens.

## Methodology

| | SWE-agent | mini-swe-agent |
|---|---|---|
| Source | `usage=Usage(completion_tokens=X, prompt_tokens=Y)` lines for each call in `<inst>/<inst>.debug.log` | `extra.response.usage` of each assistant message in `<inst>/<inst>.traj.json` |
| Retries | Only the last attempt is counted (attempts are delimited by the "does not support function calling" warning) | No retries |

- The context of a call is the server-reported `prompt_tokens`, which includes the chat template and the tools schema. If the inference server prunes context server-side, this is the post-pruning length. With `--include-completion`, prompt + completion tokens are used instead.
- A task's peak is the maximum context over all of its calls; the reported statistics are taken over the per-task peaks.
- The agent-side `tokens_sent` is not used: it is a tiktoken estimate that excludes the tools schema and undercounts by roughly 12%.
- `--by-resolved` reads `resolved_ids` from `eval_report.json` (or `eval_report_partial.json`) in the run directory and splits tasks into resolved / unresolved (everything else, including failed tests, evaluation errors, and empty patches).
- Tasks with no usage records at all (e.g. ones that exited on a format error before any successful call) are skipped, and the number skipped is reported.
