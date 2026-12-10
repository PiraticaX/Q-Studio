# Q-Studio by QIRIS — developer tasks. Run `source scripts/dev-env.sh` first (loads .env, PYTHONPATH).
SHELL := /bin/bash
PY    ?= python3
WEB   := apps/web
ENV   ?= dev
TEST_ADMIN_DATABASE_URL ?= postgresql://postgres:postgres@127.0.0.1:5432/postgres

.PHONY: help bootstrap-db migrate migrate-status migrate-verify seed api worker web web-watch typecheck \
        test test-unit test-integration e2e docker-build compose-up compose-down tf-fmt tf-plan clean

help:
	@grep -E '^[a-z-]+:' Makefile | cut -d: -f1 | tr '\n' ' '; echo

.PHONY: dev
dev:
	bash scripts/start-local.sh

bootstrap-db:            ## create roles + database (needs OWNER_PW/APP_PW/WORKER_PW and a superuser psql)
	psql "$${ADMIN_DATABASE_URL:-$(TEST_ADMIN_DATABASE_URL)}" -v ON_ERROR_STOP=1 \
	  -v owner_pw="$$OWNER_PW" -v app_pw="$$APP_PW" -v worker_pw="$$WORKER_PW" \
	  -f database/bootstrap/create_roles_and_database.sql

migrate:
	cd apps/api && $(PY) -m qstudio_api.db.migrate up
migrate-status:
	cd apps/api && $(PY) -m qstudio_api.db.migrate status
migrate-verify:
	cd apps/api && $(PY) -m qstudio_api.db.migrate verify

seed:                    ## demo data via the API (needs QSTUDIO_DEMO_PASSWORD, API + worker running)
	$(PY) database/seeds/seed_demo.py

api:
	cd apps/api && $(PY) -m uvicorn qstudio_api.app:app --host 127.0.0.1 --port 8000 --proxy-headers
worker:
	cd apps/worker && $(PY) -m qstudio_worker.main

web:
	cd $(WEB) && node ../../scripts/gen_tokens.mjs && node build.mjs
web-watch:
	cd $(WEB) && node ../../scripts/gen_tokens.mjs && node build.mjs --watch
typecheck:
	cd $(WEB) && npx tsc --noEmit -p .

test: test-unit
test-unit:
	$(PY) -m pytest tests/quantum tests/worker -q
test-integration:
	TEST_ADMIN_DATABASE_URL=$(TEST_ADMIN_DATABASE_URL) $(PY) -m pytest tests/api -q
e2e: web
	TEST_ADMIN_DATABASE_URL=$(TEST_ADMIN_DATABASE_URL) $(PY) -m pytest tests/e2e -q
test-all: web
	TEST_ADMIN_DATABASE_URL=$(TEST_ADMIN_DATABASE_URL) $(PY) -m pytest tests -q

docker-build:
	docker build -f infrastructure/docker/api.Dockerfile -t qstudio-api:local .
	docker build -f infrastructure/docker/worker.Dockerfile -t qstudio-worker:local .
	docker build -f infrastructure/docker/web.Dockerfile -t qstudio-web:local .
compose-up:
	docker compose up --build -d
compose-down:
	docker compose down

tf-fmt:
	terraform -chdir=infrastructure/terraform fmt -recursive
tf-plan:                 ## make tf-plan ENV=staging IMAGE_TAG=<sha>
	terraform -chdir=infrastructure/terraform/envs/$(ENV) init -backend-config=backend.hcl
	terraform -chdir=infrastructure/terraform/envs/$(ENV) plan -var-file=terraform.tfvars -var="image_tag=$(IMAGE_TAG)" -out=tfplan

clean:
	rm -rf $(WEB)/dist test-results .pytest_cache
