PYTHON ?= .venv312/bin/python
IMAGE ?= yubi-p4

.PHONY: run run-local run-offline run-amd64 test test-local test-docker bench sample verify clean

RUN_ARGS = --rm --user "$$(id -u):$$(id -g)" -v "$(CURDIR)/artifacts:/app/artifacts"

run:
	mkdir -p artifacts
	docker build -t $(IMAGE) .
	docker run $(RUN_ARGS) $(IMAGE)

run-local:
	mkdir -p artifacts
	$(PYTHON) -m src.cli demo --calls 1000 --out artifacts

run-offline:
	mkdir -p artifacts
	docker build -t $(IMAGE) .
	docker run --network none $(RUN_ARGS) $(IMAGE)

run-amd64:
	mkdir -p artifacts
	docker buildx build --platform linux/amd64 -t $(IMAGE)-amd64 --load .
	docker run --rm --platform linux/amd64 --user "$$(id -u):$$(id -g)" \
		-v "$(CURDIR)/artifacts:/app/artifacts" $(IMAGE)-amd64

test: test-docker

test-local:
	$(PYTHON) -m pytest -q

test-docker:
	docker build --build-arg INSTALL_DEV=1 -t $(IMAGE)-test .
	docker run --rm $(IMAGE)-test python -m pytest -q

bench:
	mkdir -p artifacts
	docker build -t $(IMAGE) .
	docker run $(RUN_ARGS) $(IMAGE) python -m src.cli bench --calls 100000 --json artifacts/bench.json

sample:
	$(PYTHON) -m src.simulator.generate --calls 1000 --out data/sample

verify:
	docker run --rm -v "$(CURDIR)/artifacts:/app/artifacts" $(IMAGE) python -m src.cli verify --db artifacts/audit.db

clean:
	rm -rf artifacts .pytest_cache
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
