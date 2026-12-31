Static C Node Code Generation
=============================

``py-apx`` includes a static C code generator (:mod:`apx.generator`) and
command-line tool (``apx-gen``) targeting the ``apx/static_node.h`` runtime
contract in ``c-apx`` (``v0.5.0+``).

Generated static nodes embed precomputed port layouts, VM-verified initial
buffers, typed ``ApxNode_Write_*`` / ``ApxNode_Read_*`` APIs, symmetric range /
length / RFC-3629 UTF-8 validation, optional ROM callback dispatch tables, and
optional pre-compressed / pre-signed ``APX/1.3`` definitions directly in C99
source files.

Python API Quick Start
----------------------

.. code-block:: python

   import apx

   node = apx.Node("SimpleClient")
   node.append(apx.ProvidePort("IsVehicleMoving", "b", "=0"))
   node.append(apx.RequirePort("VehicleSpeed", "S", "=0"))

   cfg = apx.GeneratorConfig(
       output_dir="generated",
       include_dir="generated/include",
       src_dir="generated/src",
       create_port_types=True,
       callbacks=apx.CallbackConfig.all(),
   )
   files = apx.NodeGenerator(cfg).generate(node)

For multi-node systems sharing common signal types, pass ``types_header_name``
and use :meth:`apx.NodeGenerator.generate_nodes` or
:meth:`apx.TypeHeaderGenerator.from_nodes` to emit a single deduplicated
``*_Types.h`` header with automatic conflict detection.

Command-Line Generator (``apx-gen``)
------------------------------------

Installing ``py-apx`` exposes the ``apx-gen`` console script (also runnable
directly from a git checkout via ``python util/apx_gen.py``):

.. code-block:: bash

   # Single node with all callbacks and split include/src layout
   apx-gen SimpleClient.apx \
       --include-dir build/gen/include \
       --src-dir build/gen/src \
       --create-port-types \
       --all-callbacks

   # Multi-node generation with a shared types header, JSON callbacks,
   # zlib-compressed ROM definitions, and ECDSA P-256 build-time signing
   apx-gen RefProvider.apx RefConsumer.apx \
       --include-dir build/gen/include \
       --src-dir build/gen/src \
       --types-header RefNodes_Types.h \
       --callbacks callbacks.json \
       --connection-count-api both \
       --compress \
       --sign-key certs/client_key.pem

Callback JSON Configuration
^^^^^^^^^^^^^^^^^^^^^^^^^^^

``--callbacks <file.json>`` accepts either a single-node callback object:

.. code-block:: json

   {
     "require_ports": ["AmbientTemp", "VehicleSpeed"],
     "provide_count": true,
     "require_count": "*",
     "on_read_error": true
   }

or a multi-node mapping keyed by APX node name:

.. code-block:: json

   {
     "RefProvider": {
       "require_ports": true,
       "provide_count": "*",
       "require_count": true
     },
     "RefConsumer": {
       "require_ports": ["AmbientTemp", "GearMode", "DiagEvent"],
       "provide_count": true,
       "require_count": "*"
     }
   }

* ``--sort``: Sort data types, provide ports, and require ports alphabetically
  by name before generating. By default, ``apx-gen`` preserves the exact order
  declared in each input ``.apx`` file.

ROM Compression and ECDSA P-256 Signing
---------------------------------------

* ``--compress`` (``GeneratorConfig.compress_definition=True``) compresses the
  canonical ``APX/1.3`` definition using Python's built-in ``zlib`` module
  (level 9) and emits ``m_compressed_definition`` with ``definition_data = NULL``.
* ``--sha256`` (``GeneratorConfig.embed_definition_sha256=True``) embeds the
  precomputed 32-byte SHA-256 digest of the logical ``.apx`` definition.
* ``--sign-key <key.pem>`` (``GeneratorConfig.sign_key_path`` /
  ``sign_key_pem``) signs the logical ``.apx`` definition with an ECDSA P-256
  private key (raw 64-byte ``r || s`` ``RMF_SIGNATURE_TYPE_ECDSA_P256``) and
  automatically embeds the SHA-256 digest. Install the optional crypto extra:

  .. code-block:: bash

     pip install "py-apx[crypto]"

Port Connection-Count API
-------------------------

Control which ``.cout`` / ``.cin`` connection-count query helpers are emitted
via ``GeneratorConfig.connection_count_api`` (or ``apx-gen
--connection-count-api <mode>``):

* ``"per_port"`` *(default)*: Emits ``ApxNode_IsConnected_<Node>_<Port>()`` and
  ``ApxNode_GetConnectionCount_<Node>_<Port>()`` for every port.
* ``"node_wide"``: Emits only two generic helpers,
  ``ApxNode_GetProvidePortConnectionCount_<Node>(apx_port_id_t)`` and
  ``ApxNode_GetRequirePortConnectionCount_<Node>(apx_port_id_t)``. Recommended
  for large nodes with dozens or hundreds of ports to avoid generating
  ``2 * N`` per-port functions.
* ``"both"``: Emits both the per-port and node-wide helpers.
* ``"none"``: Omits all per-port and node-wide port connection-count helpers
  (leaving only ``ApxNode_IsConnected_<Node>()``).

CMake Integration
-----------------

You can invoke ``apx-gen`` directly from CMake via ``add_custom_command`` so
generated C headers and sources rebuild automatically whenever ``.apx`` files
change:

.. code-block:: cmake

   find_program(APX_GEN_EXECUTABLE apx-gen REQUIRED)

   set(APX_GEN_DIR "${CMAKE_CURRENT_BINARY_DIR}/generated")
   set(APX_GEN_INC "${APX_GEN_DIR}/include")
   set(APX_GEN_SRC "${APX_GEN_DIR}/src")

   set(APX_GENERATED_FILES
     "${APX_GEN_INC}/SimpleClient_Types.h"
     "${APX_GEN_INC}/ApxNode_SimpleClient.h"
     "${APX_GEN_INC}/ApxNode_SimpleClient_Cbk.h"
     "${APX_GEN_SRC}/ApxNode_SimpleClient.c"
   )

   add_custom_command(
     OUTPUT ${APX_GENERATED_FILES}
     COMMAND "${APX_GEN_EXECUTABLE}"
       "${CMAKE_CURRENT_SOURCE_DIR}/SimpleClient.apx"
       --include-dir "${APX_GEN_INC}"
       --src-dir "${APX_GEN_SRC}"
       --create-port-types
       --all-callbacks
       --no-version
       --quiet
     DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/SimpleClient.apx"
     COMMENT "Generating static APX node SimpleClient"
     VERBATIM
   )

   add_library(apx_simple_client STATIC ${APX_GENERATED_FILES})
   target_include_directories(apx_simple_client PUBLIC "${APX_GEN_INC}")
   target_link_libraries(apx_simple_client PUBLIC apx_core)

See :doc:`api/generator` for the full Python API reference.
