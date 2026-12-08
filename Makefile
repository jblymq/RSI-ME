# Makefile — 一键门禁（对齐 magpie：快套件阻塞合入，全量发布前跑）

PY ?= python3
AWA := $(PY) skill/ai-work-archive/scripts/awa.py

.PHONY: check check-full lint probe status clean

check:
	$(PY) -m pytest tests -q
	$(AWA) lint

check-full: check
	$(AWA) probe --out .awa-probe

lint:
	$(AWA) lint

probe:
	$(AWA) probe --out .awa-probe

status:
	$(AWA) status

clean:
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
	rm -rf .pytest_cache .awa-probe
