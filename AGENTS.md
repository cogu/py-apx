# py-apx project

py-apx is the Python implementation of APX (Autosar Port eXchange), a lightweight, low-latency streaming IPC and network middleware for automotive signals and embedded systems.

## Package Structure (`src/apx`)

Target package layout for `py-apx` `v0.5.0` (dependency order: `numheader` -> `remotefile` -> `runtime` -> `client`, with `transport` plugged in at the edges):

```text
src/apx/
├── __init__.py              # Public API re-exports (Client, Node, RequirePort, ProvidePort, DataType, Writer, ...)
├── autosar.py               # AUTOSAR SWC -> APX IDL v1.3 importer (import_swc, from_component_model)
├── base.py                  # Shared enums/constants (Result, TypeCode, ...) and convenience constructors
├── client.py                # High-level Client API with O(1) port-ID callback dispatch
├── exception.py             # APX exceptions
├── model.py                 # Semantic IDL model (Node, DataType, Port, DataElement, ...)
├── numheader.py             # NumHeader16 / NumHeader32 wire framing
├── transform.py             # Pure APX node transformations (mirror_node, join_nodes, split_node)
├── writer.py                # APX IDL text writer & v1.2 file/text upgrade helpers
│
├── cli/                     # Installable offline IDL CLIs (apx-transform, apx-size)
│   ├── __init__.py
│   ├── size.py              # apx-size CLI entry point
│   └── transform.py         # apx-transform git-style CLI entry point
│
├── generator/               # Static C APX node generator (autosar.model + py-apx)
│   ├── __init__.py
│   ├── callback_generator.py
│   ├── cli.py               # apx-gen CLI entry point
│   ├── codec_generator.py
│   ├── config.py
│   ├── node_generator.py
│   ├── packaging.py         # zlib pre-compression, SHA-256, ECDSA P-256 signing
│   ├── type_generator.py
│   └── type_model.py
│
├── parser/                  # IDL parsers and v1.2 migration/upgrade helpers
│   ├── __init__.py
│   ├── attribute.py
│   ├── base.py
│   ├── node.py
│   ├── signature.py
│   └── upgrade.py           # APX/1.2 detection and upgrade helper
│
├── vm/                      # Bytecode compiler, program, serializer/deserializer, and VM
│   ├── __init__.py
│   ├── base.py
│   ├── compiler.py
│   ├── deserializer.py
│   ├── machine.py
│   ├── program.py
│   └── serializer.py
│
├── remotefile/              # RemoteFile v1.1 wire protocol & virtual file manager
│   ├── __init__.py
│   ├── protocol.py          # Greeting, AddressHeader, commands (Publish/Open/Close/Revoke/Ack/Nack), FileInfo
│   ├── file.py              # File
│   ├── file_map.py          # FileMap (memory map & address lookup)
│   └── file_manager.py      # Decoupled FileManager state machine
│
├── runtime/                 # Live node/port state bound to virtual files
│   ├── __init__.py
│   ├── byte_port_map.py     # BytePortMap
│   ├── node_data.py         # NodeData (.out/.in/.apx + .cout/.cin buffers & VM pack/unpack)
│   ├── node_instance.py     # NodeInstance & PortInstance
│   └── node_manager.py      # NodeManager
│
└── transport/               # Connections & threaded socket I/O + auto-reconnect
    ├── __init__.py
    ├── base.py              # Abstract Connection interface
    ├── test_connection.py   # In-memory TestConnection for deterministic unit tests
    └── socket.py            # Threaded TCP & UNIX socket connections + auto-reconnect
```

## Normative APX Specifications (`../apx`)

The official APX documentation and normative specification repository (`apx`) is checked out as a sibling directory at `../apx` relative to the `py-apx` workspace root:

Use the sibling checkout to read the specification source. When linking to APX from `py-apx` documentation, use the published [APX Documentation](https://apx.readthedocs.io/en/latest/) URLs instead of relative paths into `../apx`. For example, link to [RemoteFile v1.1 (Unreleased)](https://apx.readthedocs.io/en/latest/specifications/protocols/remotefile1_1.html), adding a section anchor when referring to a specific rule.

* **Specification Index**: `../apx/specifications/specifications.md`
* **Interface Definition Language (IDL)**: `../apx/specifications/idl/`
  * `idl.md` (Overview)
  * `apx_idl_12.md` (APX IDL v1.2)
  * `apx_idl_13.md` (APX IDL v1.3)
* **Virtual Machine & Serialization**: `../apx/specifications/vm/`
  * `vm.md` (Overview)
  * `vm2_0.md` (APX VM v2.0)
  * `vm2_1.md` (APX VM v2.1)
  * `serialization_rules.md` (Binary layout & padding rules)
* **Wire & Transport Protocols**: `../apx/specifications/protocols/`
  * `protocols.md` (Overview)
  * `numheader.md` (NumHeader16 / NumHeader32 framing)
  * `remotefile1_0.md` (RemoteFile v1.0)
  * `remotefile1_1.md` (RemoteFile v1.1, including signed files, NACK, and `FileStream`)

## Reference implementations

`c-apx` is the C reference implementation of APX and is checked out as a sibling repo at `../c-apx`.
It implements the soon to be released v0.4.0 version which has support for Remotefile v1.1 and APX IDL v1.3

There is an old version of `py-apx` which implements RemoteFile v1.0 and APX IDL v1.2 which can also be used
as reference. It's checked out at `../../maintain/py-apx-0.4`.


## Test and verification

Use the virtual environment in .venv for running all commands.

Running unit tests:

```bash
python -m unittest discover -v tests "test_*.py"
```

Checking changes with flake:

```bash
flake8 --max-line-length=120 --extend-ignore=D107,D200,D205,D400,D401 src
flake8 --max-line-length=120 --extend-ignore=D101,D102,D107,D200,D205,D400,D401,E402 tests
flake8 --max-line-length=120 --extend-ignore=D107,D200,D205,D400,D401 examples
flake8 --max-line-length=120 --extend-ignore=D107,D200,D205,D400,D401 dev_utils
```

Running pylint:

```bash
pylint src
```

Running type checks with pyrefly:

```bash
./run_pyrefly.sh
```


Validating examples:

```bash
./validate_examples.sh
```

# Changelog

Keep the `[Unreleased]` section in `CHANGELOG.md` updated whenever user-facing features, API changes, or bug fixes are implemented.

## Changelog Formatting
* Wrap lines in changelog file to a maximum of **120 characters** per line.
* Exceptions are allowed where wrapping would break readability.

# Documentation

Documentation is written in docs using reStructuredText and Sphinx.

## Documentation Formatting

* Wrap prose lines in reStructuredText files (`.rst`) to a maximum of **120 characters** per line.
* Exceptions are allowed where wrapping would break syntax or readability
(for example, reStructuredText tables, fenced code blocks, and lines containing a single long URL).

# About versions

`py-apx` uses odd/even minor versioning:

* **Even minor versions** (`0.4.x`, `0.6.x`, `0.8.x`, ...) are **stable tracks**, published to PyPI
  and updated only when patches are needed.
* **Odd minor versions** (`0.3.x`, `0.5.x`, `0.7.x`, ...) are **development tracks**, where active
  feature work happens leading toward the next stable release. Development tracks may introduce
  breaking API changes at any time and are **not** uploaded to PyPI.

* `py-apx v0.5.x` is the active development track on `master`, leading toward stable `v0.6.0`.
  Planned work is tracked in [BACKLOG.md](BACKLOG.md).
* `py-apx v0.4.x` is the current stable release on PyPI and is only updated if patches are needed.