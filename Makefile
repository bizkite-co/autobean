#!/usr/bin/env bash
.PHONY: help
help: ## Display this help screen
	@echo "Available commands:"
	@awk 'BEGIN {FS = ":.*?## "}; /^[a-zA-Z_-]+:.*?## / {printf "  \033[32m%-20s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

# ==============================================================================
# Application Tasks
# ==============================================================================

synth: ## Synth the CDK
	@cdk synth

test: ## Run tests
	@uv run pytest

lint: ## Type-check with mypy
	@uv run mypy src/ tests/

prod: ## Open the TUI in the PROD environment
	@AUTOBEAN_CONTEXT=production ab tui  
