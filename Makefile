.PHONY: deploy test

deploy:
	./scripts/deploy.sh

test:
	PYTHONPATH=lib python3 -m unittest discover -s tests -q
