.PHONY: all clean run run-all run-configs run-wget
.PHONY: test test-all test-scenarios test-notifications test-notifications-live test-configs test-config-fail
.PHONY: release-clean release-check release-check-clean

all: test-all run-all

clean:
	rm -rf downloads download-test

run: run-configs

run-all: run-configs

run-configs:
	uv run python -m src --config test/configs/config.github.yaml
	uv run python -m src --config test/configs/config.curl.yaml
	uv run python -m src --config test/configs/config.shell.yaml
	uv run python -m src --config test/configs/config.git.yaml
	uv run python -m src --config test/configs/config.wget.yaml

run-wget:
	uv run python -m src --config test/configs/config.wget.yaml

test: test-core test-notifications

test-all: test-configs test-scenarios test

test-core:
	PYTHONPATH="" uv run --active python -m unittest discover -s test -t .

test-scenarios:
	uv run python -m unittest test.test_github_plugin test.test_wget_crawler_plugin

test-notifications:
	uv run python -m unittest test.test_notifications

test-notifications-live:
	RUN_LIVE_NOTIFICATIONS=1 uv run python -m unittest test.test_notifications_live

test-configs:
	uv run python -m src.config_check test/configs/config.github.yaml
	uv run python -m test.curl_test test/configs/config.curl.yaml
	uv run python -m test.shell_test test/configs/config.shell.yaml
	uv run python -m test.git_test test/configs/config.git.yaml

test-config-fail:
	uv run python -m src --config test/configs/config.fail.yaml

release-clean:
	rm -rf dist build *.egg-info src/*.egg-info

release-check:
	$(MAKE) release-clean
	UV_CACHE_DIR=./.uv-cache uv run python scripts/stamp_version.py
	uv run --with pypandoc-binary python scripts/generate_manpages.py
	uv run --with build --with twine python -m build --sdist --wheel
	uv run --with twine python -m twine check dist/*
	python scripts/check_wheel_manpages.py

release-check-clean:
	$(MAKE) release-check
	$(MAKE) release-clean
