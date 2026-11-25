# Mirrors the CLI for Mac/Linux. On Windows, run: python -m pipeline <command>
PY ?= python

.PHONY: help validate status smoke setup keys costs direct characters narration subtitles radio-cut music keyframes shots assemble film test

help:
	$(PY) -m pipeline --help
validate status smoke setup keys costs direct characters narration subtitles radio-cut music keyframes shots assemble film:
	$(PY) -m pipeline $@ $(ARGS)
test:
	$(PY) -m pytest -q

studio:
	$(PY) app.py
