"""Beancount import configuration for autobean.

Usage:
    bean-extract config.py ~/Downloads/*.csv

Note: The primary import workflow is through `abean import chase <file>`
or `abean import amex <file>`, which parses CSV directly into the domain model.
See src/importers/ for the parser implementations.
"""

CONFIG = [
    # For bean-extract workflow, register Beancount importer wrappers here.
    # See: https://beancount.github.io/docs/importing_external_data.html
    #
    # Example:
    # from src.importers.chase import ChaseImporter  # not yet wrapped for bean-extract
    # CONFIG.append(ChaseImporter())
]

