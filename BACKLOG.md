# py-apx Backlog

Planned features and implementation roadmap for `py-apx` `v0.5.0`, listed in dependency/priority order.

> [!NOTE]
> **Scope for `v0.5.0`:** Provide a clean, reliable Python APX node client strictly targeting [APX IDL v1.3](https://apx.readthedocs.io/en/latest/specifications/idl/apx_idl_13.html) and [RemoteFile v1.1](https://apx.readthedocs.io/en/latest/specifications/protocols/remotefile1_1.html) on the wire, including `.cin`/`.cout` port connection count support. Legacy `APX/1.2` files are handled purely at the parser/tooling level via detection, migration hints, and optional auto-upgrade.
>
> **Architecture:** Decoupled protocol core (no direct OS socket calls inside protocol/file-manager logic) with a threaded `Client` wrapper on top, keeping the user-facing API simple and synchronous while allowing deterministic unit testing without real sockets.
>
> **Out of scope for `v0.5.0`:** `RemoteFile v1.0` / `APX/1.2` wire compatibility, definition compression, signed definitions, `FileStream` / streaming protocols, server monitoring/logging (`apx-mon` / `.apxlog`), and TLS transport.

---

## 1. RemoteFile v1.1 Wire Protocol (`apx.remotefile`) (Completed)

Implement the wire-level encoders, decoders, and constants defined in [RemoteFile v1.1](https://apx.readthedocs.io/en/latest/specifications/protocols/remotefile1_1.html) (on top of existing `apx.numheader` framing):

* [x] **Greeting Handshake**:
  * Parse and serialize `RMFP/1.1` greeting headers (`Message-Size` / `NumHeader-Format`).
* [x] **Address Headers & Binary Data Messages**:
  * Encode and decode compact (16-bit) and extended (32-bit) address headers, including `HIGH_ADDR_BIT` and `MORE_BIT` fragmentation flags.
  * Handle control-command address space (`CMD_START_ADDR` / `0x3FFFFC00`).
* [x] **Control Commands**:
  * `AcceptHeader` (`RMF_CMD_ACCEPT_HEADER`), `Acknowledge` (`RMF_CMD_ACK`), and `Nack` (`RMF_CMD_NACK`, with error code and optional resource name).
  * `FilePublish` (`RMF_CMD_PUBLISH_FILE`), `FileRevoke` (`RMF_CMD_REVOKE_FILE`), `FileOpen` (`RMF_CMD_OPEN_FILE`), and `FileClose` (`RMF_CMD_CLOSE_FILE`).
  * `FileInfo` metadata structure (address, size, file type, digest type/data, name).
* [x] **Unit Tests (`unittest`)**:
  * Round-trip and edge-case tests for greetings, address headers, flags, and all control commands.

## 2. File & FileManager Layer (Completed)

Build the virtual file abstraction and protocol state machine decoupled from OS sockets:

* [x] **`File` & `FileMap`**:
  * Represent local and remote virtual files with open/closed state, address, size, and read/write notification hooks.
  * Address-range allocation and fast lookup (`FileMap`) respecting the [Node Virtual Files](https://apx.readthedocs.io/en/latest/design/files.html) memory map (`.out`/`.in`, `.apx`, and Port Count Area `0x08000000` for `.cout`/`.cin`).
* [x] **Decoupled `FileManager`**:
  * Manage local file publication/revocation and remote file discovery/opening/closing.
  * Handle outgoing message framing and fragmentation (`MORE_BIT = 1` chunks followed by final `MORE_BIT = 0` packet).
  * Handle incoming message reassembly and dispatch to the owning `File` or command handler.
  * Surface protocol errors (`NACK`) to the client layer cleanly.
* [x] **In-Memory `TestConnection` & Unit Tests (`unittest`)**:
  * Provide a loopback/in-memory connection for feeding raw wire bytes directly into `FileManager` and inspecting transmitted frames deterministically.
  * Verify handshake, file publish/open/write/close/revoke sequences, multi-fragment transfers, and `NACK` handling.

## 3. Node Runtime & NodeManager (including `.cin` / `.cout` Port Counts) (Completed)

Connect the existing APX IDL model, compiler, and VM to virtual files and runtime state, following [Node Virtual Files](https://apx.readthedocs.io/en/latest/design/files.html) and [Session Lifecycle](https://apx.readthedocs.io/en/latest/design/session.html):

* [x] **`PortInstance` & `BytePortMap`**:
  * Assign integer port IDs and byte offsets/sizes for provide and require ports.
  * Map incoming `.in` byte ranges (`offset`, `size`) directly to affected require-port IDs via `BytePortMap`.
* [x] **`NodeData`**:
  * Manage raw byte buffers for provide port data (`.out`), require port data (`.in`), and serialized `APX/1.3` `.apx` definition bytes.
  * Manage port connection count buffers (`uint16_t` LE arrays) for provide ports (`.cout`) and require ports (`.cin`).
  * Compile and execute pack/unpack VM programs for reading and writing port values, initializing buffers from port init values.
* [x] **`NodeInstance` & `NodeManager`**:
  * Manage the client-side file lifecycle for each attached node:
    * Publish local `<Node>.apx` (always `APX/1.3`) and `<Node>.out` (if provide ports exist).
    * Detect and open remote `<Node>.cout`, `<Node>.cin`, and `<Node>.in` files announced by the server.
  * Track per-port connection counts from `.cin` and `.cout` updates and notify listeners when counts change.
  * Support attaching one or more nodes through `NodeManager`.
* [x] **Unit Tests (`unittest`)**:
  * Verify node compilation, init values, `.out`/`.in` packing/unpacking, and `.cin`/`.cout` decoding and change notifications.

## 4. Socket Transports & Threaded Connection Layer (Completed)

Wrap the decoupled protocol core with OS socket I/O and background worker threads:

* [x] **Connection Interface**:
  * Define a clean transport abstraction shared by real socket connections and `TestConnection`.
* [x] **TCP & UNIX Domain Socket Connections**:
  * Threaded TCP client connection (`connect_tcp(host, port, ...)` with optional `TCP_NODELAY` control).
  * Threaded UNIX domain socket client connection (`connect_unix(socket_path)` on POSIX platforms).
  * Thread-safe transmit queue / locking so user threads can call `read()`/`write()` safely while background I/O threads process incoming packets.
  * Graceful disconnect, server-initiated close detection (never silently swallowing disconnects), and clean thread teardown (including context-manager support).
* [x] **Optional Automatic Reconnect**:
  * Configurable reconnect behavior on socket connections (e.g., `reconnect=False`, `reconnect_interval=1.0`, optional backoff / `max_reconnect_attempts`).
  * On disconnect with reconnect enabled: notify disconnect, reset remote file state and `.cin`/`.cout` connection counts to `0`, retry in the background (aborting immediately on explicit `disconnect()`/`stop()`), and automatically re-run the `RMFP/1.1` handshake and re-publish attached nodes once reconnected.
* [x] **Unit Tests (`unittest`)**:
  * Verify framing over partial socket reads/writes, clean shutdown, disconnect propagation, and reconnect state reset / re-publication.

## 5. High-Level `Client` API & Port-ID Callback Dispatch (Completed)

Expose a simple, approachable `Client` API suitable for both Python developers and embedded/automotive engineers:

* [x] **Core `Client` Lifecycle & Port Access**:
  * Familiar interface similar to `py-apx` `v0.4.x`: `Client(node=None)`, `attach_node()`, `create_node()`, `connect_tcp()`, `connect_unix()`, `disconnect()` / `stop()`, `is_connected`, `find()`, `read()`, `write()`, and `with apx.Client(...) as client:`.
  * Expose optional auto-reconnect arguments on `connect_tcp()` and `connect_unix()` (`reconnect`, `reconnect_interval`, `max_reconnect_delay`, `max_reconnect_attempts`).
  * Ensure server disconnects are always propagated cleanly (triggering `on_disconnected` and unblocking waiting calls rather than leaving scripts hanging).
  * Accept port names (`str`), port objects/instances, or integer port IDs in `read()` / `write()`.
* [x] **Per-Port Callback Dispatch (No ABC Boilerplate)**:
  * Allow users to register dedicated callbacks per require port without subclassing `abc.ABCMeta` or writing `if/elif` chains on `port.name`:
    * Bulk 1-to-1 mapping via `dict[str, Callable]` (e.g. `client.set_port_callbacks({"VehicleSpeed": on_vehicle_speed, ...})`).
    * Single-port registration / decorator (e.g. `client.on_port("VehicleSpeed", on_vehicle_speed)`).
  * Internally resolve port names to integer port IDs at registration/attach time and dispatch via an ID-indexed table (O(1), avoiding per-message string comparisons).
  * Also support an optional catch-all `on_data` callback and connection lifecycle callbacks (`on_connected`, `on_disconnected`, `on_error`).
* [x] **Port Connection Count API (`.cin` / `.cout`)**:
  * Query helpers: `get_port_count(port)` and `is_port_connected(port)`.
  * Per-port (dict / `on_port_count`) and global callbacks for connection count changes.
  * Blocking helper `wait_for_port(port, timeout=...)` for scripts waiting for a remote peer before reading/writing.
* [x] **Unit Tests (`unittest`)**:
  * Test `Client` end-to-end over `TestConnection` (port read/write, dict-based port-ID callback dispatch, `.cin`/`.cout` queries/callbacks/`wait_for_port`, error/disconnect handling).

## 6. APX IDL v1.2 Detection & Upgrade Helper (Parser / Tooling) (Completed)

Keep the client and wire protocol strictly `APX/1.3`, while helping users smoothly migrate legacy `APX/1.2` definitions:

* [x] **v1.2 Compatibility Inspection**:
  * When loading an `APX/1.2` file or string, inspect the node for [APX IDL v1.2 -> v1.3 compatibility](https://apx.readthedocs.io/en/latest/specifications/idl/apx_idl_13.html#compatibility-with-apx-idl-v1-2) issues:
    * Detect any `a` (`CHAR`) ports/fields whose string initializers contain non-ASCII (`ord(ch) > 127`) UTF-8 characters and flag that `a` should be changed to `A` (`CHAR8`).
    * Detect legacy `u`/`U` type codes (64-bit integers in v1.2, reassigned in v1.3 to reserved `char16`/`char32` while `q`/`Q` represent 64-bit integers).
* [x] **Actionable Warning & Optional Silent Auto-Upgrade**:
  * By default, emit a clear message recommending the user update the header to `APX/1.3` (and list any specific ports/types requiring `a` -> `A`).
  * Support an opt-in auto-upgrade mode (API parameter and CLI flag in `util/` scripts) that silences the notice and automatically upgrades compatible `APX/1.2` nodes to `APX/1.3` (converting `a` -> `A` where non-ASCII UTF-8 initializers are detected).
  * Provide a conversion helper / CLI option to rewrite upgraded `.apx` files cleanly on disk.
* [x] **Unit Tests (`unittest`)**:
  * Cover pure-ASCII v1.2 upgrades, non-ASCII UTF-8 `a` -> `A` detection/conversion, `u`/`U` detection, warning output, and silent auto-upgrade mode.

## 7. Automated `pytest` Integration Test Suite & Examples (Completed)

Add end-to-end client/server integration tests and user-facing examples:

* [x] **Test Tooling Setup**:
  * Add `pytest` to `dev` optional dependencies in `pyproject.toml` while keeping existing `unittest` suites intact.
* [x] **Mock APX Server & Integration Tests (`pytest`)**:
  * Implement an automated `pytest` integration suite that starts/stops `py-apx` clients connected over TCP and UNIX sockets to an in-process mock APX server.
  * Cover multi-client signal routing, `.cin`/`.cout` connection count updates on peer join/leave, rapid updates, server-restart disconnect handling (no hang), and automatic reconnect + node re-publication.
  * Support optionally running the same integration scenarios against a real `apx-server` binary (e.g. from `../c-apx`) when available.
* [x] **Examples & Documentation**:
  * Add a runnable `simple_client` example (mirroring `c-apx`'s `VehicleSpeed` -> `IsVehicleMoving` example) and update `docs/` API pages and `docs/examples/` (verified via `./validate_examples.sh`).
