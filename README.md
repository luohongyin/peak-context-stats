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

## Sample results

Peak context per task on SWE-bench Verified (500 tasks), baseline vs. Subconscious, measured with this tool. All runs use FP8 weights served with SGLang; the baseline and Subconscious runs in each pair use the same model, chat template, and agent configuration.

**Qwen3.6-27B, SWE-agent**: mean peak -27%, p90 -32%, max -36%

```
baseline [swe-agent]                     n=500  mean=  60.8k med=  56.9k p90=  94.7k p99= 143.6k max= 191.1k calls/task=81.9 prompt=1662M compl=9.9M
subconscious [swe-agent]                 n=500  mean=  44.5k med=  41.3k p90=  64.0k p99= 102.7k max= 121.8k calls/task=90.0 prompt=1451M compl=10.8M
```

**Qwen3.8-27B, SWE-agent**: mean peak -13%, p90 -19%, p99 -22%

```
baseline [swe-agent]                     n=500  mean=  66.4k med=  57.4k p90= 115.0k p99= 184.7k max= 260.4k calls/task=66.4 prompt=1422M compl=19.9M
subconscious [swe-agent]                 n=500  mean=  57.5k med=  51.7k p90=  93.2k p99= 143.2k max= 221.3k calls/task=70.8 prompt=1404M compl=21.5M
```

**Qwen3.8-27B, mini-swe-agent**: mean peak -10%, p99 -30%, max -43%

```
baseline [mini-swe-agent]                n=500  mean=  51.7k med=  44.5k p90=  89.7k p99= 171.6k max= 236.1k calls/task=46.5 prompt=940M compl=15.7M
subconscious [mini-swe-agent]            n=500  mean=  46.4k med=  43.1k p90=  81.4k p99= 120.2k max= 134.3k calls/task=48.1 prompt=886M compl=16.3M
```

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
