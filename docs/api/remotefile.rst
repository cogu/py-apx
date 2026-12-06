RemoteFile v1.1 (``apx.remotefile``)
====================================

The ``apx.remotefile`` package implements the RemoteFile v1.1 wire protocol, virtual file map, and decoupled :class:`~apx.remotefile.file_manager.FileManager` state machine.

Wire Protocol
-------------

.. autoclass:: apx.remotefile.protocol.Greeting
   :members:

.. autoclass:: apx.remotefile.protocol.AddressHeader
   :members:

.. autoclass:: apx.remotefile.protocol.FileInfo
   :members:

.. autoclass:: apx.remotefile.protocol.FileType
   :members:
   :undoc-members:

.. autoclass:: apx.remotefile.protocol.DigestType
   :members:
   :undoc-members:

.. autoclass:: apx.remotefile.protocol.CmdType
   :members:
   :undoc-members:

.. autofunction:: apx.remotefile.protocol.encode_command

.. autofunction:: apx.remotefile.protocol.decode_command

.. autofunction:: apx.remotefile.protocol.encode_message

.. autofunction:: apx.remotefile.protocol.decode_frame

Virtual Files & File Manager
----------------------------

.. autoclass:: apx.remotefile.file.File
   :members:

.. autoclass:: apx.remotefile.file_map.FileMap
   :members:

.. autoclass:: apx.remotefile.file_manager.FileManager
   :members:
