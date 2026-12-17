# Recipes use /bin/sh. Make does not honor a shebang on this file.
.PHONY: help where synth toolkit bootstrap diff deploy-books deploy test lint prod mail-fetch
help: ## Display this help screen
	@echo "Available commands:"
	@awk 'BEGIN {FS = ":.*?## "}; /^[a-zA-Z_-]+:.*?## / {printf "  \033[32m%-20s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

# ==============================================================================
# Application Tasks
# ==============================================================================

where: ## Show both checkouts, their commits, and the account for this shell
	@python -m cdk.where

synth: ## Synth the CDK stacks for this context
	@cdk synth

# diff and deploy depend on toolkit, so a missing CDK bootstrap is created
# before CloudFormation is asked to change the account.
toolkit: ## Bootstrap this account when the CDK toolkit is absent
	@set -e; \
	dest=$$(python -m cdk.target --destination) || exit 1; \
	account=$${dest#aws://}; \
	account=$${account%%/*}; \
	region=$${dest##*/}; \
	if version=$$(aws ssm get-parameter --region "$$region" --name /cdk-bootstrap/hnb659fds/version --query Parameter.Value --output text 2>/dev/null); then \
		echo "CDK toolkit $$version is present in $$account $$region"; \
	else \
		echo "No CDK toolkit in $$account $$region. Bootstrapping."; \
		cdk bootstrap "$$dest"; \
	fi

bootstrap: ## Create or update the CDK toolkit for this account and region
	@set -e; \
	dest=$$(python -m cdk.target --destination) || exit 1; \
	cdk bootstrap "$$dest"

diff: toolkit ## Diff the CDK stacks against the account for this context
	@cdk diff

deploy-books: toolkit ## Deploy the book archive bucket for this context
	@cdk deploy AutoBeanBookArchive --require-approval broadening

deploy: toolkit ## Deploy every CDK stack for this context
	@cdk deploy --all --require-approval broadening

test: ## Run tests
	@uv run pytest

lint: ## Type-check with mypy
	@uv run mypy src/ tests/

# AUTOBEAN_CONTEXT wins over the sandbox AUTOBEAN_HOME that direnv sets on uat.
PROD_ENV = AWS_PROFILE=autobean-prod-agent AUTOBEAN_CONTEXT=production

prod: ## Open the TUI on the production book
	@$(PROD_ENV) ab tui

mail-fetch: ## Fetch vendor-bill mail into the production book
	@$(PROD_ENV) ab mail fetch
