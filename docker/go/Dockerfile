# Build explicitly in a trusted environment. Test runs NEVER download modules.
# For production, replace base tags with verified image digests.
FROM golang:1.25.5-bookworm AS toolchain
FROM python:3.12.11-slim-bookworm
COPY --from=toolchain /usr/local/go /usr/local/go
ENV PATH=/usr/local/go/bin:${PATH}
ENV GOPROXY=off GOSUMDB=off GOTOOLCHAIN=local GOTMPDIR=/build GOCACHE=/build/go-cache
