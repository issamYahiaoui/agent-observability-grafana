# The Beacon collector: upstream contrib build plus Beacon's config and rules.
FROM otel/opentelemetry-collector-contrib:0.166.0
COPY config.yaml /etc/beacon/config.yaml
COPY backends.yaml /etc/beacon/backends.yaml
COPY rules/ /etc/beacon/rules/
# Part of the entrypoint, so that a `command` adds a config file instead of replacing these.
ENTRYPOINT ["/otelcol-contrib", \
     "--config=/etc/beacon/config.yaml", \
     "--config=/etc/beacon/rules/agento11y.yaml", \
     "--config=/etc/beacon/rules/claude-agent-sdk.yaml", \
     "--config=/etc/beacon/rules/claude-code-events.yaml", \
     "--config=/etc/beacon/rules/common.yaml", \
     "--config=/etc/beacon/rules/cost.yaml", \
     "--config=/etc/beacon/rules/evaluation.yaml", \
     "--config=/etc/beacon/rules/identity.yaml", \
     "--config=/etc/beacon/rules/metrics.yaml", \
     "--config=/etc/beacon/rules/openinference.yaml", \
     "--config=/etc/beacon/rules/privacy.yaml", \
     "--config=/etc/beacon/rules/pydantic-ai.yaml", \
     "--config=/etc/beacon/rules/vercel-ai.yaml", \
     "--config=/etc/beacon/rules/voice.yaml"]
CMD []
