Transports (``apx.transport``)
==============================

The ``apx.transport`` package provides the abstract :class:`~apx.transport.base.Connection` interface, threaded TCP and UNIX domain socket connections with optional automatic reconnect, and an in-memory :class:`~apx.transport.test_connection.TestConnection` for unit tests.

.. autoclass:: apx.transport.base.Connection
   :members:

.. autoclass:: apx.transport.socket.ReconnectConfig
   :members:

.. autoclass:: apx.transport.socket.SocketConnection
   :members:
   :show-inheritance:

.. autoclass:: apx.transport.socket.TcpConnection
   :members:
   :show-inheritance:

.. autoclass:: apx.transport.socket.UnixConnection
   :members:
   :show-inheritance:

.. autoclass:: apx.transport.test_connection.TestConnection
   :members:
   :show-inheritance:
