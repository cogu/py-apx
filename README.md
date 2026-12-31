![Python package](https://github.com/cogu/py-apx/actions/workflows/python-package.yml/badge.svg)

# py-apx

The official Python 3 implementation of [APX](https://apx.readthedocs.io/en/latest/) (AUTOSAR Port eXchange) for
exchanging AUTOSAR signal data with non-AUTOSAR applications.

* **Static C node generator (`apx-gen`)**: Generates static C APX node headers and sources targeting
  `apx/static_node.h` in [c-apx](https://github.com/cogu/c-apx).
* **AUTOSAR SWC importer**: Converts AUTOSAR Classic software components from
  [autosar](https://github.com/cogu/autosar) workspaces into finalized `APX/1.3` nodes via `apx.import_autosar_swc()`.
* **Offline IDL tools (`apx-transform`, `apx-size`)**: Join, split, mirror, compact, normalize, upgrade (`APX/1.2` to
  `APX/1.3`), and inspect `.apx` files from the command line.
* **Live Python APX client**: Synchronous `apx.Client` supporting `APX IDL v1.3`, `APX VM v2.1`, and
  `RemoteFile v1.1` over TCP or UNIX sockets.

## Documentation

* **v0.5 (current development):** [py-apx.readthedocs.io](https://py-apx.readthedocs.io/en/latest/)
  ([Concepts](https://py-apx.readthedocs.io/en/latest/concepts.html),
  [Installation](https://py-apx.readthedocs.io/en/latest/installation.html),
  [Generator Guide](https://py-apx.readthedocs.io/en/latest/generator.html),
  [Development](https://py-apx.readthedocs.io/en/latest/development.html))
* **v0.4 (legacy stable):** [py-apx.readthedocs.io/en/maintenance-0.4](https://py-apx.readthedocs.io/en/maintenance-0.4/)
  ([`maintenance/0.4` branch](https://github.com/cogu/py-apx/tree/maintenance/0.4))
* **Changelog & Roadmap:** [CHANGELOG.md](CHANGELOG.md) | [BACKLOG.md](BACKLOG.md)

## Versions

`py-apx` uses odd/even minor versioning aligned with [autosar](https://github.com/cogu/autosar) and
[cfile](https://github.com/cogu/cfile):

| `py-apx` | `autosar` | `cfile` | Status | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **v0.4.x** | **v0.4.x** | **v0.4.x** | Stable (PyPI) | Legacy API (`APX/1.2`, `RMFP/1.0`) maintained on `maintenance/0.4`. |
| **v0.5.x** | **v0.5.x** | **v0.5.x** | Development | Modernized API (`APX/1.3`, `RMFP/1.1`), GitHub install only. |
| **v0.6.x** | **v0.6.x** | **v0.6.x** | Planned | Next stable release on PyPI. |

## Installation

> **Note:** `py-apx v0.5.x` is on the development track and is not yet published to PyPI (`pip install py-apx` installs
> the legacy `v0.4.x` release). Install `cfile`, `autosar`, and `py-apx` from GitHub inside a Python 3.11+ virtual
> environment:

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows PowerShell: .\.venv\Scripts\Activate.ps1

pip install "cfile @ git+https://github.com/cogu/cfile.git@v0.5.4"
pip install "autosar @ git+https://github.com/cogu/autosar.git@v0.5.16"
pip install "py-apx @ git+https://github.com/cogu/py-apx.git@v0.5.7"

# Optional: required only for build-time ECDSA P-256 signing (--sign-key)
pip install cryptography
```

For local source installs, editable contributor setups (`[dev]`, `[docs]`), and Windows notes, see the
[Installation Guide](https://py-apx.readthedocs.io/en/latest/installation.html) (`docs/installation.rst`).

## Quick Start

### Static C Code Generation & IDL CLIs

```bash
# Inspect .apx definition, .in/.out, and .cin/.cout sizes
apx-size VehicleMonitor.apx

# Generate static C node headers and sources for c-apx
apx-gen --include-dir generated/include --src-dir generated/src --all-callbacks VehicleMonitor.apx

# Normalize, compact, mirror, join, split, or upgrade APX/1.2 files
apx-transform normalize VehicleMonitor.apx
```

For a complete CMake + `c-apx` (`apx::apx_core`) walkthrough, see the
[Static APX Client Guide](https://c-apx.readthedocs.io/en/latest/guides/static_client_py_apx.html).

### Python APX Client

```python
import time
import apx

APX_DEF = """\
APX/1.3
N"SpeedMonitor"
P"Overspeed"b:=false
R"VehicleSpeed"S(0,300):=0
"""

with apx.Client(APX_DEF) as client:
    @client.on_port("VehicleSpeed")
    def on_speed(speed: int) -> None:
        if client.is_port_connected("VehicleSpeed"):
            client.write("Overspeed", speed > 120)

    client.connect_tcp("127.0.0.1", 5000, reconnect=True)
    client.wait_connected(timeout=5.0)
    time.sleep(10.0)
```

> **Tip:** Many day-to-day testing, scripting, and diagnostic workflows that previously needed a custom `py-apx` client
> can now be handled directly with [`apx-node`](https://c-apx.readthedocs.io/en/latest/apps/apx_node.html) (and
> `apx-control` / `apx-mon`) from [c-apx](https://github.com/cogu/c-apx) without writing any client code.

## Requirements

* Python 3.11+
* [cfile](https://github.com/cogu/cfile) >= 0.5.4
* [autosar](https://github.com/cogu/autosar) >= 0.5.16
* `cryptography` (optional, for ECDSA P-256 signing)

## Development

See the [Development Guide](https://py-apx.readthedocs.io/en/latest/development.html) (`docs/development.rst`) for
running tests, `flake8`, `pylint`, `pyrefly`, example validation, and Sphinx documentation builds.
