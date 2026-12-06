"""Pytest fixtures for running py-apx integration tests against MockApxServer and real apx-server."""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import select
import shutil
import socket
import subprocess
import sys
import time
from typing import Iterator

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from mock_server import MockApxServer, reserve_free_tcp_port  # noqa: E402

PR_SET_PDEATHSIG = 1
SIGTERM = 15


def _set_pdeathsig() -> None:
    """Ensure child apx-server terminates if the pytest parent process dies on Linux."""
    if sys.platform.startswith("linux"):
        try:
            libc = ctypes.CDLL("libc.so.6")
            libc.prctl(PR_SET_PDEATHSIG, SIGTERM)
        except OSError:
            pass


def _find_apx_server_bin() -> str | None:
    """Locate the real apx-server binary via env var, /usr/local/bin, or PATH."""
    candidates = [
        os.environ.get("APX_SERVER_BIN"),
        "/usr/local/bin/apx-server",
        shutil.which("apx-server"),
    ]
    for path in candidates:
        if path and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def _wait_for_tcp_port(host: str, port: int, timeout: float = 3.0) -> None:
    """Wait until a TCP listener is accepting connections on ``(host, port)``."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.1):
                return
        except OSError:
            time.sleep(0.01)
    raise TimeoutError(f"APX server failed to listen on {host}:{port} within {timeout}s")


class ServerHandle:
    """Unified handle for either a MockApxServer or a real apx-server subprocess."""

    def __init__(
        self,
        backend: str,
        tcp_port: int,
        unix_path: str | None,
        apx_server_bin: str | None = None,
    ) -> None:
        self.backend = backend
        self.tcp_port = tcp_port
        self.unix_path = unix_path
        self._apx_server_bin = apx_server_bin
        self._mock: MockApxServer | None = None
        self._proc: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        """Start (or restart) the server on its configured TCP and UNIX endpoints."""
        if self.backend == "mock":
            self._mock = MockApxServer(tcp_port=self.tcp_port, unix_path=self.unix_path)
            self._mock.start()
            return

        assert self._apx_server_bin is not None
        if self.unix_path is not None and os.path.exists(self.unix_path):
            os.unlink(self.unix_path)

        r_fd, w_fd = os.pipe()
        os.set_inheritable(w_fd, True)
        cfg: dict[str, object] = {"tcp-port": self.tcp_port}
        if self.unix_path is not None:
            cfg["unix-file"] = self.unix_path

        cmd = [self._apx_server_bin, "--ready-fd", str(w_fd), "--socket-config", json.dumps(cfg)]
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            pass_fds=(w_fd,),
            preexec_fn=_set_pdeathsig,
        )
        os.close(w_fd)

        rlist, _, _ = select.select([r_fd], [], [], 3.0)
        if not rlist:
            os.close(r_fd)
            proc.kill()
            out, err = proc.communicate()
            raise TimeoutError(
                f"apx-server timed out waiting for ready-fd.\nstdout={out.decode()}\nstderr={err.decode()}"
            )
        ready_byte = os.read(r_fd, 1)
        os.close(r_fd)
        if not ready_byte:
            proc.kill()
            out, err = proc.communicate()
            raise RuntimeError(
                f"apx-server exited before readiness.\nstdout={out.decode()}\nstderr={err.decode()}"
            )
        self._proc = proc
        _wait_for_tcp_port("127.0.0.1", self.tcp_port, timeout=3.0)

    def stop(self) -> None:
        """Stop the server cleanly."""
        if self._mock is not None:
            self._mock.stop()
            self._mock = None
        if self._proc is not None:
            if self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.communicate(timeout=3.0)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    self._proc.communicate()
            self._proc = None


@pytest.fixture(params=["mock", "apx-server"])
def apx_server(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ServerHandle]:
    """Start an isolated APX server (parametrized across in-process mock and real apx-server)."""
    backend = str(request.param)
    apx_bin: str | None = None
    if backend == "apx-server":
        apx_bin = _find_apx_server_bin()
        if apx_bin is None:
            pytest.skip("apx-server binary not installed")

    tcp_port = reserve_free_tcp_port()
    unix_path = str(tmp_path / "apx.socket") if hasattr(os, "uname") else None
    handle = ServerHandle(backend=backend, tcp_port=tcp_port, unix_path=unix_path, apx_server_bin=apx_bin)
    handle.start()
    try:
        yield handle
    finally:
        handle.stop()
