Virtual Machine (``apx.vm``)
==============================

The ``apx.vm`` package provides a bytecode compiler, virtual machine executor, binary serializer/deserializer, and program encoder/decoder for APX VM bytecodes.

Compiler
--------

.. autoclass:: apx.vm.compiler.Compiler
   :members:
   :show-inheritance:

Virtual Machine
---------------

.. autoclass:: apx.vm.machine.VirtualMachine
   :members:
   :show-inheritance:

Serializer & Deserializer
-------------------------

.. autoclass:: apx.vm.serializer.Serializer
   :members:
   :show-inheritance:

.. autoclass:: apx.vm.serializer.WriteBuffer
   :members:
   :show-inheritance:

.. autoclass:: apx.vm.deserializer.Deserializer
   :members:
   :show-inheritance:

.. autoclass:: apx.vm.deserializer.ReadBuffer
   :members:
   :show-inheritance:

Program Encoders & Decoders
---------------------------

.. autoclass:: apx.vm.program.Encoder
   :members:
   :show-inheritance:

.. autoclass:: apx.vm.program.Decoder
   :members:
   :show-inheritance:

Bytecode & Base Types
---------------------

.. autoclass:: apx.vm.base.ProgramType
   :members:
   :undoc-members:

.. autoclass:: apx.vm.base.OpCode
   :members:
   :undoc-members:

.. autoclass:: apx.vm.base.Variant
   :members:
   :undoc-members:

.. autoclass:: apx.vm.base.OperationType
   :members:
   :undoc-members:
