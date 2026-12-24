def pytest_configure(config):
    # A pre-existing module (tests/test_colors.py) fails at import; don't let
    # that abort the whole session so the other test files still run.
    config.option.continue_on_collection_errors = True
