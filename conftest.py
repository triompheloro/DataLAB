# SPDX-License-Identifier: AGPL-3.0-or-later
# Shared test fixtures of the services. Loaded here rather than through a package entry point so
# that coverage, which starts before conftest files load, measures the modules they import.
pytest_plugins = (
    "datalab_common.testing",
    "datalab_common.testing_postgres",
    "datalab_common.testing_stack",
    "datalab_launcher.testing",
)
