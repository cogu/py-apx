Core API & Base Types
======================

Top-Level Convenience Classes
-----------------------------

These classes provide the primary user-facing API for defining APX nodes and ports programmatically.

.. autoclass:: apx.base.Node
   :members:
   :show-inheritance:

.. autoclass:: apx.base.Port
   :members:
   :show-inheritance:

.. autoclass:: apx.base.RequirePort
   :members:
   :show-inheritance:

.. autoclass:: apx.base.ProvidePort
   :members:
   :show-inheritance:

.. autoclass:: apx.base.DataType
   :members:
   :show-inheritance:

Writer
------

.. autoclass:: apx.writer.Writer
   :members:
   :show-inheritance:

.. autofunction:: apx.writer.upgrade_v12_text

.. autofunction:: apx.writer.upgrade_v12_file

Node Transformations
--------------------

.. autofunction:: apx.transform.mirror_node

.. autofunction:: apx.transform.join_nodes

.. autofunction:: apx.transform.split_node

.. autofunction:: apx.transform.collect_referenced_data_types

.. autofunction:: apx.transform.parse_port_name_list

AUTOSAR SWC Import
------------------

.. autofunction:: apx.autosar.import_swc

.. autofunction:: apx.autosar.from_component_model

Base Enumerations & Types
-------------------------

.. autoclass:: apx.base.PortType
   :members:
   :undoc-members:

.. autoclass:: apx.base.TypeCode
   :members:
   :undoc-members:

.. autoclass:: apx.base.SizeType
   :members:
   :undoc-members:

.. autoclass:: apx.base.Result
   :members:
   :undoc-members:
