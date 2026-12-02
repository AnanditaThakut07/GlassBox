PY ?= .venv/bin/python

.PHONY: setup test data train replay seed api clean

setup:            ## create venv and install dependencies
	python3.11 -m venv .venv
	$(PY) -m pip install -U pip
	$(PY) -m pip install -r requirements.txt -e .

test:             ## run the test suite
	$(PY) -m pytest

data:             ## generate the synthetic multi-source lending world
	$(PY) -m glassbox.world.generator

train:            ## train the risk model on the historical book
	$(PY) -m glassbox.model.train

replay:           ## 18-month time replay: static vs learning engine -> docs/results.md
	$(PY) -m glassbox.learning.replay

seed:             ## seed the website: decision history, learned state, demo cases
	$(PY) -m glassbox.api.seed

api:              ## serve the website + API on :8000 (API docs at /docs)
	$(PY) -m uvicorn glassbox.api.main:app --reload --port 8000

clean:            ## remove generated data and artifacts
	rm -rf data/generated artifacts/*
	touch artifacts/.gitkeep
