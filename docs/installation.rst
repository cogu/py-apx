Installation
============

This guide covers installing **py-apx v0.5.x**, its required development-track dependencies, and optional extras for
signing, development, and documentation builds.

Requirements
------------

* **Python**: 3.11 or newer
* **cfile**: ``>= 0.5.4`` (`github.com/cogu/cfile <https://github.com/cogu/cfile>`_)
* **autosar**: ``>= 0.5.16`` (`github.com/cogu/autosar <https://github.com/cogu/autosar>`_)
* **cryptography** *(optional)*: required only for build-time ECDSA P-256 signing (``apx-gen --sign-key`` or
  :func:`apx.generator.sign_definition_ecdsa_p256`)

Version Tracks
--------------

``py-apx`` uses odd/even minor versioning aligned with ``autosar`` and ``cfile``:

.. list-table::
   :header-rows: 1
   :widths: 15 15 15 20 35

   * - ``py-apx``
     - ``autosar``
     - ``cfile``
     - Status
     - Distribution
   * - ``v0.4.x``
     - ``v0.4.x``
     - ``v0.4.x``
     - Stable (legacy)
     - Published on PyPI (``pip install py-apx``)
   * - ``v0.5.x``
     - ``v0.5.x``
     - ``v0.5.x``
     - Development
     - GitHub tags / local checkouts only
   * - ``v0.6.x``
     - ``v0.6.x``
     - ``v0.6.x``
     - Planned
     - Next stable PyPI release

.. note::

   Because ``v0.5.x`` packages are not uploaded to PyPI, running ``pip install py-apx`` installs the legacy ``v0.4.x``
   release. Always install ``cfile``, ``autosar``, and ``py-apx`` from GitHub (or local clones) in dependency order
   when using ``v0.5.x``.

Installing from GitHub
----------------------

Create and activate a virtual environment, then install ``cfile``, ``autosar``, and ``py-apx`` in order.

Linux / macOS
~~~~~~~~~~~~~

.. code-block:: bash

   python3 -m venv .venv
   source .venv/bin/activate
   python -m pip install --upgrade pip setuptools

   pip install "cfile @ git+https://github.com/cogu/cfile.git@v0.5.4"
   pip install "autosar @ git+https://github.com/cogu/autosar.git@v0.5.16"
   pip install "py-apx @ git+https://github.com/cogu/py-apx.git@v0.5.7"

Windows (PowerShell)
~~~~~~~~~~~~~~~~~~~~

.. code-block:: powershell

   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install --upgrade pip setuptools

   pip install "cfile @ git+https://github.com/cogu/cfile.git@v0.5.4"
   pip install "autosar @ git+https://github.com/cogu/autosar.git@v0.5.16"
   pip install "py-apx @ git+https://github.com/cogu/py-apx.git@v0.5.7"

Optional ECDSA P-256 Signing Support
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

To enable build-time definition signing (``apx-gen --sign-key``), install ``cryptography`` alongside ``py-apx``:

.. code-block:: bash

   pip install cryptography

When installing from a local checkout, you can instead use the ``[crypto]`` extra (``pip install ".[crypto]"``).

Installing from Local Checkouts
-------------------------------

If you prefer local clones (for offline work or modifying dependencies side by side), clone each repository at its
matching tag and install them in dependency order inside your activated virtual environment:

.. code-block:: bash

   pip install /path/to/cfile
   pip install /path/to/autosar
   pip install /path/to/py-apx

For editable contributor installs with linting, type checking, test, and documentation tools, see :doc:`development`.

Optional Extras
---------------

When installing from a local checkout of ``py-apx``, the following optional extras are available in ``pyproject.toml``:

* ``crypto``: Installs ``cryptography`` for ECDSA P-256 definition signing and verification.
* ``dev``: Installs ``pytest``, ``flake8``, ``pylint``, ``pyrefly``, ``build``, and ``twine``.
* ``docs``: Installs ``sphinx``, ``furo``, ``myst-parser``, ``sphinxcontrib-mermaid``, and ``sphinx-autobuild``.

Extras can be combined as needed, for example:

.. code-block:: bash

   pip install -e ".[crypto,dev,docs]"

Verifying the Installation
--------------------------

Confirm that the package and installed CLI tools are available on your ``PATH``:

.. code-block:: bash

   python -c "import apx; print(apx.__version__)"
   apx-gen --version
   apx-size --version
   apx-transform --version

Legacy v0.4.x Installation
--------------------------

If you need the legacy ``APX/1.2`` / ``RemoteFile v1.0`` API, install ``v0.4.x`` directly from PyPI:

.. code-block:: bash

   pip install py-apx

Legacy documentation is hosted at `py-apx.readthedocs.io/en/maintenance-0.4
<https://py-apx.readthedocs.io/en/maintenance-0.4/>`_.
