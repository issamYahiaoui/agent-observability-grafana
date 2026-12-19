# Score runs with your own model

`beacon serve` can ask a model of your choice about a sample of finished runs. It works with any
endpoint that speaks OpenAI's `/chat/completions` with structured output: a provider, a gateway, or a
model on your own machine.

**The messages of every scored run are sent to that model**: the user's question, the tool calls with
their arguments and results, and the answer. Secrets in common shapes are masked first, as in
[exported tests](findings.md#turn-a-failed-run-into-a-test), but no list of patterns catches everything.

It is off until you set a rate, and it needs message capture: with `BEACON_CAPTURE_CONTENT=false`
nothing is scored.

```sh
BEACON_CAPTURE_CONTENT=true
BEACON_SCORE_RATE=0.05                         # 5% of finished runs
BEACON_SCORE_BASE_URL=https://your-endpoint/v1
BEACON_SCORE_MODEL=your-model
BEACON_SCORE_API_KEY=...                       # leave it out for a local model
BEACON_SCORE_DAILY_TOKENS=200000               # the default
```

## What is scored

| Score | Question | Asked when |
|---|---|---|
| `answers_question` | Does the answer give the user what they asked for? | the run has a question and an answer |
| `supported_by_tools` | Is every fact in the answer supported by a tool result? | the run called tools, and every argument and result was captured and is short enough to send whole |

The model answers yes or no with a reason. Beacon turns that into 1 or 0. An answer in any other form
is dropped, so text inside a conversation can at worst make one answer wrong. Treat a score as a hint
about where to look: the model can be mistaken, or be talked into a yes.

Scores are sent as `gen_ai.evaluation.result` events with the model's name in
`beacon.evaluation.model`. The conversation page shows them with the reason, and the evaluation
dashboard charts them.

## The budget

`BEACON_SCORE_DAILY_TOKENS` counts input and output per UTC day. Before each call Beacon books the
most it can cost, one token for each byte of the request plus 2,000 for the answer, and corrects that to what the
endpoint reports afterwards. A call that does not fit is not made, and the run stays unscored.

- The book is kept in Loki under `{service_name="beacon-score-budget"}`, so it survives a restart. If
  Loki cannot be read, nothing is scored.
- An endpoint that does not report its usage is charged the most each time.
- An endpoint that ignores `max_completion_tokens` can go over by one answer.
- Two copies of `beacon serve` that call at the same moment can go over by one call.
