# Fixtures

Responses captured from the compose stack (Grafana 13.3.1, its Tempo and Loki) and used by the unit tests.

| File | Request |
|---|---|
| `search.json` | Tempo search with the fields in `src/domain/spans.ts`: the conversation sent by `tests/seed.ts`, then one run per SDK of the sample data |
| `traces.json` | Whole traces: the two runs of that conversation, then Claude Agent SDK (failed tool), Google ADK, OpenAI Agents, Vercel AI, LangGraph and Pydantic AI |
| `lines.json` | Loki lines of that conversation |
