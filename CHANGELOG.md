# Changelog

All notable changes to `py-apx` from `v0.5.0` onward are documented in this file.
For legacy `v0.4.x` releases, see the `maintenance/0.4` branch.

## [Unreleased]

Introduces the initial static C APX node code generator (`apx.generator`) targeting `apx/static_node.h` in
`c-apx` (`v0.5.0+`).

### Added

* **Static C Node Code Generator (`apx.generator`)**:
  * `NodeGenerator`, `TypeHeaderGenerator`, `GeneratorConfig`, `GeneratedFiles`, `make_capx_style`,
    `build_static_node_model`, `ResolvedStaticNode`, `ResolvedScalarPort`, `LimitMacros`, `ScalarWireSpec`, and
    `format_c_integer_literal` (with `NodeGenerator`, `TypeHeaderGenerator`, `GeneratorConfig`, and
    `GeneratedFiles` re-exported at top level in `apx`).
  * Generates `ApxNode_<Name>.h`, `ApxNode_<Name>.c`, and (when explicit data types or range limits are present, or
    `create_port_types=True`) `<Name>_Types.h` for single-port scalar static nodes (`c`, `C`, `s`, `S`, `l`, `L`,
    `q`, `Q`, `b`, `B`), supporting both inline port signatures and `T"..."` data type references, `(min, max)`
    range-limit macros, symmetric `APX_VALUE_RANGE_ERROR` runtime validation, and VM-packed
    `m_provide_init_data` / `m_require_init_data` byte initializers.
  * Supports split `include_dir` / `src_dir` layouts, shared custom `types_header_name`, `create_port_types`, and
    `omit_zero_init_data`.
  * Self-contained unit and C compilation/execution test suite plus checked-in generator examples under
    `examples/generator/`.

## [v0.5.0] - 2026-12-12

Complete ground-up rewrite of `py-apx` targeting APX IDL v1.3, APX VM v2.1, and RemoteFile v1.1.
This release introduces a modernized, decoupled Python 3.10+ API and is incompatible with the legacy `v0.4.x` API.

### Added

* **Core Model & IDL Parser/Writer (`apx.base`, `apx.model`, `apx.parser`, `apx.writer`)**:
  * Semantic model for APX nodes, data types, ports, data elements, value tables, and rational scaling (`Node`,
    `DataType`, `RequirePort`, `ProvidePort`, `DataElement`) using `Enum` type/result codes and structured
    exceptions (`apx.exception`).
  * Full APX IDL v1.3 parser (`NodeParser`, `SignatureParser`, `AttributeParser`) supporting scalars, value
    limits, fixed and dynamic arrays, ASCII/UTF-8 strings (`a`/`A`), records, type references, initial values,
    queued ports, value tables, and rational scaling.
  * `Writer` for serializing base and model nodes to APX IDL text (`APX/1.3` and `APX/1.2`), including compact
    type-reference output.
  * Legacy `APX/1.2` compatibility inspection and migration helpers (`inspect_v12_text`, `upgrade_v12_node`,
    `UpgradeReport`, `UpgradeIssue`) to detect non-ASCII `a` -> `A` string initializers and legacy `u`/`U`
    type codes, with optional auto-upgrade to `APX/1.3`.
* **Bytecode Compiler & Virtual Machine (`apx.vm`)**:
  * APX VM v2.1 bytecode compiler (`Compiler`), program encoding/decoding (`program`), binary `Serializer` and
    `Deserializer`, and `VirtualMachine` execution engine for packing/unpacking scalars, arrays, dynamic arrays,
    strings, and nested records with range checking.
* **Wire Framing & RemoteFile v1.1 Protocol (`apx.numheader`, `apx.remotefile`)**:
  * `NumHeader16` and `NumHeader32` message framing (`apx.numheader`).
  * RemoteFile v1.1 (`RMFP/1.1`) wire codecs (`Greeting`, `AddressHeader`, `FileInfo`, and control commands
    including `PublishFile`, `RevokeFile`, `OpenFile`, `CloseFile`, `AcceptHeader`, `Ack`, `Nack`, `Ping`, and
    `Heartbeat`).
  * Decoupled virtual file layer (`File`, `FileMap`, `FileManager`) implementing APX virtual file address areas
    (`.out`, `.in`, `.apx`, `.cout`, `.cin`), message fragmentation/reassembly, and `NACK` error handling.
* **Node Runtime & Transports (`apx.runtime`, `apx.transport`)**:
  * Runtime binding (`NodeManager`, `NodeInstance`, `PortInstance`, `NodeData`, `BytePortMap`) connecting
    compiled pack/unpack VM programs to virtual file buffers and tracking `.cin`/`.cout` port connection counts.
  * Abstract `Connection` interface, threaded `TcpConnection` and `UnixConnection` transports with optional
    auto-reconnect (`ReconnectConfig`), and in-memory `TestConnection` for deterministic unit testing.
* **High-Level `Client` API (`apx.client`)**:
  * Synchronous `Client` with context-manager support, `attach_node()` / `create_node()`, `connect_tcp()` /
    `connect_unix()`, `read()` / `write()` by port name, port object, or port ID, O(1) port-ID callback dispatch
    (`set_port_callbacks`, `on_port`, `on_data`), lifecycle hooks (`on_connected`, `on_disconnected`, `on_error`),
    and `.cin`/`.cout` connection-count helpers (`get_port_count`, `is_port_connected`, `on_port_count`,
    `wait_for_port`).
* **Utilities, Documentation & Test Suite**:
  * CLI scripts in `util/` (`apx_size.py`, `apx_compact.py`, `apx_normalize.py`, `apx_upgrade.py`,
    `apx_join.py`, `apx_mirror.py`).
  * Sphinx documentation (`docs/`) and runnable examples (`examples/simple_client.py`, `docs/examples/`).
  * `unittest` unit test suite and `pytest` end-to-end TCP/UNIX integration test suite (supporting both an
    in-process mock server and an external `apx-server`).

### Changed

* Rewrote the entire package with snake_case naming, `Enum` constants, full type annotations, and a decoupled
  subsystem layout; requires Python 3.10+.
* Wire communication exclusively targets `RMFP/1.1` and `APX/1.3` (legacy `APX/1.2` definitions are handled at
  the parser/tooling level via inspection and upgrade helpers rather than on the wire).

### Removed

* Dropped `RemoteFile v1.0` wire protocol support by design. Users who need to interface with older
  `RemoteFile v1.0` APX servers should continue using `py-apx` `v0.4.6` (maintained on the `maintenance/0.4`
  branch).

### Known Limitations

* Code generation and AUTOSAR/C toolchain components are not yet implemented in `v0.5.0` and are planned for
  upcoming `v0.5.x` releases.
* Optional protocol extensions not yet implemented in `v0.5.0`: definition compression, signed definitions,
  `FileStream`, server monitoring/logging (`.apxlog`), and TLS transport.
