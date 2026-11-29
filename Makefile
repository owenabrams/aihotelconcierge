# Safari Onboarding Agent — Makefile
# Mirrors the agents-cli project structure commands

.PHONY: install dev test test-unit test-integration eval lint deploy build-frontend db-upgrade db-current db-check

# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------

install:
	@echo "Installing dependencies with uv..."
	uv sync
	@echo "Done. Run 'make dev' to start the local server."

# ---------------------------------------------------------------------------
# Local development
# ---------------------------------------------------------------------------

dev:
	@echo "Starting FastAPI server at http://127.0.0.1:8000"
	uv run uvicorn app.fast_api_app:app --host 127.0.0.1 --port 8000 --reload

playground:
	@echo "Starting ADK interactive playground..."
	agents-cli playground

# ---------------------------------------------------------------------------
# Frontend
# ---------------------------------------------------------------------------

build-frontend:
	@echo "Building client portal..."
	cd frontend/client-portal && npm install && npm run build
	@echo "Building ops portal..."
	cd frontend/ops-portal && npm install && npm run build
	@echo "Building admin portal..."
	cd frontend/admin-portal && npm install && npm run build
	@echo "All three portals built into app/static/"

# ---------------------------------------------------------------------------
# Database migrations
# ---------------------------------------------------------------------------

db-upgrade:
	.venv/bin/python -m alembic upgrade head

db-current:
	.venv/bin/python -m alembic current

db-check:
	.venv/bin/python -m alembic check

# ---------------------------------------------------------------------------
# Testing
# ---------------------------------------------------------------------------

test: test-unit test-integration

test-unit:
	uv run pytest tests/unit -v --tb=short

test-integration:
	uv run pytest tests/integration -v --tb=short

# ---------------------------------------------------------------------------
# Evaluation (golden sets — mirrors new-hire-onboarding eval pattern)
# ---------------------------------------------------------------------------

eval:
	@echo "Running safari journey eval set..."
	agents-cli eval ./app \
		tests/eval/evalsets/safari_journey_eval.json \
		--config_file_path tests/eval/eval_config.json

eval-idle:
	@echo "Running idle-time delay eval set..."
	agents-cli eval ./app \
		tests/eval/evalsets/idle_time_delay_eval.json \
		--config_file_path tests/eval/eval_config.json

# Direct venv runner (bypasses system package conflicts)
eval-direct:
	.venv/bin/adk eval ./app \
		tests/eval/evalsets/safari_journey_eval.json \
		--config_file_path tests/eval/eval_config.json

# ---------------------------------------------------------------------------
# Code quality
# ---------------------------------------------------------------------------

lint:
	uv run ruff check app/ tests/
	uv run mypy app/ --ignore-missing-imports

format:
	uv run ruff format app/ tests/

# ---------------------------------------------------------------------------
# Deployment
# ---------------------------------------------------------------------------

# Deploy to Agent Runtime (Vertex AI Agent Engine)
deploy:
	@echo "Deploying to Agent Runtime via agents-cli..."
	agents-cli deploy

# Enhance project with CI/CD scaffolding
scaffold-cicd:
	agents-cli scaffold enhance

# Setup GCP project (run once) — see deployment/setup_gcp.sh for the fuller,
# idempotent version (also creates service accounts, secrets, Cloud SQL).
gcp-setup:
	gcloud config set project $(GOOGLE_CLOUD_PROJECT)
	gcloud auth application-default login
	gcloud services enable \
		aiplatform.googleapis.com \
		run.googleapis.com \
		cloudbuild.googleapis.com \
		secretmanager.googleapis.com \
		sqladmin.googleapis.com \
		identitytoolkit.googleapis.com \
		mapstools.googleapis.com \
		cloudtrace.googleapis.com \
		logging.googleapis.com
	@echo "GCP APIs enabled."
