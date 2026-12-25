# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
FROM python:3.12-slim

ARG VERSION=0.0.0-dev
ENV PILOT_VERSION=${VERSION}

WORKDIR /app
COPY pyproject.toml ./
COPY nereidpilot ./nereidpilot
COPY contracts ./contracts
RUN pip install --no-cache-dir .

EXPOSE 8000
CMD ["uvicorn", "nereidpilot.app:app", "--host", "0.0.0.0", "--port", "8000"]
