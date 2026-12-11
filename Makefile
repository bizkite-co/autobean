#!/usr/bin/env bash
.PHONY: help synth diff deploy-books deploy test lint prod
help: ## Display this help screen
	@echo "Available commands:"
	@awk 'BEGIN {FS = ":.*?## "}; /^[a-zA-Z_-]+:.*?## / {printf "  \033[32m%-20s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

# ==============================================================================
# Application Tasks
# ==============================================================================

synth: ## Synth the CDK stacks for this context
	@cdk synth

diff: ## Diff the CDK stacks against the account for this context
	@python -m cdk.target
	@cdk diff

deploy-books: ## Deploy the book archive bucket for this context
	@python -m cdk.target
	@cdk deploy AutoBeanBookArchive --require-approval broadening

deploy: ## Deploy every CDK stack for this context
	@python -m cdk.target
	@cdk deploy --all --require-approval broadening

test: ## Run tests
	@uv run pytest

lint: ## Type-check with mypy
	@uv run mypy src/ tests/

prod: ## Open the TUI in the PROD environment
	@AUTOBEAN_CONTEXT=production ab tui  
