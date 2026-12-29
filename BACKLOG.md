# py-apx Backlog

Planned features and implementation roadmap from `py-apx` `v0.5.1` to `v0.6.0`, listed in dependency and release order.

> [!NOTE]
> **Goal (`v0.5.1` -> `v0.6.0`):** Generate static C APX nodes (`<Name>_Types.h`, `ApxNode_<Name>.h`, `ApxNode_<Name>_Cbk.h`, `ApxNode_<Name>.c`) targeting the frozen `apx/static_node.h` runtime contract in `c-apx` (`v0.5.0+`), conforming to [APX IDL v1.3](https://apx.readthedocs.io/en/latest/specifications/idl/apx_idl_13.html), [APX Data Serialization Rules](https://apx.readthedocs.io/en/latest/specifications/vm/serialization_rules.html), and [RemoteFile v1.1](https://apx.readthedocs.io/en/latest/specifications/protocols/remotefile1_1.html).
>
> **Helper Libraries & Cross-Repo Synergies:**
> * **`cfile`**: Used to construct and format all generated C headers and source files matching `c-apx`'s `.clang-format` profile (`indent_width=2`, Allman/custom braces, right-aligned pointers, east-`const` `T const *`).
> * **`autosar.model`**: Used as the semantic C type, dependency-ordering, range-limit (`RangeConstant`), and enumeration (`EnumLiteral`) helper for `<Name>_Types.h`, and later (`v0.6.0`) as the direct frontend for converting AUTOSAR R22-11/R23-11 Software Components (ARXML) into APX IDL v1.3 and static C nodes.

---

## Cross-Repository Prerequisites Discovered During Analysis

Generating clean C code matching the golden reference static nodes in `c-apx` (`SimpleClient`, `RefProvider`, `RefConsumer`, `DynBytes`) highlights targeted enhancements needed in `cfile` and `autosar`:

### `cfile` Enhancements (`v0.5.3` — Completed on `feature/py-apx-preparations`)
* [x] **East-`const` Qualifier Ordering on Pointer & Non-Pointer Declarations**:
  * Fixed `cfile.Writer` so `StyleOptions.type_qualifier_order=['type', 'const', 'volatile']` emits `T const *` (instead of `T * const`) on pointer `Type` instances and `T const x` (instead of `const T x`) on non-pointer `Variable`, `StructMember`, `UnionMember`, and `TypeDef` declarations, and widened `C.type(...)` to wrap any `DataType`.
* [x] **Multi-Line Initializers, Member Comments & Adjacent String Literals** *(completed `cfile` Backlog Items 1 & 2)*:
  * Added `Initializer`, `InitializerEntry`, and `InitializerRow` (`C.initializer`, `C.array_initializer`, `C.struct_initializer`, `C.init_entry`, `C.init_row`), plus `StyleOptions.designated_initializer_spaces`, optional trailing `comment` on `StructMember`/`UnionMember`/`EnumMember`, and `escape`/`multiline` support on `StringLiteral` / `C.str_literal`.
* [x] **Banner Comment Polish & Style Exports**:
  * Trimmed trailing spaces on blank lines inside banner `BlockComment`s (`width > 0`) and re-exported `BraceWrapping` and `ShortFunction` from top-level `cfile`.

### `autosar` (`autosar.model`) Enhancements
* [x] **Programmatic (XML-Free) Construction in `autosar.model`** (`v0.5.13` — Completed on `feature/xml-free-type-model`):
  * Made `workspace` optional (`ImplementationModel(workspace=None)`), added `ImplementationModel.standalone(base_types="c99")` / `register_c99_base_types()`, `MemberSpec`, programmatic builders (`create_base_type`, `create_scalar_type`, `create_ref_type`, `create_array_type`, `create_record_type`, `add_record_member`, `create_union_type`, `create_pointer_type`), symbolic array dimensions (`size_symbol` / `c_dimensions`), and `get_ordered_implementation_types()`.
* [x] **Composite ValueSpecification Evaluation & SWC Helpers (`autosar v0.5.14` — Completed)**:
  * Extended `autosar.model.value_evaluator` (`evaluate_value()`, `resolve_compu_method()`, `rational_to_scaling()`, `extract_unit_display_name()`) to recursively evaluate composite `ValueSpecification` trees and extract scaling/value-table/unit metadata.
  * Added optional explicit `data_type_mapping_refs`, `evaluate_init_value()`, `get_type_compu_method()`, and `get_type_limits()` on `ComponentModel`.

---

# Release v0.5.1 — Minimal Static Node Generator (Single Scalar Port) (Completed)

Establish the `apx.generator` package architecture, file layout, `cfile` formatting pipeline, and `autosar.model` type bridge, delivering a working C code generator for a minimal static node with a single scalar port (provide-only or require-only, polled).

## 1. Generator Package Layout & Configuration (`src/apx/generator`) (Completed)

* [x] Add `autosar` and updated `cfile` version constraints in `pyproject.toml`.
* [x] Create `src/apx/generator/` package structure:
  * `config.py`: `GeneratorConfig` (`output_dir`, `include_dir`, `src_dir`, `types_header_name`, `omit_zero_init_data`, `style` defaulting to `c-apx` style).
  * `type_model.py`: Translate finalized `apx.model.Node` scalar types and ports into `autosar.model` (`ImplementationModel`, `ScalarType`, `RangeConstant`) paired with APX wire layout metadata (type code, byte size, pack/unpack helper selection, signedness).
  * `type_generator.py`: Render `<Name>_Types.h` via `cfile` (Doxygen header comment, include guard, `#include <stdbool.h>` / `<stdint.h>`, `extern "C"` guard, C `typedef`s, and `<Type>_LOWER_LIMIT` / `<Type>_UPPER_LIMIT` `#define`s).
  * `node_generator.py`: Render `ApxNode_<Name>.h` and `ApxNode_<Name>.c` via `cfile` with standard `c-apx` section banners (`INCLUDES`, `CONSTANTS AND DATA TYPES`, `FUNCTION PROTOTYPES`, `VARIABLES`, `FUNCTIONS`).
  * `__init__.py`: Export `NodeGenerator` and `GeneratorConfig`.

## 2. Bare-Minimum Single-Port C Generation (`ApxNode_<Name>.h` & `.c`) (Completed)

* [x] **Supported v0.5.1 IDL Subset**:
  * Single provide port (`P"..."`) or single require port (`R"..."`) using scalar types (`c`, `C`, `s`, `S`, `l`, `L`, `q`, `Q`, `b`, `B`), either inline on the port or via a named `T"..."` data type, with optional `(min, max)` range limits and `:=init` value.
* [x] **One-Directional Descriptor Handling**:
  * Conform to `apx_static_node_validate_desc()` in `c-apx` without emitting zero-length arrays:
    * When `num_require_ports == 0`: omit `m_require_init_data`, `m_require_port_offsets`, `m_require_port_dispatch`, and `on_require_port_count_written`; populate `m_node_desc` with `0u, NULL, 0u, NULL, NULL`.
    * When `num_provide_ports == 0`: omit `m_provide_init_data` and `on_provide_port_count_written`; populate `m_node_desc` with `0u, NULL, 0u`.
* [x] **ROM Definition & VM-Backed Init Data**:
  * Emit canonical `APX/1.3` definition text in `static char const m_definition_text[]`.
  * Compute `.out` / `.in` initial byte arrays via `py-apx`'s VM serializer (`NodeInstance` / `NodeData`) to guarantee byte-for-byte wire parity with the dynamic VM (or `NULL` when zero-initialized and configured for ROM savings).
* [x] **Public Lifecycle, Connectivity & Typed Port API**:
  * Port ID macro `APX_<NODE>_PROVIDE_PORT_<PORT>` / `APX_<NODE>_REQUIRE_PORT_<PORT>`.
  * `ApxNode_Attach_<Name>`, `ApxNode_Detach_<Name>`, `ApxNode_GetNodeInstance_<Name>`, `ApxNode_IsConnected_<Name>`.
  * Per-port `.cout` / `.cin` queries: `ApxNode_IsConnected_<Name>_<Port>` and `ApxNode_GetConnectionCount_<Name>_<Port>`.
  * Atomic stack-buffered `ApxNode_Write_<Name>_<Port>(<Type> val)` and `ApxNode_Read_<Name>_<Port>(<Type> *val)` using `cutil_pack_*` / `cutil_unpack_*` (`pack.h`) and symmetric range checks (`APX_VALUE_RANGE_ERROR`, omitting redundant `>= 0u` checks on unsigned types to keep `-Wtype-limits` clean).

## 3. Unit Tests, Examples & C Compilation Verification (Completed)

* [x] Add `unittest` tests (`tests/test_node_generator.py`) covering single provide-port and single require-port nodes across signed/unsigned/bool/byte scalars, range limits, named vs. port-derived typedefs, and init values.
* [x] Add a self-contained C compilation and execution test using local C stub headers (`tests/c_stubs/`), plus checked-in generator example snapshots and validator under `examples/generator/`.
* [x] Keep `flake8`, `pylint src` (`10.00/10`), and Sphinx docs clean.

---

# Release v0.5.2 — Multi-Port Nodes, Callbacks, ValueTables & `SimpleClient` Parity (Completed)

Expand the minimal generator to multi-port nodes with ROM partition callback dispatch, `_Cbk.h` generation, and ValueTable constants, matching `c-apx/example/static_nodes/simple_client/`.

* [x] **Multi-Port Layout & ROM Partition Dispatch**:
  * Compute cumulative `APX_TX_OFFSET_*` / `APX_RX_OFFSET_*` macros and emit contiguous ROM partition tables (`uint16_t const m_require_port_offsets[N + 1]` when `in_size <= 65535`, automatically switching to `uint32_t const` when `in_size > 65535`).
  * Emit `apx_static_require_port_dispatch_func_t *const m_require_port_dispatch[N]` supporting any mix of reactive callback ports (`on_require_port_<Port>_written`) and `NULL` polled require ports (as in `RefConsumer`).
* [x] **Callback Header (`ApxNode_<Name>_Cbk.h`) & Error Hook**:
  * Emit `ApxNode_<Name>_Cbk.h` when require-port data callbacks or `.cin`/`.cout` count callbacks are configured.
  * Support typed `<Name>_<Port>_Cbk(...)`, validation-failure `<Name>_OnReadError_Cbk(apx_port_id_t port_id, apx_error_t error)`, and configurable per-port or node-wide `.cin`/`.cout` connection-count callbacks.
* [x] **ValueTable (`VT(...)`) Literals & Shared `<Types>.h` Headers**:
  * Map APX `ValueTable` computations into `autosar.model.EnumLiteral` constants (`#define <PREFIX>_<LABEL> ((<Type>)...)`) in `<Name>_Types.h`.
  * Allow multiple nodes to emit into a shared types header (e.g., `RefNodes_Types.h`) with deduplicated type definitions.
* [x] **`SimpleClient` Golden Parity & End-to-End Test**:
  * Verified generated `SimpleClient` matches `c-apx/example/static_nodes/simple_client/` structure and compiles cleanly under strict `-std=c99 -Wall -Wextra -Werror -Wpedantic`, with checked-in snapshots under `examples/generator/expected/example_node4/` and `example_node5/`.

---

# Release v0.5.3 — Strings, Arrays & Nested Records (`RefNodes` & `DynBytes` Parity) (Completed)

Complete C code generation for the full `v0.5.0` APX IDL v1.3 composite type matrix, matching `RefProvider`, `RefConsumer`, and `DynBytes`.

* [x] **Fixed & Dynamic Strings (`a[N]`, `A[N]`, `a[N*]`, `A[N*]`)**:
  * Generate `*_LEN` / `*_MAX_LEN` constants and `typedef char <Type>[LEN + 1u];`.
  * Emit bounded length checks via `bstr_strlen` (`APX_VALUE_LENGTH_ERROR`), zero-padded fixed/dynamic wire slots, NUL-terminated unpacking, and symmetric RFC-3629 UTF-8 validation via `adt_utf8_is_valid` (`APX_VALUE_CONVERSION_ERROR`) on `A` (`char8`) strings.
* [x] **Fixed & Dynamic Arrays (`T[N]`, `B[N]`, `T[N*]`, `B[N*]`)**:
  * Support 1-byte (`N <= 255`), 2-byte LE (`N <= 65535`), and 4-byte LE (`N > 65535`) dynamic length prefixes.
  * Support both wrapper-struct (`struct { length; elements[MAX_LEN]; }`, as in `PayloadBlob_t` / `SampleHistory_t`) and pointer+length / zero-copy callback signatures for dynamic byte arrays (`B[N*]`, as in `DynBytes`), plus configurable stack vs. heap (`calloc`/`malloc`) scratch-buffer threshold for large dynamic slots.
* [x] **Records & Nested Structs (`{...}`)**:
  * Order nested struct `typedef struct <Name>_tag { ... } <Name>_t;` declarations via `autosar.model.ImplementationModel` dependency traversal.
  * Generate compositional `static apx_error_t pack_<Type>(...)` and `unpack_<Type>(...)` helpers with deterministic `padded_next` field offsets when records contain dynamic arrays/strings (e.g., `DiagEvent_t`, `Coord2D_t` inside `VehiclePosition_t`).
* [x] **Wire-Equivalence & Reference Node Integration Tests**:
  * Verified generated `RefProvider`, `RefConsumer`, and `DynBytes` match VM serialization byte-for-byte, compile cleanly under strict `-std=c99 -Wall -Wextra -Werror -Wpedantic`, and pass end-to-end C99 execution tests with checked-in snapshots under `examples/generator/expected/example_node6/` and `example_node7/`.

---

# Release v0.5.4 — Pre-Compressed & Pre-Signed Definitions + CLI Tooling (Completed)

Add ROM-optimized definition packaging and command-line tooling for C build-system (CMake) integration.

* [x] **Precomputed SHA-256 & Pre-Compressed ROM Definitions**:
  * Support embedding precomputed SHA-256 digests (`has_definition_sha256 = true`) and zlib/DEFLATE-compressed definition arrays (`m_compressed_definition` with `definition_data = NULL` so uncompressed `.apx` text is omitted from ROM).
* [x] **Build-Time ECDSA P-256 Definition Signing**:
  * Add optional `cryptography` extra (`py-apx[crypto]`) to sign logical `.apx` definitions with an ECDSA P-256 private key at code-generation time and emit the 64-byte raw `(r || s)` `RMF_SIGNATURE_TYPE_ECDSA_P256` array into `m_node_desc`.
* [x] **Node-Wide Port Connection-Count Query API**:
  * Emit generic `ApxNode_GetProvidePortConnectionCount_<Name>(apx_port_id_t port_id)` and `ApxNode_GetRequirePortConnectionCount_<Name>(apx_port_id_t port_id)` helpers (and allow selecting per-port vs. node-wide connection-count getters via `GeneratorConfig`) for drop-in parity with `RefProvider`, `RefConsumer`, and `DynBytes` in `c-apx`.
* [x] **CLI Generator (`apx-gen` / `util/apx_gen.py`) & Documentation**:
  * Provide a CLI supporting `--output-dir`, `--include-dir`, `--src-dir`, `--types-header`, `--callbacks` (JSON config or `--all-callbacks`), `--compress`, `--sha256`, and `--sign-key`.
  * Add Sphinx user guide (`docs/generator.rst`) and CMake integration documentation.

---

# Release v0.5.5 — Unified IDL Transformation CLI (`apx-transform` & `apx-size`) (Completed)

Port the remaining v0.4 node-transformation utilities (`join`, `split`, `mirror`) onto `apx.model` and consolidate the offline `.apx` CLI tools into installable console scripts that avoid any name clashes with `c-apx`.

* [x] **Node Transformation Helpers (`apx.transform` / `apx.model`)**:
  * Implemented v0.5 `mirror_node()`, `join_nodes()`, and `split_node()` helpers operating on finalized `apx.model.Node` instances, preserving referenced `DataType` dependencies, detecting type/port conflicts on `join`, and pruning unused `DataType` declarations on `split`.
* [x] **Git-Style `apx-transform` Console Script**:
  * Implemented `apx-transform <action>` (`join`, `split`, `mirror`, `compact`, `normalize`, `upgrade`) sharing stdin/stdout/file I/O, `--compact`, and `--upgrade-v12` handling, registered under `[project.scripts]` in `pyproject.toml`.
  * Ported `apx_split.py` functionality from `py-apx` `v0.4.6` (`--head`, `--tail`, `--head-name`, `--tail-name`, `--file`, `--mirror`, `--sort`) into `apx-transform split`.
* [x] **Installable `apx-size` Console Script & `util/` Cleanup**:
  * Registered `apx-size` under `[project.scripts]` in `pyproject.toml`.
  * Retired redundant single-task scripts (`util/apx_compact.py`, `util/apx_mirror.py`, `util/apx_normalize.py`, `util/apx_join.py`, `util/apx_upgrade.py`), replaced `util/apx_size.py` and added `util/apx_transform.py` as thin checkout wrappers, updated `util/README.md`, and added unit tests for all subcommands.

---

# Release v0.5.6 — Boolean Literals & AUTOSAR SWC -> APX Node Importer (`apx.autosar`)

Add APX IDL v1.3 boolean literal (`false`/`true`) initializer support and bridge `autosar.xml.Workspace` / `autosar.model.ComponentModel` directly into `py-apx` so AUTOSAR Software Components (ARXML or programmatic workspaces) can be imported into finalized `APX/1.3` nodes cleanly.

* [ ] **APX IDL v1.3 Boolean Literal Initializers (`false` / `true`)**:
  * Update `AttributeParser`, `DataElement` init-value derivation, and `Writer` (with unit tests across parser, model, VM, writer, and static C generator) to accept lowercase `false` and `true` initializers on boolean (`b`) ports, arrays, and record fields (while continuing to accept `0`/`1` for `b` and rejecting `false`/`true` on non-boolean types).
* [ ] **Top-Level Importer API (`apx.autosar` & `apx.import_autosar_swc`)**:
  * Add `apx.autosar` module (`import_swc`, `from_component_model`) and re-export `apx.import_autosar_swc(workspace, swc_ref, *, name=None, mirror=False, sort=True)` at the root of `apx` returning a finalized `apx.model.Node`.
  * Accept either a reference string (`"/ComponentTypes/MySwc"`) or an `autosar` `BaseRef` wrapper (`swc.ref()`), avoiding v0.4's two-step mutation and `swc.rootWS()` coupling.
* [ ] **Sender-Receiver Port & Type Mapping via `autosar.model.ComponentModel`**:
  * Map `SenderReceiverInterface` provide/require ports using resolved `ImplementationDataType` names (with `ApplicationDataType` resolved automatically via `DataTypeMappingSet` in `ComponentModel`).
  * Support both single-element SR ports (`<PortName>`) and multi-element SR ports (`<PortName>_<ElementName>`, preserving independent per-element updates rather than packing into an atomic record).
  * Translate `ImplementationType` trees (scalars, fixed/variable-size arrays, nested structs, Latin-1/UTF-8 strings), `DataConstraint` limits (`(min, max)`), `CompuMethod` (`TEXTTABLE` -> `VT(...)`, `LINEAR`/`RAT_FUNC` -> `RS(...)`), and composite port initial values (via `autosar v0.5.14`).
  * Skip unsupported port interface types (such as `ClientServerInterface`, `TriggerInterface`, `ModeSwitchInterface`) cleanly with optional strict/warning reporting, and validate/fix any APX v1.3 `VT(...)` / `RS(...)` edge cases encountered in `py-apx` or `c-apx`.

---

# Release v0.6.0 — AUTOSAR RTE Interop, APX-ES Readiness & Stable Release

* [ ] **AUTOSAR RTE Header Interop Mode in `apx.generator`**:
  * Allow static node generation to optionally include `Rte_Type.h` / `Rte_<SWC>_Type.h` generated by `autosar.generator` instead of emitting duplicate typedefs in `<Name>_Types.h`, and optionally emit thin `Rte_Read_*` / `Rte_Write_*` wrapper glue adapting `apx_error_t` to `Std_ReturnType`.
* [ ] **APX-ES Target Compatibility**:
  * Verify generated `ApxNode_*.c` sources compile unchanged against both hosted `c-apx` (`apx_core`) and the zero-heap `c-apx` `v0.6.0` `APX-ES` embedded runtime.
* [ ] **MISRA C:2012 Compliance Improvements (`apx.generator`)**:
  * Fix MISRA C:2012 Required Rule `17.7` in generated C sources by casting unused return values (for example `(void)memcpy(...)` and `(void)memset(...)`).
  * Add a checked-in `cppcheck` MISRA suppressions file (ignoring Advisory rules `15.5`, `8.7`, `8.9`, `5.9`, and `2.5`) and verify generated C snapshots pass `cppcheck --addon=misra --error-exitcode=1`.

---

# Future Investigations

* [ ] **Investigate Queued Ports Support (`Q[N]`)**:
  * Test and validate queued port behavior end-to-end in `c-apx` (`apx-server`) and `py-apx`, then wire `QueuedSenderComSpec` / `QueuedReceiverComSpec` into `apx.import_autosar_swc`.
* [ ] **Investigate `ParameterInterface` Support (`:P`)**:
  * Audit and verify `:P` parameter port support across `c-apx` and `py-apx`, then wire `ParameterInterface` ports into `apx.import_autosar_swc`.
