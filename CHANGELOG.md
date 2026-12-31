# Changelog

All notable changes to `py-apx` from `v0.5.0` onward are documented in this file.
For legacy `v0.4.x` releases, see the `maintenance/0.4` branch.

## [Unreleased]

## [v0.5.7] - 2026-12-31

Preserves declared port and data-type order by default across parsing, runtime, and static C code generation
(`sort=False`), adds opt-in `apx-gen --sort`, and overhauls the README and beginner/install/developer documentation.

### Changed

* **Preserve Input Port & Type Order by Default (`sort=False`)**:
  * Changed `apx.model.Node.finalize()`, `NodeParser.loads()`, and `NodeParser.from_base_node()` to default to
    `sort=False` (matching `c-apx` and `py-apx v0.4.x`) so parsing `.apx` files, attaching live client nodes, and
    generating static C code with `apx-gen` / `NodeGenerator` preserve the declared port and type order instead of
    silently re-sorting alphabetically.
  * Explicit sorting remains the default on transformation and import workflows (`apx-transform` and
    `apx.import_autosar_swc`).

### Added

* **`apx-gen --sort`**:
  * Added an opt-in `--sort` CLI flag to `apx-gen` for sorting data types, provide ports, and require ports
    alphabetically by name before code generation.
* **Documentation**:
  * Rewrote `README.md` with working `v0.5.x` GitHub installation instructions, CLI quick start, and `apx.Client`
    example.
  * Added beginner-friendly APX concepts guide (`docs/concepts.rst`), installation guide (`docs/installation.rst`),
    and contributor guide (`docs/development.rst`).

## [v0.5.6] - 2026-12-29

Adds APX IDL v1.3 lowercase boolean literal (`false`/`true`) initializer support, the AUTOSAR SWC -> APX
importer (`apx.autosar` / `apx.import_autosar_swc`), multi-file batch support in `apx-transform`,
`connection_count_api="none"`, and automatic byte-array fallback for uncompressed definitions larger than
ISO C99's 4,095-byte string literal limit.

### Added

* **APX IDL v1.3 Boolean Literal Initializers (`false` / `true`)**:
  * Added lowercase `false` and `true` literal parsing in `AttributeParser`, strict boolean type validation in
    `DataElement` initializer derivation and VM `Serializer` packing (rejecting `bool` values on non-boolean
    types while keeping `0`/`1` valid for `b`), and `false`/`true` output in `Writer` for APX/1.3.
* **AUTOSAR SWC -> APX Node Importer (`apx.autosar` & `apx.import_autosar_swc`)**:
  * Added `apx.autosar.import_swc()`, `apx.autosar.from_component_model()`, and top-level
    `apx.import_autosar_swc(workspace, swc_ref, *, name=None, mirror=False, sort=True, ...)` accepting string
    references or `autosar` `BaseRef` wrappers and returning a finalized `apx.model.Node`.
  * Supports `ImplementationDataType` and `ApplicationDataType` (via `DataTypeMappingSet`), single-element
    (`<Port>`) and multi-element (`<Port>_<Element>`) `SenderReceiverInterface` ports, scalars, booleans,
    fixed/variable-size arrays, VSA wrapper records, nested structs, Latin-1/UTF-8 strings, `DataConstraint`
    limits, `CompuMethod` (`VT(...)`, `RS(...)`), and composite `ValueSpecification` init values.
* **Generator & CLI Enhancements**:
  * Added `"none"` mode to `GeneratorConfig.connection_count_api` and `apx-gen --connection-count-api` to omit
    per-port and node-wide connection-count query helpers, and documented all four modes in `docs/generator.rst`.
  * Added multi-file in-place batch support to `apx-transform` (`upgrade`, `compact`, `normalize`, `mirror`).

### Changed

* Updated minimum dependencies to `cfile >= 0.5.4` and `autosar >= 0.5.16` and simplified unset `m_node_desc`
  byte array initializers in `apx.generator` to use native `cfile` empty array initializers (`{0}`).

### Fixed

* Fixed `AttributeParser._post_value_handler()` dropping `parsing_completed` when a nested `{...}` initializer
  was followed by another port attribute (such as `, P`).
* Fixed `AttributeParser._parse_next_rational_scaling_arg()` dropping negative signs on `RS(...)` numerator and
  denominator arguments.
* Automatically emit `static uint8_t const m_definition_data[]` instead of a C string literal in `apx.generator`
  when an uncompressed `.apx` definition exceeds ISO C99's 4,095-byte string literal limit (keeping strict
  `-std=c99 -Wpedantic -Werror` builds clean).

## [v0.5.5] - 2026-12-26

Ports the node-transformation utilities (`mirror`, `join`, `split`) onto `apx.model` and consolidates the
offline APX IDL command-line tools into installable `apx-transform` and `apx-size` console scripts alongside
`apx-gen`.

### Added

* **Node Transformation Helpers (`apx.transform`)**:
  * Added `mirror_node()`, `join_nodes()`, `split_node()`, `collect_referenced_data_types()`, and
    `parse_port_name_list()` operating on `apx.model.Node`, `apx.base.Node`, or APX IDL text (also re-exported
    from top-level `apx`).
  * Added `Writer.format_data_type()` and `Writer.format_port()`, `sort: bool = True` keyword support on
    `NodeParser.loads()` / `NodeParser.from_base_node()`, and `NodeParser.type_reference_style`.
* **Installable Offline IDL Console Scripts (`apx.cli`)**:
  * Added `apx-transform` (`apx.cli.transform`) supporting `join`, `split`, `mirror`, `compact`, `normalize`,
    and `upgrade` subcommands with unified stdin/stdout/file I/O, `--compact`, `--sort`/`--no-sort`, `--mirror`
    (on `join`, `split`, `compact`, and `normalize`), and `--upgrade-v12` support (porting `apx_split.py` from
    `py-apx` `v0.4.6` with transitive `DataType` preservation and unused-type pruning).
  * Added `apx-size` (`apx.cli.size`) as an installable console script in `pyproject.toml`, reporting
    uncompressed and zlib-compressed `.apx` sizes (with percentage ratio), `.in`/`.out` data sizes,
    `.cin`/`.cout` connection-count sizes with port counts, multi-file support, and `--json` output including
    `type_references` (`"name"`, `"index"`, `"mixed"`, `"none"`).

### Changed

* Consolidated `util/` around thin checkout wrappers (`util/apx_gen.py`, `util/apx_transform.py`,
  `util/apx_size.py`), retiring the redundant single-task scripts (`util/apx_compact.py`, `util/apx_join.py`,
  `util/apx_mirror.py`, `util/apx_normalize.py`, `util/apx_upgrade.py`), and updated `util/README.md`.

### Fixed

* `Writer.write_file()` now writes a trailing LF newline, matching `upgrade_v12_file()`, `NodeInstance`,
  `apx-transform`, and `c-apx` `.apx` files so normalizing files written by `Writer.write_file()` is
  byte-for-byte idempotent.

## [v0.5.4] - 2026-12-26

Adds ROM-optimized definition packaging (zlib pre-compression, SHA-256 digests, and optional build-time ECDSA
P-256 signing), node-wide `PortConnectionCount` query APIs, the `apx-gen` CLI and CMake integration guide, and
VM support for dynamic arrays of records (`RECORD[N*]`).

### Added

* **ROM Definition Packaging & Build-Time ECDSA P-256 Signing (`apx.generator.packaging`)**:
  * Added `compress_definition()`, `compute_definition_sha256()`, `sign_definition_ecdsa_p256()`,
    `verify_definition_ecdsa_p256()`, `package_definition()`, and `PackagedDefinition`, plus `GeneratorConfig`
    options `compress_definition`, `embed_definition_sha256`, `sign_key_path`, `sign_key_pem`, and
    `sign_key_password`.
  * Emits zlib-compressed `m_compressed_definition` (with `definition_data = NULL`), 32-byte SHA-256 digests, and
    raw 64-byte `(r || s)` `RMF_SIGNATURE_TYPE_ECDSA_P256` signatures into `apx_static_node_desc_t`.
  * Added optional `[project.optional-dependencies] crypto = ["cryptography"]` extra in `pyproject.toml`.
* **Node-Wide Port Connection-Count Query API**:
  * Added `GeneratorConfig.connection_count_api` (`"per_port"` | `"node_wide"` | `"both"`) to emit
    `ApxNode_GetProvidePortConnectionCount_<Name>(apx_port_id_t)` and
    `ApxNode_GetRequirePortConnectionCount_<Name>(apx_port_id_t)` helpers.
* **CLI Generator (`apx-gen`) & Documentation**:
  * Added `apx.generator.cli` (`apx-gen` console script in `pyproject.toml` and `util/apx_gen.py` wrapper)
    supporting single- and multi-node `.apx` generation, shared `*_Types.h`, single-node and per-node JSON
    `--callbacks` configs, `--compress`, `--sha256`, `--sign-key`, `--connection-count-api`, and `--no-version`.
  * Added Sphinx Static C Node Generator user guide and CMake integration documentation (`docs/generator.rst`) and
    expanded `examples/generator/example_node6.py` with `SensorFrame`, `Waypoints`, `DiagLog`, pre-compression,
    SHA-256 digests, and node-wide connection-count APIs matching `c-apx` `reference_nodes`.

### Fixed

* Mirrored `c-apx` `908510e` into `apx.vm` (`serializer.py`, `deserializer.py`, `machine.py`) to support packing
  and unpacking dynamic arrays of records (`RECORD[N*]`) and empty dynamic arrays cleanly.

## [v0.5.3] - 2026-12-26

Completes static C code generation (`apx.generator`) for the full APX IDL v1.3 composite type matrix—fixed and
dynamic Latin-1/UTF-8 strings, fixed and dynamic byte/scalar/record arrays (1-, 2-, and 4-byte length prefixes,
wrapper-struct and zero-copy pointer+length styles, configurable stack vs. heap scratch buffers), and records /
nested structs with deterministic `padded_next` field offsets—achieving parity with `RefProvider`, `RefConsumer`,
and `DynBytes` in `c-apx`.

### Added

* **Composite Static C Node Code Generation (`apx.generator`)**:
  * Extended `type_model`, `type_generator`, `callback_generator`, `node_generator`, and added `codec_generator`
    to support the full APX IDL v1.3 composite type matrix:
    * Fixed and dynamic Latin-1 (`a[N]`, `a[N*]`) and UTF-8 (`A[N]`, `A[N*]`) strings with `*_LEN` / `*_MAX_LEN`
      constants, `typedef char <Type>[LEN + 1u];`, `bstr_strlen` bounds checks (`APX_VALUE_LENGTH_ERROR`),
      zero-padded wire slots, NUL-terminated unpacking, and symmetric RFC-3629 UTF-8 validation via
      `adt_utf8_is_valid` (`APX_VALUE_CONVERSION_ERROR`).
    * Fixed and dynamic byte, scalar, and record arrays (`B[N]`, `B[N*]`, `T[N]`, `T[N*]`) supporting 1-byte
      (`<=255`), 2-byte LE (`<=65535`), and 4-byte LE (`>65535`) length prefixes, wrapper-struct mode
      (`dynamic_byte_array_style="struct"`), pointer+length / zero-copy callback mode
      (`dynamic_byte_array_style="pointer"`), and configurable stack vs. heap (`calloc`/`malloc`) scratch-buffer
      threshold (`GeneratorConfig.stack_buffer_limit`).
    * Records and nested structs (`{...}`) ordered via `autosar.model.ImplementationModel` dependency traversal
      with compositional `pack_<Type>` / `unpack_<Type>` helpers and deterministic `padded_next` wire offsets.
  * Added `examples/generator/example_node6.py` (`RefProvider` + `RefConsumer` sharing `RefNodes_Types.h`) and
    `examples/generator/example_node7.py` (`DynBytes`) with checked-in snapshots under
    `examples/generator/expected/`.

### Fixed

* Fixed `SerializerState.check_value_in_range()` and `DeserializerState.check_value_in_range()` in `apx.vm` to
  validate element bounds on fixed and dynamic bounded scalar arrays (including empty dynamic arrays).

## [v0.5.2] - 2026-12-25

Expands the static C node generator (`apx.generator`) to multi-port scalar nodes, shared `*_Types.h` headers,
`ValueTable` (`VT(...)`) constants, application callback headers (`ApxNode_<Name>_Cbk.h`), ROM partition dispatch,
and `.cout`/`.cin` connection-count callbacks, achieving golden parity with `SimpleClient` in `c-apx`.

### Added

* **Multi-Port Scalar Nodes & Shared Types Headers (`apx.generator`)**:
  * Lifted the single-port restriction in `NodeGenerator` to support arbitrary combinations of scalar provide and
    require ports (including empty nodes), emitting cumulative `APX_TX_OFFSET_*` / `APX_RX_OFFSET_*` macros and
    automatic `uint16_t` / `uint32_t` ROM partition offset tables (`m_require_port_offsets`).
  * Added `ResolvedTypesModel`, `build_shared_types_model()`, `TypeHeaderGenerator.from_nodes()`,
    `NodeGenerator.render_nodes()`, and `NodeGenerator.generate_nodes()` to generate deduplicated shared
    `*_Types.h` headers across multiple nodes with conflict detection.
* **ValueTable (`VT(...)`) Constants**:
  * Added `ValueTableConstant` mapped via `autosar.model.EnumLiteral`, emitting typed `#define` constants in
    `*_Types.h` (prefixing unprefixed labels in `UPPER_CASE`, preserving already-prefixed labels, supporting
    positive/negative offsets, and skipping multi-value ranges).
* **Callback Headers & ROM Partition Dispatch (`apx.generator`)**:
  * Added `CallbackConfig`, `CallbackHeaderGenerator`, `ResolvedCallbacks`, and `resolve_callbacks()` (with
    `CallbackConfig` and `CallbackHeaderGenerator` re-exported at top level in `apx`), plus
    `GeneratorConfig.callbacks` and `GeneratedFiles.callback_header`.
  * Generates `ApxNode_<Name>_Cbk.h`, the ROM partition dispatch table
    (`static apx_static_require_port_dispatch_func_t *const m_require_port_dispatch[APX_NUM_REQUIRE_PORTS]`)
    supporting mixed callback and `NULL` polled require ports, `<Name>_OnReadError_Cbk`, and per-port (`if` /
    `switch`) or node-wide `.cout`/`.cin` connection-count callbacks wired into `ApxNode_Attach_<Name>`.
* **Examples & Configuration**:
  * Added `GeneratorConfig.include_version` (and `make_file_header(..., include_version=...)`, defaulting to
    `True`) so users can omit the `py-apx` version from generated Doxygen `\details` headers to keep checked-in
    generated sources stable across `py-apx` releases.
  * Added `examples/generator/example_node4.py` (`SimpleClient` golden parity) and
    `examples/generator/example_node5.py` (`DriveController` multi-port `ValueTable` and mixed callbacks) with
    version-independent checked-in snapshots under `examples/generator/expected/`.

## [v0.5.1] - 2026-12-23

Introduces the initial static C APX node code generator (`apx.generator`) targeting `apx/static_node.h` in
`c-apx` (`v0.5.0+`), single-source package versioning (`apx.__version__`), and `pyrefly` static type checking.

### Added

* **Static C Node Code Generator (`apx.generator`)**:
  * `NodeGenerator`, `TypeHeaderGenerator`, `GeneratorConfig`, `GeneratedFiles`, `make_capx_style`,
    `build_static_node_model`, `ResolvedStaticNode`, `ResolvedScalarPort`, `LimitMacros`, `ScalarWireSpec`, and
    `format_c_integer_literal` (with `NodeGenerator`, `TypeHeaderGenerator`, `GeneratorConfig`, and
    `GeneratedFiles` re-exported at top level in `apx`).
  * Generates `ApxNode_<Name>.h`, `ApxNode_<Name>.c`, and (when explicit data types or range limits are present, or
    `create_port_types=True`) `<Name>_Types.h` for single-port scalar static nodes (`c`, `C`, `s`, `S`, `l`, `L`,
    `q`, `Q`, `b`, `B`), supporting both inline port signatures and `T"..."` data type references, `(min, max)`
    range-limit macros, symmetric `APX_VALUE_RANGE_ERROR` runtime validation, VM-packed
    `m_provide_init_data` / `m_require_init_data` byte initializers, and a `\details Generated by py-apx v<version>`
    Doxygen header line.
  * Supports split `include_dir` / `src_dir` layouts, shared custom `types_header_name`, `create_port_types`, and
    `omit_zero_init_data`.
  * Self-contained unit and C compilation/execution test suite (`tests/c_stubs/`, `tests/test_node_generator.py`),
    Sphinx API reference (`docs/api/generator.rst`), and checked-in generator examples with snapshot validation
    under `examples/generator/`.
* **Versioning & Static Type Checking**:
  * Added single-source `apx.__version__` (`src/apx/_version.py`) used dynamically by `pyproject.toml`, Sphinx
    (`docs/conf.py`), and generated C file headers.
  * Added `pyrefly` type checking (`run_pyrefly.sh`, `[tool.pyrefly]` in `pyproject.toml`, and GitHub Actions CI)
    passing with zero errors across `src/`, `tests/`, `examples/`, and `dev_utils/`.

### Changed

* Updated minimum Python version to `>=3.11` and runtime dependencies to `cfile >=0.5.3` and `autosar >=0.5.13`.
* Added `@overload` typing on `Client.on_port` and `Client.on_port_count` for decorator usage and widened
  `Connection.set_receive_handler` callback return type to `Any`.
* Updated `README.md` requirements, module hierarchy, and CI workflow matrix.

### Fixed

* Propagated `DeserializerState._unpack_scalar_value()` error results in `DeserializerState.read_scalar_value()`
  and added missing `None` guards in VM serialization/deserialization and `SignatureParser`.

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
