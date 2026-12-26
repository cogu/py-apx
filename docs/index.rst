py-apx
======

Welcome to the documentation for **py-apx**, the official Python 3
implementation of APX (AUTOSAR Port eXchange).

APX is a framework and protocol for exchanging AUTOSAR signal data with
non-AUTOSAR applications. The py-apx package provides tools for defining APX
nodes and ports, parsing APX definitions, serializing signal data, and executing
APX virtual machine programs.

Getting Started
---------------

Start with :doc:`node` to learn how to create APX nodes, data types, and ports
programmatically, or see :doc:`generator` to generate static C99 APX nodes and
integrate ``apx-gen`` into CMake builds.

Project Links
-------------

* `Source code on GitHub <https://github.com/cogu/py-apx>`_
* `APX project documentation <https://apx.readthedocs.io/en/latest/>`_

.. toctree::
   :hidden:
   :maxdepth: 2

   node
   generator
   api/index

