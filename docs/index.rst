py-apx
======

Welcome to the documentation for **py-apx**, the official Python 3
implementation of APX (AUTOSAR Port eXchange).

APX is a framework and protocol for exchanging AUTOSAR signal data with
non-AUTOSAR applications. The py-apx package provides tools for defining APX
nodes and ports, parsing APX definitions, importing AUTOSAR software components,
generating static C APX nodes for ``c-apx``, serializing signal data, and
running live Python APX clients.

Getting Started
---------------

* See :doc:`installation` to install ``py-apx v0.5.x`` and its CLI tools
  (``apx-gen``, ``apx-size``, ``apx-transform``).
* Start with :doc:`node` to learn how to create APX nodes, data types, and
  ports programmatically.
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

   installation
   node
   generator
   development
   api/index
