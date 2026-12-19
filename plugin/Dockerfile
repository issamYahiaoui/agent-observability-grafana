# Grafana with the Beacon app built in, so that `docker compose up` works without Node on the host.
FROM node:24-slim AS build
WORKDIR /plugin
RUN corepack enable
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml .npmrc ./
RUN pnpm install --frozen-lockfile
COPY . .
RUN pnpm build

FROM grafana/otel-lgtm:0.41.2
COPY --from=build /plugin/dist /data/grafana/plugins/issamyahiaoui-beacon-app
