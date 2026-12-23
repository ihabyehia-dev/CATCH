# Build only from an already available, approved local base image.
FROM python:3.12-slim

# No runtime package downloads; installation occurs only when building the image.
RUN python -m pip install --no-cache-dir 'pytest==9.2.0' 'coverage==7.10.7'

# Execution runs with a read-only filesystem and read-only project snapshot.
ENV PYTHONDONTWRITEBYTECODE=1
