.PHONY: all run test run-wget test-parallel test-configs test-config-github test-config-curl test-config-shell test-config-git test-all run-configs run-config-github run-config-curl run-config-shell run-config-git run-all clean

test:
	uv run python -m unittest discover -s test

test-parallel:
	uv run pytest -q -n auto test

test-all: test-configs test

test-configs:
	uv run python -m src.config_check test/configs/config.github.yaml
	uv run python -m test.curl_test test/configs/config.curl.yaml
	uv run python -m test.shell_test test/configs/config.shell.yaml
	uv run python -m test.git_test test/configs/config.git.yaml

run-configs:
	uv run python -m src --config test/configs/config.github.yaml
	uv run python -m src --config test/configs/config.curl.yaml
	uv run python -m src --config test/configs/config.shell.yaml
	uv run python -m src --config test/configs/config.git.yaml
	uv run python -m src --config test/configs/config.wget.yaml

run-wget:
	uv run python -m src --config test/configs/config.wget.yaml

run: run-configs

run-all: run-configs

all: test-all run-all

clean:
	rm -rf downloads download-test
