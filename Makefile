PY ?= python3
export PYTHONPATH := src
export PYTHONHASHSEED := 0

.PHONY: run test bench docker-run docker-test clean

# One command: generate 20k synthetic calls, audit them, score vs ground truth, write reports to ./out
run:
	$(PY) -m voiceaudit demo --calls 20000 --out-dir out

test:
	$(PY) -m pytest -q

# Full 100,000-call "one day of traffic" benchmark (~3 min on 1 vCPU)
bench:
	$(PY) -m voiceaudit bench --calls 100000

docker-run:
	docker build -t voiceaudit . && docker run --rm voiceaudit

docker-test:
	docker build --target test -t voiceaudit-test . && docker run --rm voiceaudit-test

clean:
	rm -rf out .pytest_cache; find . -name __pycache__ -type d -prune -exec rm -rf {} +
