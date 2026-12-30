# Build explicitly in a trusted environment. Test runs NEVER download packages.
# For production, replace base tags with verified image digests.
FROM node:22.16.0-bookworm-slim AS toolchain
RUN npm install --prefix /opt/catch --ignore-scripts --no-audit --no-fund \
    vitest@3.2.4 jest@30.0.5

FROM python:3.12.11-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=toolchain /usr/local/bin/node /usr/local/bin/node
COPY --from=toolchain /opt/catch /opt/catch
ENV NODE_PATH=/opt/catch/node_modules
# Python is present for the existing CATCH snapshot initialization/preparation.
# The test container still runs as nonroot, offline and with a readonly workspace.
