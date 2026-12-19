# Replay an exported test without a provider

An exported test checks a recorded run. To check your agent's code as well, the agent has to run again,
and that needs its model. If the run went through [Tape](https://github.com/issamYahiaoui/llm-replay-proxy),
the model's answers are on disk, and the agent runs again with no key, no cost and no network.

This is optional. A run that did not go through Tape is exported the same way; its tapes cannot be made
from the trace afterwards, because a trace holds neither the exact request nor the exact response.

## In your agent

Two lines, both in [`agent.py`](agent.py):

- send the header `X-Tape-Scope: <scope>` with each model call, so that Tape keeps the run's calls together;
- set the attribute `beacon.tape.scope` to the same scope on the run's `invoke_agent` span, or on any
  other span of the trace.

The conversation page then shows the scope, and `beacon export-test` writes it into the test.

## Try it

Beacon runs with `BEACON_CAPTURE_CONTENT=true`, and you are in this folder.

```sh
python fake_provider.py &                                         # or use a real one, with its key
tape serve --mode record --upstream http://127.0.0.1:8788 &
python agent.py                                                   # prints the trace id
beacon export-test <trace id> --tapes tapes
```

The agent asked for the same order three times, because its tool cannot read the order id. Now stop both
servers, and run the agent on its tapes alone:

```sh
tape serve --mode replay &
python agent.py --out order_agent_<trace id>.json                 # the file export-test wrote
pytest                                                            # fails, for the same reason
```

Fix `lookup_order` and the agent sends the model something new, the tool's result, which is on no tape.
Record only that call, once, with `--mode record-missing --upstream …`. From then on the test passes, and
it does so offline.
