PYTHON := python3

.PHONY: simulate verify bash-check compile clean

simulate:
	$(PYTHON) experiments/scale_simulator.py --output-dir docs/assets/simulator

compile:
	$(PYTHON) -m compileall apps experiments

bash-check:
	bash -n scripts/bootstrap_cluster.sh
	bash -n scripts/fault_injection.sh

verify: simulate compile bash-check

clean:
	rm -f docs/assets/simulator/*.csv docs/assets/simulator/*.svg
