.PHONY: all run test test-parallel test-configs test-config-example test-config-github test-config-curl test-config-shell test-config-git test-config-all test-all run-configs run-config-example run-config-github run-config-curl run-config-shell run-config-git run-config-all run-all clean

test:
	uv run python -m unittest discover -s tests

test-parallel:
	uv run pytest -q -n auto tests

test-all: test-configs test

test-configs: test-config-example test-config-github test-config-curl test-config-shell test-config-git test-config-all

test-config-example:
	uv run python -m src.config_check config.example.yaml

test-config-github:
	uv run python -m src.config_check configs/config.github.yaml

test-config-curl:
	uv run python -m src.curl_test configs/config.curl.yaml

test-config-shell:
	uv run python -m src.shell_test configs/config.shell.yaml

test-config-git:
	uv run python -m src.git_test configs/config.git.yaml

test-config-all:
	uv run python -m src.config_check configs/config.all.yaml

run-configs: run-config-example run-config-github run-config-curl run-config-shell run-config-git run-config-all

run-config-example:
	uv run python -m src --config config.example.yaml

run-config-github:
	uv run python -m src --config configs/config.github.yaml

run-config-curl:
	uv run python -m src --config configs/config.curl.yaml

run-config-shell:
	uv run python -m src --config configs/config.shell.yaml

run-config-git:
	uv run python -m src --config configs/config.git.yaml

run-config-all:
	uv run python -m src --config configs/config.all.yaml

run: run-config-curl

run-all: run-configs run-config-all

all: test-all run-all

clean:
	rm -rf downloads download-test
