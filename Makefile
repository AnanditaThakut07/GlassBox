PY ?= .venv/bin/python

.PHONY: setup test data train replay api app clean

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

clean:            ## remove generated data and artifacts
	rm -rf data/generated artifacts/*
	touch artifacts/.gitkeep
