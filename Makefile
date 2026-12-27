.PHONY: setup run test pipeline profile sample clean

setup:
	python3 -m venv .venv
	.venv/bin/pip install --upgrade pip
	.venv/bin/pip install -r requirements.txt

run:
	.venv/bin/streamlit run app.py

test:
	.venv/bin/python -m pytest -q

sample:
	.venv/bin/python scripts/generate_sample_data.py

profile:
	.venv/bin/python scripts/profile_dataset.py

pipeline:
	.venv/bin/python scripts/run_pipeline.py --input data/sample_transactions.csv --output results.csv

clean:
	rm -rf .pytest_cache __pycache__ */__pycache__ */*/__pycache__
