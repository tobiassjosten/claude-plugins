.PHONY: check validate names test

# Everything a change must pass. CI runs the same targets, the tests on
# Python 3.9 in a container.
check: validate names test

validate:
	claude plugin validate .
	@for plugin in plugins/*/; do echo "claude plugin validate $$plugin"; claude plugin validate "$$plugin" || exit 1; done

names:
	python3 scripts/check-names.py

test:
	@echo "unittest scripts/tests"; python3 -m unittest discover -q -s scripts/tests
	@for tests in plugins/*/tests; do echo "unittest $$tests"; (cd "$$tests" && python3 -m unittest discover -q) || exit 1; done
	@for suite in plugins/*/tests/*.test.sh; do [ -e "$$suite" ] || continue; echo "sh $$suite"; sh "$$suite" || exit 1; done
