.PHONY: install lint typecheck test eval-offline eval-live tf-validate adk-web deploy-cloud-run deploy-agent-engine

UV ?= uv
TERRAFORM ?= terraform

install:
	$(UV) sync

lint:
	$(UV) run ruff check orderguard tests

typecheck:
	$(UV) run mypy orderguard

test:
	$(UV) run pytest -v

eval-offline:
	$(UV) run pytest -v tests/evals/test_agent_evaluation.py

eval-live:
	$(UV) run adk eval orderguard evals/golden_dataset.evalset.json --config_file_path=evals/test_config.json --print_detailed_results

tf-validate:
	$(TERRAFORM) -chdir=terraform fmt -check -recursive
	$(TERRAFORM) -chdir=terraform init -backend=false -input=false
	$(TERRAFORM) -chdir=terraform validate

adk-web:
	$(UV) run adk web .

deploy-cloud-run:
	$(UV) run adk deploy cloud_run \
		--project=$${GCP_PROJECT_ID:?Set GCP_PROJECT_ID} \
		--region=$${GCP_LOCATION:-us-central1} \
		--service_name=orderguard-agent \
		--app_name=orderguard \
		orderguard

deploy-agent-engine:
	$(UV) run adk deploy agent_engine \
		--project=$${GCP_PROJECT_ID:?Set GCP_PROJECT_ID} \
		--region=$${GCP_LOCATION:-us-central1} \
		--display_name="OrderGuard Support Operations Agent" \
		orderguard
