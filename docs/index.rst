py-apx
======

Welcome to the documentation for **py-apx**, the official Python 3
implementation of APX (AUTOSAR Port eXchange).

Getting Started
---------------

* New to APX? Start with :doc:`concepts` for an approachable introduction to
  clients, servers, nodes, ``.apx`` files, and the ``.in`` / ``.out`` /
  ``.cin`` / ``.cout`` virtual files.
* See :doc:`installation` to install ``py-apx v0.5.x`` and its CLI tools
  (``apx-gen``, ``apx-size``, ``apx-transform``).
* See :doc:`node` to learn how to create APX nodes, data types, and ports
  programmatically in Python.
* See :doc:`generator` to generate static C APX nodes and integrate
  ``apx-gen`` into CMake builds.
* See :doc:`development` for contributor setup, tests, linting, and building
  these docs locally.

Project Links
-------------

* `Source code on GitHub <https://github.com/cogu/py-apx>`_
* `APX project documentation <https://apx.readthedocs.io/en/latest/>`_
* `c-apx documentation <https://c-apx.readthedocs.io/en/latest/>`_

.. toctree::
   :hidden:
   :maxdepth: 2

   concepts
   installation
   node
   generator
   development
   api/index
