Static Node Generator (``apx.generator``)
=========================================

The ``apx.generator`` package compiles finalized APX node definitions into static C node headers and sources (``ApxNode_<Name>.h``, ``ApxNode_<Name>.c``, and optional ``<Name>_Types.h``) targeting the ``apx/static_node.h`` runtime contract in ``c-apx``, using ``autosar.model`` and ``cfile`` under the hood.

Node & Type Generators
----------------------

.. autoclass:: apx.generator.node_generator.NodeGenerator
   :members:

.. autoclass:: apx.generator.type_generator.TypeHeaderGenerator
   :members:

.. autofunction:: apx.generator.type_generator.make_include_guard

Configuration & Formatting Helpers
----------------------------------

.. autoclass:: apx.generator.config.GeneratorConfig
   :members:

.. autoclass:: apx.generator.config.GeneratedFiles
   :members:

.. autofunction:: apx.generator.config.make_capx_style

.. autofunction:: apx.generator.config.make_file_header

.. autofunction:: apx.generator.config.make_section_banner

Resolved Static Node Model
--------------------------

.. autofunction:: apx.generator.type_model.build_static_node_model

.. autofunction:: apx.generator.type_model.format_c_integer_literal

.. autoclass:: apx.generator.type_model.ResolvedStaticNode
   :members:

.. autoclass:: apx.generator.type_model.ResolvedScalarPort
   :members:

.. autoclass:: apx.generator.type_model.LimitMacros
   :members:

.. autoclass:: apx.generator.type_model.ScalarWireSpec
   :members:
