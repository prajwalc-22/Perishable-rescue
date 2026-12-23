.PHONY: setup test demo dbdemo graph bench reset

setup:        ## install Python deps, create the database, load schema + seed data
	pip install -r requirements.txt
	python -m db.setup

reset:        ## fresh database
	python -m db.setup

test:         ## 69 tests: algorithms, trigger, constraints, concurrency
	python -m pytest tests -q

demo:         ## 2-3 minute narrated end-to-end demo
	python cli.py simulate

dbdemo:       ## triggers, constraints, row locking, window queries
	python cli.py db-demo

graph:        ## writes out/graph.html
	python cli.py export-graph

bench:        ## writes docs/sample_output/bench.md
	python -m bench.bench
