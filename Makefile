.PHONY: all run test test-configs test-config-example test-config-github test-config-curl test-config-shell test-config-all test-all run-configs run-config-example run-config-github run-config-curl run-config-shell run-config-all run-all

test:
	uv run python -m unittest discover -s tests

test-all: test-configs test

test-configs: test-config-example test-config-github test-config-curl test-config-shell test-config-all

test-config-example:
	uv run python -m src.config_check config.example.yaml

test-config-github:
	uv run python -m src.config_check configs/config.github.yaml

test-config-curl:
	uv run python -m src.curl_test configs/config.curl.yaml

test-config-shell:
	uv run python -m src.shell_test configs/config.shell.yaml

test-config-all:
	uv run python -m src.config_check configs/config.all.yaml

run-configs: run-config-example run-config-github run-config-curl run-config-all

run-config-example:
	uv run python -m src --config config.example.yaml

run-config-github:
	uv run python -m src --config configs/config.github.yaml

run-config-curl:
	uv run python -m src --config configs/config.curl.yaml

run-config-shell:
	uv run python -m src --config configs/config.shell.yaml

run-config-all:
	uv run python -m src --config configs/config.all.yaml

run: run-config-curl

run-all: run-configs run-config-all

all: test-all run-all
