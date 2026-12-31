Introduction to APX Concepts
============================

If you are new to APX (AUTOSAR Port eXchange), this page introduces the core concepts, terminology, and virtual files
you will encounter when using **py-apx**, ``apx-size``, ``apx-gen``, and **c-apx**.

What is APX?
------------

APX is a lightweight, binary publish/subscribe protocol designed to exchange typed signal data (originally modeled
after AUTOSAR software component ports) between independent processes, machines, or microcontrollers.

Instead of hardcoding IP addresses, message IDs, or manual binary framing between every pair of applications, each
application connects to a central **APX server** and declares the signals it produces and consumes. The server matches
signals automatically by port name and forwards updates in real time.

Clients, Servers, and Nodes
---------------------------

An APX system consists of three main building blocks:

* **APX Server** (``apx-server`` from `c-apx <https://c-apx.readthedocs.io/en/latest/>`_):
  The central broker. It accepts client connections (over TCP, TLS, UNIX domain sockets, or vsock), tracks every
  connected node's ports, and routes signal updates from providers to all matching consumers.
* **APX Client**:
  An application process connected to the server — for example a C/C++ program linked against ``c-apx``
  (``apx_core``), a Python script using :class:`apx.Client`, or the interactive ``apx-node`` CLI tool.
* **APX Node**:
  A named collection of signal ports owned by a client (analogous to an AUTOSAR Software Component). A client
  typically attaches one node, though a single client connection can host multiple nodes if needed.

.. mermaid::

   flowchart LR
       ClientA["Client A (TempSensor)<br/>Provide: AmbientTemp"]
       Server(["apx-server<br/>Routes ports by name"])
       ClientB["Client B (Dashboard)<br/>Require: AmbientTemp, EngineRpm<br/>Provide: WarningActive"]

       ClientA -- "AmbientTemp" --> Server
       Server -- "AmbientTemp" --> ClientB

Ports and Data Types
--------------------

Every node declares its external interface using three kinds of elements:

* **Provide Port (``P``)**:
  An *output* port — data produced by this node and sent to the APX server.
* **Require Port (``R``)**:
  An *input* port — data consumed by this node and delivered by the APX server whenever a connected provider updates
  it.
* **Data Type (``T``)**:
  A reusable named type definition (scalar integer with optional limits, boolean, string, fixed or dynamic array,
  record/struct, or value table) that one or more ports can reference.

When Node A has a Provide Port named ``AmbientTemp`` and Node B has a Require Port named ``AmbientTemp`` with a
compatible data signature, ``apx-server`` automatically connects them. Neither client needs to know the other's
network address, startup order, or implementation language.

The ``.apx`` Definition File
----------------------------

Each APX node is described by a compact, plain-text interface definition file with the ``.apx`` extension, written in
**APX IDL v1.3**.

Here is a complete example, ``Dashboard.apx``:

.. code-block:: text

   APX/1.3
   N"Dashboard"
   T"AmbientTemp_t"c(-40,125)
   P"WarningActive"b:=false
   R"AmbientTemp"T["AmbientTemp_t"]:=20
   R"EngineRpm"S(0,20000):=0

Line by line:

* ``APX/1.3`` — Declares the APX IDL version (1.3).
* ``N"Dashboard"`` — Names this node ``Dashboard``.
* ``T"AmbientTemp_t"c(-40,125)`` — Defines a reusable signed 8-bit integer type (``c``) constrained to ``[-40, 125]``.
* ``P"WarningActive"b:=false`` — Declares a boolean (``b``) Provide Port initialized to ``false``.
* ``R"AmbientTemp"T["AmbientTemp_t"]:=20`` — Declares a Require Port referencing ``AmbientTemp_t``, initialized to
  ``20``.
* ``R"EngineRpm"S(0,20000):=0`` — Declares an unsigned 16-bit integer (``S``) Require Port constrained to
  ``[0, 20000]``, initialized to ``0``.

Common scalar type codes use lowercase for signed integers and uppercase for unsigned integers:

.. list-table::
   :header-rows: 1
   :widths: 15 25 60

   * - Code
     - C Type
     - Meaning
   * - ``c`` / ``C``
     - ``int8_t`` / ``uint8_t``
     - 8-bit signed / unsigned integer
   * - ``s`` / ``S``
     - ``int16_t`` / ``uint16_t``
     - 16-bit signed / unsigned integer (little-endian on wire)
   * - ``l`` / ``L``
     - ``int32_t`` / ``uint32_t``
     - 32-bit signed / unsigned integer (little-endian on wire)
   * - ``q`` / ``Q``
     - ``int64_t`` / ``uint64_t``
     - 64-bit signed / unsigned integer (little-endian on wire)
   * - ``b``
     - ``bool``
     - 1-byte boolean (``0`` / ``false`` or ``1`` / ``true``)
   * - ``B``
     - ``uint8_t``
     - Raw byte (commonly used as byte arrays ``B[N]`` or ``B[N*]``)
   * - ``a[N]`` / ``A[N]``
     - ``char[N + 1]``
     - Fixed-length ASCII/Latin-1 (``a``) or UTF-8 (``A``) string; add ``*`` (``A[N*]``) for dynamic length
   * - ``{...}``
     - ``struct``
     - Record grouping named fields (for example ``{"X"s"Y"s}``)

For programmatic node construction in Python, see :doc:`node`. For the complete formal grammar, see the
`APX IDL v1.3 Specification <https://apx.readthedocs.io/en/latest/specifications/idl/apx_idl_13.html>`_.

Virtual Files: ``.apx``, ``.out``, ``.in``, ``.cout``, and ``.cin``
-------------------------------------------------------------------

Under the hood, APX runs on the **RemoteFile** protocol. Rather than sending ad-hoc RPC messages, a client and the
server synchronize up to **five virtual memory-mapped files** per node:

.. mermaid::

   flowchart LR
       Client["APX Client<br/>(Node: Dashboard)"]
       Server(["apx-server"])

       Client -- "Dashboard.apx<br/>Dashboard.out" --> Server
       Server -- "Dashboard.in<br/>Dashboard.cout<br/>Dashboard.cin" --> Client

.. list-table::
   :header-rows: 1
   :widths: 16 18 66

   * - Virtual File
     - Direction
     - Purpose
   * - ``<Node>.apx``
     - Client -> Server
     - The node's ``APX/1.3`` definition text (optionally zlib-compressed and/or ECDSA P-256 signed). Sent when the
       client connects so the server learns all ports, types, byte offsets, and default initial values.
   * - ``<Node>.out``
     - Client -> Server
     - Packed binary buffer holding the current values of all **Provide Ports** (``P``), concatenated in port order.
       Only created if the node has at least one provide port. When your code writes a port, only the modified bytes
       are transmitted to the server.
   * - ``<Node>.in``
     - Server -> Client
     - Packed binary buffer holding the current values of all **Require Ports** (``R``), concatenated in port order.
       Only created if the node has at least one require port. Whenever a connected provider writes a new value, the
       server updates the corresponding bytes in this node's ``.in`` buffer.
   * - ``<Node>.cout``
     - Server -> Client
     - **Provide-port connection counts** (*count out*): one 16-bit unsigned integer (2 bytes) per provide port
       reporting how many require ports across other nodes are currently subscribed to that output.
   * - ``<Node>.cin``
     - Server -> Client
     - **Require-port connection counts** (*count in*): one 16-bit unsigned integer (2 bytes) per require port
       reporting how many provide ports are currently supplying that input.

Why ``.cin`` and ``.cout`` Matter
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Every port has a default initial value declared in the ``.apx`` file (such as ``:=0`` or ``:=20``). Without
connection counts, a consumer reading ``EngineRpm == 0`` could not tell whether the engine is genuinely stopped or no
provider is connected yet.

* When a require port's ``.cin`` count is ``0``, no provider is connected and the port holds its default initial value.
  Once a provider attaches, ``.cin`` becomes ``1`` (or higher if multiple providers exist).
* When a provide port's ``.cout`` count is ``0``, no other node is listening to that output — useful if you want to
  skip expensive sensor polling or formatting until a consumer connects.

Both :class:`apx.Client` (``client.is_port_connected(...)`` / ``client.get_port_connection_count(...)``) and generated
static C nodes (``ApxNode_IsConnected_<Node>_<Port>()``) expose ``.cin`` and ``.cout`` directly.

Reading ``apx-size`` Output
---------------------------

The ``apx-size`` CLI calculates the exact byte size of all five virtual files for any ``.apx`` definition before you
generate code or deploy a node. Running ``apx-size`` on the ``Dashboard.apx`` example above prints:

.. code-block:: text

   Dashboard.apx

   Definition
     Uncompressed(.apx):  136 bytes
     Compressed(.apx):    119 bytes (88%)

   Data
     Input(.in):            3 bytes
     Output(.out):          1 byte

   Port count
     Input(.cin):           4 bytes (2 ports)
     Output(.cout):         2 bytes (1 port)

How to interpret each section:

* **Definition**:
  ``Uncompressed(.apx)`` is the logical UTF-8 size of the ``Dashboard.apx`` definition. ``Compressed(.apx)`` shows its
  zlib-compressed size and ratio so you can judge whether pre-compression (``apx-gen --compress``) saves meaningful
  ROM space (small nodes gain little; large automotive nodes often shrink by 60--80%).
* **Data**:
  ``Input(.in)`` is ``3 bytes``: ``AmbientTemp`` (1-byte ``int8_t``) + ``EngineRpm`` (2-byte ``uint16_t``).
  ``Output(.out)`` is ``1 byte``: ``WarningActive`` (1-byte ``bool``).
* **Port count**:
  Each port count entry is a 2-byte ``uint16_t``, so 2 require ports use ``4 bytes`` in ``.cin`` and 1 provide port
  uses ``2 bytes`` in ``.cout``.

Dynamic Clients vs. Static Clients
----------------------------------

APX supports two client execution models that share the exact same wire protocol and can talk to each other
transparently through ``apx-server``:

* **Dynamic clients** (``py-apx`` :class:`apx.Client`, or ``c-apx`` ``apx-node`` / ``apx_client_build_node``):
  Parse the ``.apx`` definition at startup and execute small APX VM bytecode programs to pack and unpack ``.out`` and
  ``.in`` buffers. Ideal for Python automation, test harnesses, diagnostics, and rapid prototyping.
* **Static C clients** (``apx-gen`` + ``c-apx`` ``apx_core``):
  Compile the ``.apx`` definition at build time into strongly typed C headers and source files
  (``ApxNode_<Name>.h`` / ``.c``) with fixed ``.out`` / ``.in`` byte offsets, range and length validation, and zero
  runtime parser or VM overhead. Ideal for production C/C++ services and embedded targets.

Where to Go Next
----------------

* :doc:`installation` — Install ``py-apx`` and its CLI tools (``apx-gen``, ``apx-size``, ``apx-transform``).
* :doc:`node` — Build ``.apx`` nodes, data types, and ports programmatically in Python.
* :doc:`generator` — Generate static C APX nodes with ``apx-gen`` and integrate them with CMake and ``c-apx``.
* `APX Specifications <https://apx.readthedocs.io/en/latest/specifications/specifications.html>`_ — Full normative
  specifications for APX IDL v1.3, APX VM v2.1, and RemoteFile v1.1.
