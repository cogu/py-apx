Development
===========

This guide covers setting up a contributor environment for **py-apx**, running the test and static-analysis suites,
validating examples, building documentation locally, and checking distribution packages.

Editable Setup
--------------

Create a virtual environment, install the required ``v0.5.x`` dependencies (see :doc:`installation`), and install
``py-apx`` in editable mode with the ``crypto``, ``dev``, and ``docs`` extras:

.. code-block:: bash

   python3 -m venv .venv
   source .venv/bin/activate   # Windows PowerShell: .\.venv\Scripts\Activate.ps1
   python -m pip install --upgrade pip setuptools

   pip install "cfile @ git+https://github.com/cogu/cfile.git@v0.5.4"
   pip install "autosar @ git+https://github.com/cogu/autosar.git@v0.5.16"
   pip install --editable ".[crypto,dev,docs]"

Running Tests
-------------

Unit tests (``unittest``)
~~~~~~~~~~~~~~~~~~~~~~~~~

On Linux / macOS:

.. code-block:: bash

   ./run_tests.sh

On Windows:

.. code-block:: powershell

   .\run_tests.cmd

Or invoke ``unittest`` directly:

.. code-block:: bash

   python -m unittest discover -v -s tests -p "test_*.py"

Full test suite including integration tests (``pytest``)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: bash

   pytest

Integration tests under ``tests/integration/`` exercise live ``apx-server`` communication automatically when
``apx-server`` (from `c-apx <https://github.com/cogu/c-apx>`_) is available on ``PATH``.

Code Quality & Type Checking
----------------------------

Flake8
~~~~~~

On Linux / macOS:

.. code-block:: bash

   ./run_flake.sh

On Windows:

.. code-block:: powershell

   .\run_flake.cmd

Or run directly:

.. code-block:: bash

   flake8 --max-line-length=120 --extend-ignore=D107,D200,D205,D400,D401 src
   flake8 --max-line-length=120 --extend-ignore=D101,D102,D107,D200,D205,D400,D401,E402 tests
   flake8 --max-line-length=120 --extend-ignore=D107,D200,D205,D400,D401 examples
   flake8 --max-line-length=120 --extend-ignore=D107,D200,D205,D400,D401 dev_utils

Pylint
~~~~~~

.. code-block:: bash

   pylint src

Type Checking (pyrefly)
~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: bash

   ./run_pyrefly.sh

Validating Examples
-------------------

Verify that all documentation scripts, example nodes, and checked-in generated C snapshots stay up to date:

On Linux / macOS:

.. code-block:: bash

   ./validate_examples.sh

On Windows:

.. code-block:: powershell

   .\validate_examples.cmd

Building the Documentation
--------------------------

Build the Sphinx HTML documentation once (failing on warnings with ``-E -W``):

.. code-block:: bash

   python -m sphinx -b html -E -W docs docs/_build/html

To rebuild automatically when documentation files change and preview locally with live reload:

.. code-block:: bash

   sphinx-autobuild docs docs/_build/html

The preview server listens on ``http://127.0.0.1:8000`` by default. Press ``Ctrl+C`` to stop it.

Building a Distribution Package
-------------------------------

.. code-block:: bash

   python -m build
   twine check dist/*
