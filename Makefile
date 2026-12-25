# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0

PYTHON ?= python3.12
IMAGE ?= ghcr.io/nereidai/nereidpilot
VERSION ?= $(shell git describe --tags --exact-match 2>/dev/null | sed 's/^v//' || echo 0.0.0-dev)

.PHONY: install test lint typecheck build run migrate db-up

DATABASE_URL ?= postgresql://nereidpilot:nereidpilot@localhost:5432/nereidpilot

db-up:
	docker compose -f docker-compose.dev.yml up -d postgres

migrate:
	DATABASE_URL=$(DATABASE_URL) $(PYTHON) -m nereidpilot.migrate up

install:
	$(PYTHON) -m pip install -e ".[dev]"

test: lint typecheck
	$(PYTHON) -m pytest -q

lint:
	$(PYTHON) -m ruff check nereidpilot tests

typecheck:
	$(PYTHON) -m mypy

build:
	docker build -t $(IMAGE):$(VERSION) .

run:
	$(PYTHON) -m uvicorn nereidpilot.app:app --reload --port 8000
