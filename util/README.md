# APX Command-Line Utilities

`py-apx` provides three installable console scripts (registered under `[project.scripts]` in `pyproject.toml`), with matching standalone wrappers in this directory for running directly from a Git checkout without installing the package.

All offline IDL utilities support UNIX pipes (`stdin` and `stdout` via `-`), allowing commands to be chained together seamlessly.

---

## Command Overview

| Console Script | Checkout Wrapper | Description |
| :--- | :--- | :--- |
| `apx-gen` | [`util/apx_gen.py`](apx_gen.py) | Generate static C APX node headers and sources (`*_Types.h`, `ApxNode_*.h`, `ApxNode_*_Cbk.h`, `ApxNode_*.c`) |
| `apx-transform` | [`util/apx_transform.py`](apx_transform.py) | Git-style offline IDL transformation tool (`join`, `split`, `mirror`, `compact`, `normalize`, `upgrade`) |
| `apx-size` | [`util/apx_size.py`](apx_size.py) | Calculate serialized binary buffer sizes (`.in` / `.out` in bytes) via the APX VM compiler |

> None of these command names clash with the `c-apx` native binaries (`apx-control`, `apx-log`, `apx-mon`, `apx-node`, `apx-perf-test`, `apx-server`, `apx-sign`).

---

## `apx-transform` Subcommands

### 1. `apx-transform join`

Merge one or more `.apx` files into a single unified APX/1.3 node. Identical `DataType` declarations are deduplicated; conflicting `DataType` definitions or duplicate port names fail with a clear error.

```bash
# Merge multiple APX nodes into a single file
apx-transform join engine.apx transmission.apx brakes.apx -n CompositeECU -o CompositeECU.apx

# Single-file join (defaults to original node name) to mirror & compact to stdout
apx-transform join node.apx --mirror --compact
```

### 2. `apx-transform split`

Partition a node into a **head** node (matching selected port names) and an optional **tail** node (all remaining ports). Each output node retains transitive `DataType` dependencies for its own ports and prunes unused `DataType` declarations.

```bash
# Extract selected ports to stdout
apx-transform split VehicleController.apx VehicleSpeed VehiclePos --head-name SpeedPos

# Split into head and tail files using a port-list file ('#' comments ignored)
apx-transform split VehicleController.apx --file head_ports.txt \
    --head HeadNode.apx --tail TailNode.apx

# Split and mirror both head and tail outputs
apx-transform split VehicleController.apx --file head_ports.txt \
    --head HeadPeer.apx --tail TailPeer.apx --mirror
```

Options: `-f/--file`, `--head`, `--tail`, `--head-name`, `--tail-name`, `--sort`/`--no-sort`, `--mirror`, `--strict`, `--compact`, `--upgrade-v12`.

### 3. `apx-transform mirror`

Invert provide (`P`) and require (`R`) ports to generate a complementary peer or test-stub node.

```bash
# Mirror a file and rename it
apx-transform mirror server.apx -o client.apx -n ClientNode

# Mirror from stdin to stdout
cat server.apx | apx-transform mirror -n TestClient > client.apx
```

### 4. `apx-transform compact`

Rewrite type references from named form (`T["Speed_t"]`) to 0-based index form (`T[0]`).

```bash
# Compact a file in-place
apx-transform compact node.apx

# Compact to a new file or stdout
apx-transform compact node.apx -o node_compact.apx
cat node.apx | apx-transform compact > node_compact.apx
```

### 5. `apx-transform normalize`

Sort data types and ports alphabetically and expand all type references to canonical named form (`T["TypeName"]`).

```bash
# Normalize a file in-place
apx-transform normalize node.apx

# Normalize a compact stream
apx-transform normalize < node_compact.apx > node_normalized.apx
```

### 6. `apx-transform upgrade`

Inspect (`--check`) or upgrade legacy `APX/1.2` files to canonical `APX/1.3` (including compatible UTF-8 `a` -> `A` upgrades).

```bash
# Inspect compatibility without modifying files
apx-transform upgrade --check legacy_node.apx

# Upgrade to APX/1.3
apx-transform upgrade legacy_node.apx -o upgraded_node.apx
```

---

## `apx-size`

Computes serialized virtual-file sizes in bytes for `.apx` (uncompressed and zlib-compressed with percentage ratio), `.in` (require ports), `.out` (provide ports), `.cin` (require port connection counts), and `.cout` (provide port connection counts):

```bash
apx-size RefProvider.apx
# Output:
# RefProvider.apx
#
# Definition
#   Uncompressed(.apx):  1741 bytes
#   Compressed(.apx):     728 bytes (42%)
#
# Data
#   Input(.in):             4 bytes
#   Output(.out):         222 bytes
#
# Port count
#   Input(.cin):            2 bytes (1 port)
#   Output(.cout):         46 bytes (23 ports)

# Machine-readable JSON output or stdin piping
apx-size --json RefProvider.apx
cat node.apx | apx-size
```

---

## `apx-gen`

Generates static C APX nodes (`*_Types.h`, `ApxNode_*.h`, `ApxNode_*_Cbk.h`, `ApxNode_*.c`) targeting `c-apx`'s `apx/static_node.h` contract:

```bash
apx-gen RefProvider.apx RefConsumer.apx \
    --output-dir build/generated \
    --types-header RefNodes_Types.h \
    --compress --sha256
```

---

## UNIX Pipeline Examples

```bash
# Mirror a server node, compact it, and write to client_compact.apx
apx-transform mirror server.apx -n ClientNode -o - | apx-transform compact > client_compact.apx

# Verify mirrored input size matches original output size
apx-size server.apx
cat server.apx | apx-transform mirror | apx-size

# Diff two APX files canonically ignoring ordering and compact/named formatting
diff -u <(apx-transform normalize node_v1.apx -o -) \
        <(apx-transform normalize node_v2.apx -o -)
```
