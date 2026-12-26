Static Node Generator (``apx.generator``)
=========================================

The ``apx.generator`` package compiles finalized APX node definitions into static C node headers and sources (``ApxNode_<Name>.h``, ``ApxNode_<Name>.c``, optional ``ApxNode_<Name>_Cbk.h``, and optional ``<Name>_Types.h``) targeting the ``apx/static_node.h`` runtime contract in ``c-apx``, using ``autosar.model`` and ``cfile`` under the hood.

Node, Type & Callback Generators
--------------------------------

.. autoclass:: apx.generator.node_generator.NodeGenerator
   :members:

.. autoclass:: apx.generator.type_generator.TypeHeaderGenerator
   :members:

.. autoclass:: apx.generator.callback_generator.CallbackHeaderGenerator
   :members:

.. autofunction:: apx.generator.type_generator.make_include_guard

Configuration & Formatting Helpers
----------------------------------

.. autoclass:: apx.generator.config.GeneratorConfig
   :members:

.. autoclass:: apx.generator.config.CallbackConfig
   :members:

.. autoclass:: apx.generator.config.GeneratedFiles
   :members:

.. autofunction:: apx.generator.config.make_capx_style

.. autofunction:: apx.generator.config.make_file_header

.. autofunction:: apx.generator.config.make_section_banner

Definition Packaging & CLI
--------------------------

.. autoclass:: apx.generator.packaging.PackagedDefinition
   :members:

.. autofunction:: apx.generator.packaging.compress_definition

.. autofunction:: apx.generator.packaging.compute_definition_sha256

.. autofunction:: apx.generator.packaging.sign_definition_ecdsa_p256

.. autofunction:: apx.generator.packaging.verify_definition_ecdsa_p256

.. autofunction:: apx.generator.packaging.package_definition

.. autofunction:: apx.generator.cli.load_callback_config_file

.. autofunction:: apx.generator.cli.build_arg_parser

.. autofunction:: apx.generator.cli.main

Resolved Static Node Model
--------------------------

.. autofunction:: apx.generator.type_model.build_static_node_model

.. autofunction:: apx.generator.type_model.build_shared_types_model

.. autofunction:: apx.generator.callback_generator.resolve_callbacks

.. autofunction:: apx.generator.type_model.format_c_integer_literal

.. autofunction:: apx.generator.type_model.length_prefix_spec_for

.. autoclass:: apx.generator.type_model.ResolvedStaticNode
   :members:

.. autoclass:: apx.generator.type_model.ResolvedTypesModel
   :members:

.. autoclass:: apx.generator.callback_generator.ResolvedCallbacks
   :members:

.. autoclass:: apx.generator.type_model.ResolvedPort
   :members:

.. autoclass:: apx.generator.type_model.ScalarTypeInfo
   :members:

.. autoclass:: apx.generator.type_model.StringTypeInfo
   :members:

.. autoclass:: apx.generator.type_model.FixedArrayTypeInfo
   :members:

.. autoclass:: apx.generator.type_model.DynamicArrayTypeInfo
   :members:

.. autoclass:: apx.generator.type_model.RecordTypeInfo
   :members:

.. autoclass:: apx.generator.type_model.RecordFieldInfo
   :members:

.. autoclass:: apx.generator.type_model.LimitMacros
   :members:

.. autoclass:: apx.generator.type_model.LengthMacro
   :members:

.. autoclass:: apx.generator.type_model.LengthPrefixSpec
   :members:

.. autoclass:: apx.generator.type_model.ValueTableConstant
   :members:

.. autoclass:: apx.generator.type_model.ScalarWireSpec
   :members:
