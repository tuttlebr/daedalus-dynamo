SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c

CHART ?= charts/dynamo-model
VALUES_DIR ?= values
MODEL_CONFIGS = $(shell python3 scripts/model_values.py list "$(VALUES_DIR)")
MODEL_ACTIONS := check-model check-recipe build push image lint render template dry-run upgrade install deploy uninstall delete status history gateway gateway-route gateway-route-apply gateway-unroute planner-compat
REQUESTED_ACTION := $(firstword $(MAKECMDGOALS))

ifneq ($(filter $(REQUESTED_ACTION),$(MODEL_ACTIONS)),)
ifneq ($(filter command line,$(origin MODEL) $(origin MODEL_VALUES)),)
$(error MODEL and MODEL_VALUES are no longer supported; use: make $(REQUESTED_ACTION) <model-config.yaml>)
endif
ifneq ($(words $(MAKECMDGOALS)),2)
$(error Usage: make $(REQUESTED_ACTION) <model-config.yaml>)
endif
override MODEL_CONFIG := $(word 2,$(MAKECMDGOALS))
ifeq ($(filter %.yaml %.yml,$(MODEL_CONFIG)),)
$(error Model config must end in .yaml or .yml: $(MODEL_CONFIG))
endif
ifeq ($(wildcard $(MODEL_CONFIG)),)
$(error Model config does not exist: $(MODEL_CONFIG))
endif
override MODEL_STEM := $(basename $(notdir $(MODEL_CONFIG)))
ifeq ($(strip $(MODEL_STEM)),)
$(error Could not derive a release name from model config: $(MODEL_CONFIG))
endif
.PHONY: $(MODEL_CONFIG)
$(MODEL_CONFIG):
	@:
else
override MODEL_CONFIG :=
override MODEL_STEM :=
endif

# Layered recipes resolve before metadata extraction and Helm invocation.
MODEL_VALUES_FILE := $(if $(MODEL_CONFIG),$(shell python3 scripts/model_values.py path "$(MODEL_CONFIG)"),)
ifneq ($(strip $(MODEL_CONFIG)),)
ifeq ($(strip $(MODEL_VALUES_FILE)),)
$(error Could not resolve values: $(MODEL_CONFIG))
endif
endif
RECIPE_RELEASE := $(if $(MODEL_CONFIG),$(shell python3 scripts/model_values.py get "$(MODEL_CONFIG)" recipe.release),)
MODEL_RUNTIME_CONFIGMAP := $(if $(RECIPE_RELEASE),$(shell python3 scripts/model_values.py get "$(MODEL_CONFIG)" modelexpress.runtimeConfigMap),)
RECIPE_BUILD_REQUIRED := $(if $(RECIPE_RELEASE),$(shell python3 scripts/model_values.py get "$(MODEL_CONFIG)" recipe.buildRequired),)
RECIPE_GATEWAY := $(if $(RECIPE_RELEASE),$(shell python3 scripts/model_values.py get "$(MODEL_CONFIG)" recipe.gateway),)
RELEASE ?= $(if $(RECIPE_RELEASE),$(RECIPE_RELEASE),$(MODEL_STEM))

NAMESPACE ?= daedalus-dynamo
APP_LABEL_VALUE ?= daedalus-dynamo-demo
HF_TOKEN_SECRET ?= hf-token-secret
GATEWAY_NAME ?= inference-gateway
GATEWAY ?= $(if $(RECIPE_GATEWAY),$(RECIPE_GATEWAY),1)
INSTALL_GATEWAY ?= 0
GATEWAY_REQUEST_TIMEOUT ?= 300s
GATEWAY_PORT ?= 32360
GATEWAY_NODE_PORT ?= 32360
# The shared LAN endpoint is a deployment contract, not a per-model option.
ifneq ($(GATEWAY_PORT):$(GATEWAY_NODE_PORT),32360:32360)
$(error The inference gateway Service port and NodePort must both remain 32360)
endif
GATEWAY_INTERNAL_PORT ?= 8000
AGENTGATEWAY_VERSION ?= v1.6.0
AGENTGATEWAY_IMAGE ?= cr.agentgateway.dev/agentgateway:$(AGENTGATEWAY_VERSION)
GATEWAY_DOCKERFILE ?= Dockerfile.agentgateway
GATEWAY_IMAGE ?= daedalus.ddns.me:5050/btuttle/daedalus-agentgateway:$(AGENTGATEWAY_VERSION)
GATEWAY_IMAGE_REGISTRY := $(shell printf '%s\n' '$(GATEWAY_IMAGE)' | sed 's|/.*||')
GATEWAY_IMAGE_REPOSITORY := $(shell printf '%s\n' '$(GATEWAY_IMAGE)' | sed 's|^[^/]*/||; s/:[^/:]*$$//')
GATEWAY_IMAGE_TAG := $(shell printf '%s\n' '$(GATEWAY_IMAGE)' | sed 's/^.*://')
GATEWAY_IMAGE_PULL_POLICY ?= IfNotPresent
GATEWAY_REPLICAS ?= 2
GATEWAY_NOFILE_LIMIT ?= 131072
GATEWAY_CPU_REQUEST ?= 485m
GATEWAY_CPU_LIMIT ?= 4
GATEWAY_MEMORY_REQUEST ?= 256Mi
GATEWAY_MEMORY_LIMIT ?= 2Gi
GATEWAY_HPA_MIN_REPLICAS ?= 2
GATEWAY_HPA_MAX_REPLICAS ?= 8
GATEWAY_HPA_CPU_UTILIZATION ?= 70
GATEWAY_POOL_IDLE_TIMEOUT ?= 30s
GATEWAY_POOL_MAX_SIZE ?= 64
GATEWAY_HTTP1_IDLE_TIMEOUT ?= 60s
GATEWAY_MAX_CONNECTION_DURATION ?= 10m
GATEWAY_SHUTDOWN_MIN_SECONDS ?= 15
GATEWAY_SHUTDOWN_MAX_SECONDS ?= 330
GATEWAY_FD_EXPORTER_IMAGE ?= python:3.12-alpine
GATEWAY_FD_METRICS_PORT ?= 9090
PROMETHEUS_RELEASE ?= kube-prometheus-stack
MODEL_CATALOG_IMAGE ?= python:3.12-alpine
EXPECTED_CONTEXT ?= kubernetes-admin@kubernetes
stack_version = $(shell sed -n 's/^$(1)=//p' config/stack-versions.env)
GROVE_VERSION ?= $(call stack_version,GROVE_VERSION)
DYNAMO_PLATFORM_VERSION ?= $(call stack_version,DYNAMO_PLATFORM_VERSION)
KAI_VERSION ?= $(call stack_version,KAI_VERSION)
GROVE_TERMINATION_DELAY ?= 15m
SCHEDULING_RECOVERY_TIMEOUT ?= 45m

HELM ?= helm
KUBECTL ?= kubectl
DOCKER ?= docker
PYTHON ?= python3

DOCKER_BUILD_ARGS ?=

MODEL_IMAGE_FROM_CONFIG := $(shell sed -n '/^model:[[:space:]]*$$/,/^[^[:space:]][^:]*:/s/^[[:space:]]*image:[[:space:]]*//p' "$(MODEL_VALUES_FILE)" 2>/dev/null | head -1 | tr -d '"')
MODEL_DGD_FROM_CONFIG := $(shell sed -n '/^model:[[:space:]]*$$/,/^[^[:space:]][^:]*:/s/^[[:space:]]*name:[[:space:]]*//p' "$(MODEL_VALUES_FILE)" 2>/dev/null | head -1 | tr -d '"')
MODEL_ID_FROM_CONFIG := $(shell sed -n '/^model:[[:space:]]*$$/,/^[^[:space:]][^:]*:/s/^[[:space:]]*id:[[:space:]]*//p' "$(MODEL_VALUES_FILE)" 2>/dev/null | head -1 | tr -d '"')
MODEL_DOCKERFILE_FROM_CONFIG := $(shell sed -n '/^model:[[:space:]]*$$/,/^[^[:space:]][^:]*:/s/^[[:space:]]*buildDockerfile:[[:space:]]*//p' "$(MODEL_VALUES_FILE)" 2>/dev/null | head -1 | tr -d '"')
MODEL_BASE_IMAGE_FROM_CONFIG := $(shell sed -n '/^model:[[:space:]]*$$/,/^[^[:space:]][^:]*:/s/^[[:space:]]*buildBaseImage:[[:space:]]*//p' "$(MODEL_VALUES_FILE)" 2>/dev/null | head -1 | tr -d '"')
BASE_IMAGE ?= $(or $(MODEL_BASE_IMAGE_FROM_CONFIG),nvcr.io/nvidia/ai-dynamo/vllm-runtime:1.6.1)
MODEL_CONTEXT_FROM_CONFIG := $(shell sed -n '/^model:[[:space:]]*$$/,/^[^[:space:]][^:]*:/s/^[[:space:]]*buildContext:[[:space:]]*//p' "$(MODEL_VALUES_FILE)" 2>/dev/null | head -1 | tr -d '"')
MODEL_PLATFORM_FROM_CONFIG := $(shell sed -n '/^model:[[:space:]]*$$/,/^[^[:space:]][^:]*:/s/^[[:space:]]*buildPlatform:[[:space:]]*//p' "$(MODEL_VALUES_FILE)" 2>/dev/null | head -1 | tr -d '"')
DOCKERFILE ?= $(if $(MODEL_DOCKERFILE_FROM_CONFIG),$(MODEL_DOCKERFILE_FROM_CONFIG),Dockerfile)
CONTEXT ?= $(if $(MODEL_CONTEXT_FROM_CONFIG),$(MODEL_CONTEXT_FROM_CONFIG),.)
BUILD_PLATFORM ?= $(MODEL_PLATFORM_FROM_CONFIG)
MODEL_IMAGE_REPOSITORY := $(shell printf '%s\n' '$(MODEL_IMAGE_FROM_CONFIG)' | sed 's/:[^/:]*$$//')
MODEL_IMAGE_TAG := $(shell printf '%s\n' '$(MODEL_IMAGE_FROM_CONFIG)' | sed 's/^.*://')
MODEL_DGD ?= $(MODEL_DGD_FROM_CONFIG)
MODEL_ID ?= $(MODEL_ID_FROM_CONFIG)
MODEL_ROUTE_NAME ?= daedalus-dynamo-$(if $(RECIPE_RELEASE),$(RECIPE_RELEASE),$(MODEL_STEM))

REGISTRY ?= daedalus.ddns.me:5050/btuttle
IMAGE_REPOSITORY ?= $(if $(MODEL_IMAGE_REPOSITORY),$(MODEL_IMAGE_REPOSITORY),$(REGISTRY)/daedalus-dynamo-vllm-runtime)
IMAGE_TAG ?= $(if $(MODEL_IMAGE_TAG),$(MODEL_IMAGE_TAG),latest)
IMAGE ?= $(IMAGE_REPOSITORY):$(IMAGE_TAG)

DEPLOYMENT_MODE ?=
HELM_ARGS ?=
HELM_LINT_ARGS ?=
HELM_TEMPLATE_ARGS ?=
HELM_UPGRADE_ARGS ?=
HELM_PACKAGE_ARGS ?=
HELM_COMPAT_HOOK_ENABLED ?= false
TAKE_OWNERSHIP ?= 0
CREATE_NAMESPACE ?= 1
SKIP_BUILD ?= $(if $(filter true,$(RECIPE_BUILD_REQUIRED)),0,$(if $(RECIPE_RELEASE),1,0))
SKIP_PUSH ?= $(if $(filter true,$(RECIPE_BUILD_REQUIRED)),0,$(if $(RECIPE_RELEASE),1,0))
SKIP_SECRET ?= 0
SKIP_GATEWAY_BUILD ?= 0
SKIP_GATEWAY_PUSH ?= 0
PLANNER_COMPAT ?= 0
DIST_DIR ?= dist
AIPERF_VERSION ?= 0.15.0
AIPERF_IMAGE ?= $(REGISTRY)/daedalus-dynamo-aiperf:$(AIPERF_VERSION)
AIPERF_IMAGE_PULL_POLICY ?= Always
AIPERF_IMAGE_PULL_SECRET ?=
AIPERF_API_KEY_SECRET ?= inference-gateway-api-keys
AIPERF_API_KEY_SECRET_KEY ?= switchyard
AIPERF_ENDPOINT_URL ?= http://daedalus.ddns.me:$(GATEWAY_PORT)
AIPERF_CONNECT_IP ?= auto
AIPERF_RESULTS_DIR ?= artifacts/aiperf
AIPERF_RUN_ID ?= $(shell date -u +%Y%m%dT%H%M%SZ)
AIPERF_MODELS ?=
AIPERF_TURNS ?= 5
AIPERF_DATASET_SESSIONS ?= 128
AIPERF_BENCHMARK_DURATION_SECONDS ?= 1800
AIPERF_CONCURRENCY ?= 3
AIPERF_REQUEST_TIMEOUT_SECONDS ?= 300
AIPERF_MODEL_TIMEOUT_SECONDS ?= 7200
AIPERF_SYNTHESIS_TIMEOUT_SECONDS ?= 120
AIPERF_DISCOVERY_TIMEOUT_SECONDS ?= 10
AIPERF_RANDOM_SEED ?= 42
AIPERF_TOKENIZER ?= auto
AIPERF_USE_SERVER_TOKEN_COUNT ?= 0
AIPERF_USE_LEGACY_MAX_TOKENS ?= 1
AIPERF_STOP_ON_ERROR ?= 0
AIPERF_ACTIVE_DEADLINE_SECONDS ?= 14400
AIPERF_POLL_SECONDS ?= 5
AIPERF_KEEP_JOB ?= 0
AIPERF_SKIP_BUILD ?= 0
AIPERF_SKIP_PUSH ?= 0
AIPERF_CPU_REQUEST ?= 1
AIPERF_CPU_LIMIT ?= 4
AIPERF_MEMORY_REQUEST ?= 2Gi
AIPERF_MEMORY_LIMIT ?= 8Gi
AIPERF_EPHEMERAL_STORAGE_REQUEST ?= 2Gi
AIPERF_EPHEMERAL_STORAGE_LIMIT ?= 24Gi
AIPERF_ARTIFACTS_SIZE_LIMIT ?= 16Gi
AIPERF_TEMP_SIZE_LIMIT ?= 8Gi

AIPERF_JOB_ENV = \
	KUBECTL="$(KUBECTL)" \
	PYTHON="$(PYTHON)" \
	EXPECTED_CONTEXT="$(EXPECTED_CONTEXT)" \
	NAMESPACE="$(NAMESPACE)" \
	GATEWAY_NAME="$(GATEWAY_NAME)" \
	GATEWAY_PORT="$(GATEWAY_PORT)" \
	AIPERF_IMAGE="$(AIPERF_IMAGE)" \
	AIPERF_IMAGE_PULL_POLICY="$(AIPERF_IMAGE_PULL_POLICY)" \
	AIPERF_IMAGE_PULL_SECRET="$(AIPERF_IMAGE_PULL_SECRET)" \
	AIPERF_API_KEY_SECRET="$(AIPERF_API_KEY_SECRET)" \
	AIPERF_API_KEY_SECRET_KEY="$(AIPERF_API_KEY_SECRET_KEY)" \
	AIPERF_ENDPOINT_URL="$(AIPERF_ENDPOINT_URL)" \
	AIPERF_CONNECT_IP="$(AIPERF_CONNECT_IP)" \
	AIPERF_RESULTS_DIR="$(AIPERF_RESULTS_DIR)" \
	AIPERF_RUN_ID="$(AIPERF_RUN_ID)" \
	AIPERF_MODELS="$(AIPERF_MODELS)" \
	AIPERF_TURNS="$(AIPERF_TURNS)" \
	AIPERF_DATASET_SESSIONS="$(AIPERF_DATASET_SESSIONS)" \
	AIPERF_BENCHMARK_DURATION_SECONDS="$(AIPERF_BENCHMARK_DURATION_SECONDS)" \
	AIPERF_CONCURRENCY="$(AIPERF_CONCURRENCY)" \
	AIPERF_REQUEST_TIMEOUT_SECONDS="$(AIPERF_REQUEST_TIMEOUT_SECONDS)" \
	AIPERF_MODEL_TIMEOUT_SECONDS="$(AIPERF_MODEL_TIMEOUT_SECONDS)" \
	AIPERF_SYNTHESIS_TIMEOUT_SECONDS="$(AIPERF_SYNTHESIS_TIMEOUT_SECONDS)" \
	AIPERF_DISCOVERY_TIMEOUT_SECONDS="$(AIPERF_DISCOVERY_TIMEOUT_SECONDS)" \
	AIPERF_RANDOM_SEED="$(AIPERF_RANDOM_SEED)" \
	AIPERF_TOKENIZER="$(AIPERF_TOKENIZER)" \
	AIPERF_USE_SERVER_TOKEN_COUNT="$(AIPERF_USE_SERVER_TOKEN_COUNT)" \
	AIPERF_USE_LEGACY_MAX_TOKENS="$(AIPERF_USE_LEGACY_MAX_TOKENS)" \
	AIPERF_STOP_ON_ERROR="$(AIPERF_STOP_ON_ERROR)" \
	AIPERF_ACTIVE_DEADLINE_SECONDS="$(AIPERF_ACTIVE_DEADLINE_SECONDS)" \
	AIPERF_POLL_SECONDS="$(AIPERF_POLL_SECONDS)" \
	AIPERF_KEEP_JOB="$(AIPERF_KEEP_JOB)" \
	AIPERF_CPU_REQUEST="$(AIPERF_CPU_REQUEST)" \
	AIPERF_CPU_LIMIT="$(AIPERF_CPU_LIMIT)" \
	AIPERF_MEMORY_REQUEST="$(AIPERF_MEMORY_REQUEST)" \
	AIPERF_MEMORY_LIMIT="$(AIPERF_MEMORY_LIMIT)" \
	AIPERF_EPHEMERAL_STORAGE_REQUEST="$(AIPERF_EPHEMERAL_STORAGE_REQUEST)" \
	AIPERF_EPHEMERAL_STORAGE_LIMIT="$(AIPERF_EPHEMERAL_STORAGE_LIMIT)" \
	AIPERF_ARTIFACTS_SIZE_LIMIT="$(AIPERF_ARTIFACTS_SIZE_LIMIT)" \
	AIPERF_TEMP_SIZE_LIMIT="$(AIPERF_TEMP_SIZE_LIMIT)"

TAKE_OWNERSHIP_ARG := $(if $(filter 1 true yes,$(TAKE_OWNERSHIP)),--take-ownership,)
CREATE_NAMESPACE_ARG := $(if $(filter 1 true yes,$(CREATE_NAMESPACE)),--create-namespace,)
HELM_MODE_ARG := $(if $(strip $(DEPLOYMENT_MODE)),--set-string model.deploymentMode=$(DEPLOYMENT_MODE),)
HELM_MODEL_ARGS := --set-string model.image=$(IMAGE) --set-string model.envFromSecret=$(HF_TOKEN_SECRET) --set planner.compatHook.enabled=$(HELM_COMPAT_HOOK_ENABLED) $(HELM_MODE_ARG)

.DEFAULT_GOAL := help

.PHONY: help
help:
	@printf '%s\n' \
		'Usage:' \
		'  make <model-action> <model-config.yaml>' \
		'  make <shared-action>' \
		'' \
		'Checked-in model configs:' \
		'  $(MODEL_CONFIGS)' \
		'' \
		'Model actions:' \
		'  make build values/qwen/qwen3-8b-nvfp4/l40s/tp1-pp1-dp1.yaml       Build the model runtime image.' \
		'  make push values/qwen/qwen3-8b-nvfp4/l40s/tp1-pp1-dp1.yaml        Push the model runtime image.' \
		'  make deploy values/qwen/qwen3-8b-nvfp4/l40s/tp1-pp1-dp1.yaml      Prepare the runtime and secret, build/push if required, then upgrade/install.' \
		'  make upgrade values/qwen/qwen3-8b-nvfp4/l40s/tp1-pp1-dp1.yaml     Reconcile the release and, when routing is enabled, the shared gateway, route and catalog.' \
		'  make gateway values/qwen/qwen3-8b-nvfp4/l40s/tp1-pp1-dp1.yaml     Apply inference-gateway resources and model route.' \
		'  make render values/qwen/qwen3-8b-nvfp4/l40s/tp1-pp1-dp1.yaml      Render the Helm manifests.' \
		'  make lint values/qwen/qwen3-8b-nvfp4/l40s/tp1-pp1-dp1.yaml        Lint the chart with the model values.' \
		'  make check-recipe <model-config.yaml>                            Lint and verify that the recipe renders locally.' \
		'  make uninstall values/qwen/qwen3-8b-nvfp4/l40s/tp1-pp1-dp1.yaml   Helm uninstall the model release.' \
		'  make status values/qwen/qwen3-8b-nvfp4/l40s/tp1-pp1-dp1.yaml      Show Helm release status.' \
		'' \
		'Shared actions:' \
		'  make models                        List checked-in model config paths.' \
		'  make gateway-image                 Build and push the hardened agentgateway image.' \
		'  make benchmark-agentic             Evaluate every gateway model with the agentic AIPerf workload.' \
		'  make benchmark-agentic-render      Render the benchmark Job without creating it.' \
		'  make plan-dynamo-operator         Check the staged controller upgrade without applying it.' \
		'  make upgrade-dynamo-operator      Upgrade the external schedulers and Dynamo operator only.' \
		'  make scheduling-resilience         Upgrade Grove recovery and repair stuck pod gangs.' \
		'  make check-scheduling-resilience   Read-only recovery/version check.' \
		'' \
		'Useful variables:' \
		'  NAMESPACE=$(NAMESPACE)' \
		'  RELEASE=<recipe.release or config filename stem>' \
		'  IMAGE=<model.image from config>' \
		'  DEPLOYMENT_MODE=direct|dgdr       Optional Helm override for model.deploymentMode.' \
		'  TAKE_OWNERSHIP=1                  Pass --take-ownership to Helm 3.17+.' \
		'  SKIP_BUILD=1 SKIP_PUSH=1          Skip image steps during deploy.' \
		'  SKIP_SECRET=1                     Skip HF token secret check/update during deploy.' \
		'  GATEWAY=0                         Skip gateway reconciliation during a model upgrade or private bring-up.' \
		'  INSTALL_GATEWAY=1                 Install/upgrade Gateway API, GAIE, and agentgateway first.' \
		'  GATEWAY_REPLICAS=2                Minimum gateway deployment replica count.' \
		'  GATEWAY_NOFILE_LIMIT=131072       Gateway process RLIMIT_NOFILE soft limit.' \
		'  EXPECTED_CONTEXT=$(EXPECTED_CONTEXT)  Required live-cluster context guard.' \
		'  GROVE_TERMINATION_DELAY=15m       Maximum healthy-to-stuck gang recovery delay.' \
		'  DYNAMO_PLATFORM_VERSION=$(DYNAMO_PLATFORM_VERSION)     Minimum platform paired with the Grove release.' \
		'  SKIP_GATEWAY_BUILD=1              Reuse an already built hardened gateway image.' \
		'  SKIP_GATEWAY_PUSH=1               Reuse an already pushed hardened gateway image.' \
		'  AIPERF_IMAGE=$(AIPERF_IMAGE)  Benchmark client image built and pushed by default.' \
		'  AIPERF_SKIP_BUILD=1 AIPERF_SKIP_PUSH=1  Reuse a published benchmark client image.' \
		'  AIPERF_RESULTS_DIR=$(AIPERF_RESULTS_DIR)  Repo-local benchmark result root.' \
		'  AIPERF_BENCHMARK_DURATION_SECONDS=$(AIPERF_BENCHMARK_DURATION_SECONDS)  Session-start span per model; final turns drain afterward.' \
		'  AIPERF_ACTIVE_DEADLINE_SECONDS=$(AIPERF_ACTIVE_DEADLINE_SECONDS)  Whole-Job runtime ceiling.' \
		'  HF_TOKEN=<token>                  Create or update $(HF_TOKEN_SECRET).'

.PHONY: models
models:
	@printf '%s\n' $(MODEL_CONFIGS)

.PHONY: check-model
check-model:
	@test -f "$(MODEL_VALUES_FILE)" || { \
		echo "ERROR: model config does not exist: $(MODEL_CONFIG)"; \
		exit 2; \
	}
	@test -n "$(MODEL_IMAGE_FROM_CONFIG)" || { echo "ERROR: could not read model.image from $(MODEL_CONFIG)."; exit 2; }
	@test -n "$(MODEL_DGD)" || { echo "ERROR: could not read model.name from $(MODEL_CONFIG)."; exit 2; }
	@test -n "$(MODEL_ID)" || { echo "ERROR: could not read model.id from $(MODEL_CONFIG)."; exit 2; }

.PHONY: check-helm check-kubectl check-docker check-python
check-helm:
	@command -v "$(HELM)" >/dev/null || { echo "ERROR: $(HELM) not found."; exit 127; }

check-kubectl:
	@command -v "$(KUBECTL)" >/dev/null || { echo "ERROR: $(KUBECTL) not found."; exit 127; }

check-docker:
	@command -v "$(DOCKER)" >/dev/null || { echo "ERROR: $(DOCKER) not found."; exit 127; }

check-python:
	@command -v "$(PYTHON)" >/dev/null || { echo "ERROR: $(PYTHON) not found."; exit 127; }

.PHONY: build
build: check-model check-docker
	@echo "==> Building $(IMAGE) for $(MODEL_STEM)"
	@build_args=(); \
	if [[ -n "$(BASE_IMAGE)" ]]; then \
		build_args+=(--build-arg "BASE_IMAGE=$(BASE_IMAGE)"); \
	fi; \
	if [[ -n "$(BUILD_PLATFORM)" ]]; then \
		build_args+=(--platform "$(BUILD_PLATFORM)"); \
	fi; \
	$(DOCKER) build "$${build_args[@]}" $(DOCKER_BUILD_ARGS) -t "$(IMAGE)" -f "$(DOCKERFILE)" "$(CONTEXT)"

.PHONY: push
push: check-model check-docker
	@if [[ "$(IMAGE)" == nvcr.io* ]]; then \
		echo "==> Skipping push for upstream image $(IMAGE)"; \
	else \
		echo "==> Pushing $(IMAGE)"; \
		$(DOCKER) push "$(IMAGE)"; \
	fi

.PHONY: image
image: build push

.PHONY: build-gateway-image push-gateway-image gateway-image
build-gateway-image: check-docker
	@echo "==> Building hardened gateway image $(GATEWAY_IMAGE)"
	@$(DOCKER) build \
		--build-arg "AGENTGATEWAY_IMAGE=$(AGENTGATEWAY_IMAGE)" \
		-t "$(GATEWAY_IMAGE)" \
		-f "$(GATEWAY_DOCKERFILE)" \
		"$(CONTEXT)"

push-gateway-image: check-docker
	@if [[ "$(GATEWAY_IMAGE)" == nvcr.io* ]]; then \
		echo "==> Skipping push for upstream image $(GATEWAY_IMAGE)"; \
	else \
		echo "==> Pushing hardened gateway image $(GATEWAY_IMAGE)"; \
		$(DOCKER) push "$(GATEWAY_IMAGE)"; \
	fi

gateway-image: build-gateway-image push-gateway-image

.PHONY: build-aiperf-image push-aiperf-image aiperf-image
build-aiperf-image: check-docker
	@echo "==> Building pinned AIPerf client image $(AIPERF_IMAGE)"
	@$(DOCKER) build \
		-t "$(AIPERF_IMAGE)" \
		-f benchmarks/aiperf/Dockerfile \
		benchmarks/aiperf

push-aiperf-image: check-docker
	@echo "==> Pushing pinned AIPerf client image $(AIPERF_IMAGE)"
	@$(DOCKER) push "$(AIPERF_IMAGE)"

aiperf-image: build-aiperf-image push-aiperf-image

.PHONY: benchmark-agentic-render benchmark-agentic-preflight benchmark-agentic
benchmark-agentic-render: check-python
	@$(AIPERF_JOB_ENV) \
		"$(PYTHON)" benchmarks/aiperf/render-kubernetes-job.py

benchmark-agentic-preflight: check-kubectl check-python
	@$(AIPERF_JOB_ENV) \
		benchmarks/aiperf/run-kubernetes-job.sh --preflight

benchmark-agentic: benchmark-agentic-preflight
	@if [[ ! "$(AIPERF_SKIP_BUILD)" =~ ^(1|true|yes)$$ ]]; then \
		$(MAKE) --no-print-directory build-aiperf-image; \
	else \
		echo "==> Reusing benchmark image without a local build: $(AIPERF_IMAGE)"; \
	fi
	@if [[ ! "$(AIPERF_SKIP_PUSH)" =~ ^(1|true|yes)$$ ]]; then \
		$(MAKE) --no-print-directory push-aiperf-image; \
	else \
		echo "==> Reusing already published benchmark image: $(AIPERF_IMAGE)"; \
	fi
	@$(AIPERF_JOB_ENV) \
		benchmarks/aiperf/run-kubernetes-job.sh

.PHONY: namespace
namespace: check-kubectl
	@if [[ "$(CREATE_NAMESPACE)" =~ ^(1|true|yes)$$ ]]; then \
		$(KUBECTL) create namespace "$(NAMESPACE)" --dry-run=client -o yaml | $(KUBECTL) apply -f -; \
	else \
		$(KUBECTL) get namespace "$(NAMESPACE)" >/dev/null; \
	fi

.PHONY: secret
secret: namespace
	@if [[ -n "$${HF_TOKEN:-}" ]]; then \
		echo "==> Creating/updating $(HF_TOKEN_SECRET) in namespace $(NAMESPACE)"; \
		$(KUBECTL) create secret generic "$(HF_TOKEN_SECRET)" \
			--from-literal=HF_TOKEN="$${HF_TOKEN}" \
			-n "$(NAMESPACE)" \
			--dry-run=client -o yaml | $(KUBECTL) apply -f -; \
		$(KUBECTL) label secret "$(HF_TOKEN_SECRET)" \
			-n "$(NAMESPACE)" \
			app.kubernetes.io/part-of="$(APP_LABEL_VALUE)" \
			--overwrite >/dev/null; \
	elif $(KUBECTL) get secret "$(HF_TOKEN_SECRET)" -n "$(NAMESPACE)" >/dev/null 2>&1; then \
		echo "==> Reusing existing $(HF_TOKEN_SECRET) in namespace $(NAMESPACE)"; \
	else \
		echo "ERROR: $(HF_TOKEN_SECRET) does not exist in namespace $(NAMESPACE). Set HF_TOKEN or create the secret first."; \
		exit 1; \
	fi

.PHONY: lint
lint: check-model check-helm
	@$(HELM) lint "$(CHART)" \
		-f "$(MODEL_VALUES_FILE)" \
		$(HELM_MODEL_ARGS) \
		$(HELM_ARGS) \
		$(HELM_LINT_ARGS)

.PHONY: render template
render template: check-model check-helm
	@$(HELM) template "$(RELEASE)" "$(CHART)" \
		--namespace "$(NAMESPACE)" \
		-f "$(MODEL_VALUES_FILE)" \
		$(HELM_MODEL_ARGS) \
		$(HELM_ARGS) \
		$(HELM_TEMPLATE_ARGS)

.PHONY: check-recipe
check-recipe: lint
	@$(MAKE) --no-print-directory render "$(MODEL_CONFIG)" > /dev/null
	@echo "Lint and render passed for $(MODEL_CONFIG) (release $(RELEASE))."

.PHONY: dry-run
dry-run: check-model check-helm
	@$(HELM) upgrade --install "$(RELEASE)" "$(CHART)" \
		--namespace "$(NAMESPACE)" \
		$(CREATE_NAMESPACE_ARG) \
		-f "$(MODEL_VALUES_FILE)" \
		$(HELM_MODEL_ARGS) \
		$(TAKE_OWNERSHIP_ARG) \
		--dry-run=client \
		--debug \
		$(HELM_ARGS) \
		$(HELM_UPGRADE_ARGS)

.PHONY: upgrade install
upgrade install: check-model check-helm
	@if [[ "$(GATEWAY)" =~ ^(1|true|yes)$$ ]]; then \
		$(MAKE) --no-print-directory gateway-base gateway-monitoring; \
	fi
	@echo "==> Helm upgrade/install $(RELEASE) from $(MODEL_CONFIG) into namespace $(NAMESPACE)"
	@$(HELM) upgrade --install "$(RELEASE)" "$(CHART)" \
		--namespace "$(NAMESPACE)" \
		$(CREATE_NAMESPACE_ARG) \
		-f "$(MODEL_VALUES_FILE)" \
		$(HELM_MODEL_ARGS) \
		$(TAKE_OWNERSHIP_ARG) \
		$(HELM_ARGS) \
		$(HELM_UPGRADE_ARGS)
	@if [[ "$(GATEWAY)" =~ ^(1|true|yes)$$ ]]; then \
		$(MAKE) --no-print-directory gateway-route-apply "$(MODEL_CONFIG)"; \
		$(MAKE) --no-print-directory gateway-catalog-apply; \
	fi

.PHONY: deploy
deploy: check-model
	@if [[ "$(MODEL_RUNTIME_CONFIGMAP)" == dynamo-modelexpress-runtime-v1 ]]; then \
		$(MAKE) --no-print-directory runtime-install; \
	fi
	@if [[ ! "$(SKIP_BUILD)" =~ ^(1|true|yes)$$ ]]; then \
		$(MAKE) --no-print-directory build "$(MODEL_CONFIG)"; \
	fi
	@if [[ ! "$(SKIP_PUSH)" =~ ^(1|true|yes)$$ ]]; then \
		$(MAKE) --no-print-directory push "$(MODEL_CONFIG)"; \
	fi
	@if [[ ! "$(SKIP_SECRET)" =~ ^(1|true|yes)$$ ]]; then \
		$(MAKE) --no-print-directory secret; \
	fi
	@if [[ "$(INSTALL_GATEWAY)" =~ ^(1|true|yes)$$ ]]; then \
		$(MAKE) --no-print-directory install-gateway; \
	fi
	@$(MAKE) --no-print-directory upgrade "$(MODEL_CONFIG)"
	@if [[ "$(PLANNER_COMPAT)" =~ ^(1|true|yes)$$ ]]; then \
		$(MAKE) --no-print-directory planner-compat "$(MODEL_CONFIG)"; \
	fi

.PHONY: uninstall delete
uninstall delete: check-model check-helm
	@$(HELM) uninstall "$(RELEASE)" --namespace "$(NAMESPACE)" --ignore-not-found
	@if [[ "$(GATEWAY)" =~ ^(1|true|yes)$$ ]]; then \
		$(MAKE) --no-print-directory gateway-unroute "$(MODEL_CONFIG)"; \
		$(MAKE) --no-print-directory gateway-catalog; \
	fi

.PHONY: status
status: check-model check-helm
	@$(HELM) status "$(RELEASE)" --namespace "$(NAMESPACE)"

.PHONY: history
history: check-model check-helm
	@$(HELM) history "$(RELEASE)" --namespace "$(NAMESPACE)"

.PHONY: package
package: check-helm
	@mkdir -p "$(DIST_DIR)"
	@$(HELM) package "$(CHART)" --destination "$(DIST_DIR)" $(HELM_PACKAGE_ARGS)

.PHONY: install-gateway
install-gateway: check-kubectl check-helm check-python
	@if [[ ! "$(SKIP_GATEWAY_BUILD)" =~ ^(1|true|yes)$$ ]]; then \
		$(MAKE) --no-print-directory build-gateway-image; \
	fi
	@if [[ ! "$(SKIP_GATEWAY_PUSH)" =~ ^(1|true|yes)$$ ]]; then \
		$(MAKE) --no-print-directory push-gateway-image; \
	fi
	@AGENTGATEWAY_VERSION="$(AGENTGATEWAY_VERSION)" scripts/install-inference-gateway.sh
	@$(MAKE) --no-print-directory gateway-base gateway-monitoring

.PHONY: gateway gateway-base gateway-route gateway-route-apply gateway-unroute gateway-catalog gateway-catalog-apply gateway-monitoring
gateway: check-model
	@$(MAKE) --no-print-directory gateway-base gateway-monitoring
	@$(MAKE) --no-print-directory gateway-route-apply "$(MODEL_CONFIG)"
	@$(MAKE) --no-print-directory gateway-catalog-apply

gateway-base: namespace
	@for crd in \
		agentgatewayparameters.agentgateway.dev \
		agentgatewaypolicies.agentgateway.dev \
		gateways.gateway.networking.k8s.io \
		httproutes.gateway.networking.k8s.io; do \
		if ! $(KUBECTL) get crd "$$crd" >/dev/null 2>&1; then \
			echo "ERROR: missing CRD $$crd. Run make install-gateway, then retry."; \
			exit 1; \
		fi; \
	done
	@$(KUBECTL) apply -f deploy/inference-gateway-certificate-grant.yaml
	@$(KUBECTL) -n "$(NAMESPACE)" get secret inference-gateway-api-keys >/dev/null
	@echo "==> Applying $(GATEWAY_NAME) base resources in namespace $(NAMESPACE)"
	@APP_LABEL_VALUE="$(APP_LABEL_VALUE)" \
		NAMESPACE="$(NAMESPACE)" \
		GATEWAY_NAME="$(GATEWAY_NAME)" \
		GATEWAY_REQUEST_TIMEOUT="$(GATEWAY_REQUEST_TIMEOUT)" \
		GATEWAY_PORT="$(GATEWAY_PORT)" \
		GATEWAY_NODE_PORT="$(GATEWAY_NODE_PORT)" \
		GATEWAY_INTERNAL_PORT="$(GATEWAY_INTERNAL_PORT)" \
		GATEWAY_IMAGE_REGISTRY="$(GATEWAY_IMAGE_REGISTRY)" \
		GATEWAY_IMAGE_REPOSITORY="$(GATEWAY_IMAGE_REPOSITORY)" \
		GATEWAY_IMAGE_TAG="$(GATEWAY_IMAGE_TAG)" \
		GATEWAY_IMAGE_PULL_POLICY="$(GATEWAY_IMAGE_PULL_POLICY)" \
		GATEWAY_REPLICAS="$(GATEWAY_REPLICAS)" \
		GATEWAY_NOFILE_LIMIT="$(GATEWAY_NOFILE_LIMIT)" \
		GATEWAY_CPU_REQUEST="$(GATEWAY_CPU_REQUEST)" \
		GATEWAY_CPU_LIMIT="$(GATEWAY_CPU_LIMIT)" \
		GATEWAY_MEMORY_REQUEST="$(GATEWAY_MEMORY_REQUEST)" \
		GATEWAY_MEMORY_LIMIT="$(GATEWAY_MEMORY_LIMIT)" \
		GATEWAY_HPA_MIN_REPLICAS="$(GATEWAY_HPA_MIN_REPLICAS)" \
		GATEWAY_HPA_MAX_REPLICAS="$(GATEWAY_HPA_MAX_REPLICAS)" \
		GATEWAY_HPA_CPU_UTILIZATION="$(GATEWAY_HPA_CPU_UTILIZATION)" \
		GATEWAY_POOL_IDLE_TIMEOUT="$(GATEWAY_POOL_IDLE_TIMEOUT)" \
		GATEWAY_POOL_MAX_SIZE="$(GATEWAY_POOL_MAX_SIZE)" \
		GATEWAY_HTTP1_IDLE_TIMEOUT="$(GATEWAY_HTTP1_IDLE_TIMEOUT)" \
		GATEWAY_MAX_CONNECTION_DURATION="$(GATEWAY_MAX_CONNECTION_DURATION)" \
		GATEWAY_SHUTDOWN_MIN_SECONDS="$(GATEWAY_SHUTDOWN_MIN_SECONDS)" \
		GATEWAY_SHUTDOWN_MAX_SECONDS="$(GATEWAY_SHUTDOWN_MAX_SECONDS)" \
		GATEWAY_FD_EXPORTER_IMAGE="$(GATEWAY_FD_EXPORTER_IMAGE)" \
		GATEWAY_FD_METRICS_PORT="$(GATEWAY_FD_METRICS_PORT)" \
		scripts/render-inference-gateway.sh base | $(KUBECTL) apply -n "$(NAMESPACE)" -f -

gateway-monitoring: namespace
	@if $(KUBECTL) get crd servicemonitors.monitoring.coreos.com >/dev/null 2>&1 && \
		$(KUBECTL) get crd prometheusrules.monitoring.coreos.com >/dev/null 2>&1; then \
		echo "==> Applying $(GATEWAY_NAME) FD monitoring and alerts"; \
		APP_LABEL_VALUE="$(APP_LABEL_VALUE)" \
			NAMESPACE="$(NAMESPACE)" \
			GATEWAY_NAME="$(GATEWAY_NAME)" \
			GATEWAY_HPA_MIN_REPLICAS="$(GATEWAY_HPA_MIN_REPLICAS)" \
			PROMETHEUS_RELEASE="$(PROMETHEUS_RELEASE)" \
			scripts/render-inference-gateway.sh monitoring | $(KUBECTL) apply -n "$(NAMESPACE)" -f -; \
	else \
		echo "WARN: Prometheus Operator CRDs are absent; FD metrics Service remains available but ServiceMonitor/alerts were skipped."; \
	fi

gateway-route: check-model
	@$(MAKE) --no-print-directory gateway-base
	@$(MAKE) --no-print-directory gateway-route-apply "$(MODEL_CONFIG)"

gateway-route-apply: check-model check-kubectl check-python
	@echo "==> Applying $(GATEWAY_NAME) route for $(MODEL_ID)"
	@APP_LABEL_VALUE="$(APP_LABEL_VALUE)" \
		GATEWAY_NAME="$(GATEWAY_NAME)" \
		GATEWAY_REQUEST_TIMEOUT="$(GATEWAY_REQUEST_TIMEOUT)" \
		MODEL_ROUTE_NAME="$(MODEL_ROUTE_NAME)" \
		MODEL_ID="$(MODEL_ID)" \
		MODEL_DGD="$(MODEL_DGD)" \
		scripts/render-inference-gateway.sh route | $(KUBECTL) apply -n "$(NAMESPACE)" -f -

gateway-unroute: check-model check-kubectl
	@$(KUBECTL) delete httproute "$(MODEL_ROUTE_NAME)" -n "$(NAMESPACE)" --ignore-not-found

gateway-catalog: namespace
	@$(MAKE) --no-print-directory gateway-catalog-apply

gateway-catalog-apply: check-kubectl check-python
	@echo "==> Refreshing model catalog from deployed model routes"
	@models_json="$$( \
		$(KUBECTL) get httproute \
			-n "$(NAMESPACE)" \
			-l "app.kubernetes.io/part-of=$(APP_LABEL_VALUE),daedalus-dynamo/route-kind=model" \
			-o json 2>/dev/null | \
			$(PYTHON) scripts/http-routes-to-models-json.py --include-backends \
	)"; \
	APP_LABEL_VALUE="$(APP_LABEL_VALUE)" \
		MODEL_CATALOG_IMAGE="$(MODEL_CATALOG_IMAGE)" \
		MODELS_JSON="$${models_json}" \
		scripts/render-inference-gateway.sh catalog | $(KUBECTL) apply -n "$(NAMESPACE)" -f -

.PHONY: planner-compat
planner-compat: check-model check-kubectl
	@echo "==> Planner namespace compatibility is handled by Helm via planner.workerNamespaceCompat (default: off)."
	@echo "==> No live DGD annotation patch is applied; operator-owned worker hash annotations are left untouched."

.PHONY: doctor validate-resilience
doctor: check-kubectl
	@NAMESPACE="$(NAMESPACE)" scripts/cluster-doctor.sh

validate-resilience: check-helm check-python
	@scripts/validate-gateway-resilience.sh

.PHONY: scheduling-resilience check-scheduling-resilience plan-dynamo-operator upgrade-dynamo-operator
check-scheduling-resilience: private override PRIVATE_SCHEDULING_MODE := --check
plan-dynamo-operator: private override PRIVATE_SCHEDULING_MODE := --plan
upgrade-dynamo-operator: private override PRIVATE_SCHEDULING_MODE := --operator-only
scheduling-resilience check-scheduling-resilience plan-dynamo-operator upgrade-dynamo-operator: check-kubectl check-helm check-python
	@EXPECTED_CONTEXT="$(EXPECTED_CONTEXT)" \
		NAMESPACE="$(NAMESPACE)" \
		KAI_VERSION="$(KAI_VERSION)" \
		GROVE_VERSION="$(GROVE_VERSION)" \
		DYNAMO_PLATFORM_VERSION="$(DYNAMO_PLATFORM_VERSION)" \
		GROVE_TERMINATION_DELAY="$(GROVE_TERMINATION_DELAY)" \
		SCHEDULING_RECOVERY_TIMEOUT="$(SCHEDULING_RECOVERY_TIMEOUT)" \
		scripts/install-scheduling-resilience.sh $(PRIVATE_SCHEDULING_MODE)

# Shared, immutable startup scripts are managed by one independent Helm release.
.PHONY: runtime-render runtime-install
runtime-render: check-helm
	@$(HELM) template dynamo-model-runtime charts/dynamo-model-runtime --namespace "$(NAMESPACE)"

runtime-install: check-helm
	@$(HELM) upgrade --install dynamo-model-runtime charts/dynamo-model-runtime --namespace "$(NAMESPACE)" $(CREATE_NAMESPACE_ARG)
