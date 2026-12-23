"""RemoteFile v1.1 wire protocol constants, data structures, and codecs.

Implements the wire-level framing, greeting handshake, address headers,
and core control commands defined in RemoteFile v1.1.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import IntEnum
import struct
from typing import Any, TypeAlias

from apx import numheader

# Memory map & addressing constants
LOW_ADDR_MAX = 0x3FFF
HIGH_ADDR_MIN = 0x4000
HIGH_ADDR_MAX = 0x3FFFFFFF
CMD_AREA_START_ADDRESS = 0x3FFFFC00
CMD_AREA_END_ADDRESS = 0x3FFFFFFF
CMD_AREA_SIZE = 1024
PORT_COUNT_AREA_START_ADDRESS = 0x08000000
INVALID_ADDRESS = 0x7FFFFFFF

# AddressHeader bit masks
HIGH_ADDR_BIT_U8 = 0x80
MORE_BIT_U8 = 0x40
MORE_BIT_LOW_ADDR = 0x4000
HIGH_ADDR_BIT = 0x80000000
MORE_BIT_HIGH_ADDR = 0x40000000

# Greeting constants
RMFP_1_1_IDENTIFIER = "RMFP/1.1"
GREETING_MAX_LEN = 127

# Command & FileInfo sizing constants
SHA256_SIZE = 32
CMD_TYPE_SIZE = 4
FILE_INFO_HEADER_SIZE = 48
FILE_INFO_MAX_NAME_LEN = CMD_AREA_SIZE - FILE_INFO_HEADER_SIZE - 1
NACK_HEADER_SIZE = 8
NACK_MAX_NAME_LEN = CMD_AREA_SIZE - NACK_HEADER_SIZE - 1

# Precompiled struct codecs
_ST_BE_U16 = struct.Struct(">H")
_ST_BE_U32 = struct.Struct(">I")
_ST_LE_U32 = struct.Struct("<I")
_ST_LE_2U32 = struct.Struct("<II")
_ST_LE_4U32 = struct.Struct("<IIII")
_ST_FILE_INFO_HEADER = struct.Struct("<IIIHH32s")


class FileType(IntEnum):
    """RemoteFile file type descriptors."""

    FIXED = 0
    DYNAMIC8 = 1
    DYNAMIC16 = 2
    DYNAMIC32 = 3
    DEVICE = 4
    STREAM = 5


class DigestType(IntEnum):
    """RemoteFile v1.1 digest algorithm identifiers.

    Note: Value 1 (legacy SHA-1) is retired and disallowed in RemoteFile v1.1.
    """

    NONE = 0
    SHA256 = 2


class CmdType(IntEnum):
    """RemoteFile v1.1 control command identifiers."""

    ACK = 0
    NACK = 1
    PUBLISH_FILE = 3
    FILE_INFO = 3
    REVOKE_FILE = 4
    HEARTBEAT_RQST = 5
    HEARTBEAT_RSP = 6
    PING_RQST = 7
    PING_RSP = 8
    OPEN_FILE = 10
    CLOSE_FILE = 11
    ACCEPT_HEADER = 20


def _is_printable_ascii(data: bytes) -> bool:
    """Return True if all bytes are printable ASCII (0x20..0x7E)."""
    return all(0x20 <= b <= 0x7E for b in data)


def _validate_file_address(address: int) -> None:
    """Validate that an address lies within the non-control virtual address space."""
    if not isinstance(address, int) or isinstance(address, bool):
        raise ValueError("address must be an integer")
    if address < 0 or address >= CMD_AREA_START_ADDRESS:
        raise ValueError(
            f"file address out of range: 0x{address:X} (must be 0..0x{CMD_AREA_START_ADDRESS - 1:X})"
        )


def _validate_uint32(value: int, field_name: str) -> None:
    """Validate that value fits in an unsigned 32-bit integer."""
    if not isinstance(value, int) or isinstance(value, bool) or value < 0 or value > 0xFFFFFFFF:
        raise ValueError(f"{field_name} must be an unsigned 32-bit integer")


def _encode_ascii_name(name: str, max_len: int, allow_empty: bool) -> bytes:
    """Encode a printable ASCII name with length checks (without null terminator)."""
    if not allow_empty and not name:
        raise ValueError("name must not be empty")
    try:
        raw = name.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ValueError("name must contain only printable ASCII characters") from exc
    if not _is_printable_ascii(raw):
        raise ValueError("name must contain only printable ASCII characters")
    if len(raw) > max_len:
        raise ValueError(f"name length {len(raw)} exceeds maximum {max_len}")
    return raw


def _decode_null_terminated_ascii(data: bytes | bytearray | memoryview,
                                  start: int,
                                  end: int,
                                  allow_empty: bool) -> str:
    """Decode a null-terminated printable ASCII string occupying [start:end]."""
    raw = bytes(data[start:end])
    nul_idx = raw.find(0)
    if nul_idx < 0:
        raise ValueError("missing null terminator in command string")
    if nul_idx != len(raw) - 1:
        raise ValueError("stray bytes after null terminator in command string")
    name_bytes = raw[:nul_idx]
    if not allow_empty and not name_bytes:
        raise ValueError("command name must not be empty")
    if not _is_printable_ascii(name_bytes):
        raise ValueError("command name contains non-printable or non-ASCII bytes")
    return name_bytes.decode("ascii")


@dataclass(frozen=True)
class Greeting:
    """RemoteFile v1.1 greeting handshake message."""

    message_size: int = 32

    def __post_init__(self) -> None:
        if self.message_size not in (16, 32):
            raise ValueError(f"unsupported message_size: {self.message_size} (expected 16 or 32)")

    def encode(self) -> bytes:
        """Serialize the greeting into RMFP/1.1 wire bytes."""
        lines = [
            RMFP_1_1_IDENTIFIER,
            f"Message-Size: {self.message_size}",
        ]
        raw = ("\n".join(lines) + "\n\n").encode("ascii")
        if len(raw) > GREETING_MAX_LEN:
            raise ValueError(f"greeting length {len(raw)} exceeds maximum {GREETING_MAX_LEN}")
        return raw

    @classmethod
    def decode(cls, data: bytes | bytearray | memoryview) -> Greeting:
        """Parse an RMFP/1.1 greeting from wire bytes."""
        raw = bytes(data)
        if not raw or len(raw) > GREETING_MAX_LEN:
            raise ValueError(f"invalid greeting length: {len(raw)}")
        if b"\r" in raw or b"\x00" in raw:
            raise ValueError("greeting must use UNIX '\\n' line endings without NUL bytes")
        if not raw.endswith(b"\n\n"):
            raise ValueError("greeting must terminate with an empty line ('\\n\\n')")
        try:
            text = raw.decode("ascii")
        except UnicodeDecodeError as exc:
            raise ValueError("greeting must be valid ASCII") from exc

        # Drop trailing "\n\n" and split header lines
        lines = text[:-2].split("\n")
        if not lines or lines[0] != RMFP_1_1_IDENTIFIER:
            first_line = lines[0] if lines else ""
            raise ValueError(f"unsupported or invalid protocol header: {first_line!r}")

        message_size = 32
        for line in lines[1:]:
            if not line:
                raise ValueError("unexpected empty line inside greeting header")
            if ":" not in line:
                raise ValueError(f"malformed greeting attribute line: {line!r}")
            key, raw_val = line.split(":", 1)
            key = key.strip()
            val = raw_val.strip()
            if key in ("Message-Size", "NumHeader-Format"):
                if val == "16":
                    message_size = 16
                elif val == "32":
                    message_size = 32
                else:
                    raise ValueError(f"invalid {key} value: {val!r}")
            else:
                raise ValueError(f"unknown greeting attribute: {key!r}")

        return cls(message_size=message_size)


@dataclass(frozen=True)
class AddressHeader:
    """RemoteFile binary message address header (2-byte low or 4-byte high form)."""

    address: int
    more_bit: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.address, int) or isinstance(self.address, bool):
            raise ValueError("address must be an integer")
        if self.address < 0 or self.address > HIGH_ADDR_MAX:
            raise ValueError(f"address out of range: 0x{self.address:X} (must be 0..0x{HIGH_ADDR_MAX:X})")

    @property
    def is_high(self) -> bool:
        """Return True if this address uses the 4-byte high address form."""
        return self.address >= HIGH_ADDR_MIN

    @property
    def encoded_size(self) -> int:
        """Return encoded header size in bytes (2 or 4)."""
        return 4 if self.is_high else 2

    def encode(self) -> bytes:
        """Encode the address header to Big-Endian wire bytes."""
        return encode_address_header(self.address, self.more_bit)

    @classmethod
    def decode(cls,
               data: bytes | bytearray | memoryview,
               offset: int = 0,
               end: int | None = None) -> tuple[int, AddressHeader]:
        """Decode an AddressHeader from data[offset:end].

        Returns:
            A tuple ``(bytes_consumed, AddressHeader)``.
        """
        return decode_address_header(data, offset, end)


def needed_address_size(address: int) -> int:
    """Return the encoded AddressHeader size (2 or 4 bytes) for an address."""
    if not isinstance(address, int) or isinstance(address, bool) or address < 0 or address > HIGH_ADDR_MAX:
        raise ValueError(f"address out of range: {address!r}")
    return 2 if address < HIGH_ADDR_MIN else 4


def encode_address_header(address: int, more_bit: bool = False) -> bytes:
    """Encode a RemoteFile AddressHeader into 2 or 4 Big-Endian bytes."""
    if not isinstance(address, int) or isinstance(address, bool) or address < 0 or address > HIGH_ADDR_MAX:
        raise ValueError(f"address out of range: {address!r}")
    if address < HIGH_ADDR_MIN:
        value = address | (MORE_BIT_LOW_ADDR if more_bit else 0)
        return _ST_BE_U16.pack(value)
    value = HIGH_ADDR_BIT | address | (MORE_BIT_HIGH_ADDR if more_bit else 0)
    return _ST_BE_U32.pack(value)


def decode_address_header(data: bytes | bytearray | memoryview,
                          offset: int = 0,
                          end: int | None = None) -> tuple[int, AddressHeader]:
    """Decode a RemoteFile AddressHeader from data[offset:end].

    Returns:
        A tuple ``(bytes_consumed, AddressHeader)``.

    Raises:
        ValueError: If the buffer is too short to contain the header.
    """
    if end is None:
        end = len(data)
    if offset < 0 or offset >= end:
        raise ValueError("buffer too short for AddressHeader")
    first_byte = data[offset]
    more_bit = bool(first_byte & MORE_BIT_U8)
    if first_byte & HIGH_ADDR_BIT_U8:
        if offset + 4 > end:
            raise ValueError("buffer too short for 4-byte high AddressHeader")
        raw_val = _ST_BE_U32.unpack_from(data, offset)[0]
        address = raw_val & HIGH_ADDR_MAX
        return 4, AddressHeader(address=address, more_bit=more_bit)
    if offset + 2 > end:
        raise ValueError("buffer too short for 2-byte low AddressHeader")
    raw_val = _ST_BE_U16.unpack_from(data, offset)[0]
    address = raw_val & LOW_ADDR_MAX
    return 2, AddressHeader(address=address, more_bit=more_bit)


@dataclass(frozen=True)
class FileInfo:
    """Metadata describing a published RemoteFile virtual file."""

    name: str
    size: int
    address: int = INVALID_ADDRESS
    file_type: FileType = FileType.FIXED
    digest_type: DigestType = DigestType.NONE
    digest_data: bytes = b""

    def __post_init__(self) -> None:
        _encode_ascii_name(self.name, FILE_INFO_MAX_NAME_LEN, allow_empty=False)
        if not isinstance(self.size, int) or isinstance(self.size, bool) or self.size < 0:
            raise ValueError(f"invalid file size: {self.size!r}")
        if self.size > CMD_AREA_START_ADDRESS:
            raise ValueError(f"file size exceeds addressable space: {self.size}")
        if self.address != INVALID_ADDRESS:
            _validate_file_address(self.address)
            if self.size > CMD_AREA_START_ADDRESS - self.address:
                raise ValueError(
                    f"file range [0x{self.address:X}, 0x{self.address + self.size:X}) "
                    "overlaps the Control Area"
                )
        if not isinstance(self.file_type, FileType):
            raise ValueError(f"invalid file_type: {self.file_type!r}")
        if not isinstance(self.digest_type, DigestType):
            raise ValueError(f"invalid digest_type: {self.digest_type!r}")
        if self.digest_type == DigestType.NONE:
            if self.digest_data and len(self.digest_data) != SHA256_SIZE:
                raise ValueError(f"digest_data must be empty or {SHA256_SIZE} bytes")
        elif self.digest_type == DigestType.SHA256:
            if len(self.digest_data) != SHA256_SIZE:
                raise ValueError(f"SHA-256 digest_data must be exactly {SHA256_SIZE} bytes")


@dataclass(frozen=True)
class AckCmd:
    """Acknowledge control command (RMF_CMD_ACK)."""


@dataclass(frozen=True)
class AcceptHeaderCmd:
    """Handshake accepted control command with server-assigned ConnectionId (RMF_CMD_ACCEPT_HEADER)."""

    connection_id: int

    def __post_init__(self) -> None:
        _validate_uint32(self.connection_id, "connection_id")


@dataclass(frozen=True)
class NackCmd:
    """Negative acknowledge control command with error code and optional node name (RMF_CMD_NACK)."""

    error_code: int
    name: str = ""

    def __post_init__(self) -> None:
        _validate_uint32(self.error_code, "error_code")
        _encode_ascii_name(self.name, NACK_MAX_NAME_LEN, allow_empty=True)


@dataclass(frozen=True)
class PublishFileCmd:
    """Publish / announce file control command (RMF_CMD_FILE_INFO / RMF_CMD_PUBLISH_FILE)."""

    file_info: FileInfo


@dataclass(frozen=True)
class RevokeFileCmd:
    """Revoke / unmap a published file control command (RMF_CMD_REVOKE_FILE)."""

    address: int

    def __post_init__(self) -> None:
        _validate_file_address(self.address)


@dataclass(frozen=True)
class OpenFileCmd:
    """Open a published remote file control command (RMF_CMD_FILE_OPEN)."""

    address: int

    def __post_init__(self) -> None:
        _validate_file_address(self.address)


@dataclass(frozen=True)
class CloseFileCmd:
    """Close an opened remote file control command (RMF_CMD_FILE_CLOSE)."""

    address: int

    def __post_init__(self) -> None:
        _validate_file_address(self.address)


@dataclass(frozen=True)
class HeartbeatRequestCmd:
    """Heartbeat request diagnostic command (RMF_CMD_HEARTBEAT_RQST)."""


@dataclass(frozen=True)
class HeartbeatResponseCmd:
    """Heartbeat response diagnostic command (RMF_CMD_HEARTBEAT_RSP)."""


@dataclass(frozen=True)
class PingRequestCmd:
    """Ping request diagnostic command (RMF_CMD_PING_RQST)."""

    address: int
    timestamp_sec: int
    timestamp_msec: int

    def __post_init__(self) -> None:
        _validate_uint32(self.address, "address")
        _validate_uint32(self.timestamp_sec, "timestamp_sec")
        _validate_uint32(self.timestamp_msec, "timestamp_msec")


@dataclass(frozen=True)
class PingResponseCmd:
    """Ping response diagnostic command (RMF_CMD_PING_RSP)."""

    address: int
    timestamp_sec: int
    timestamp_msec: int

    def __post_init__(self) -> None:
        _validate_uint32(self.address, "address")
        _validate_uint32(self.timestamp_sec, "timestamp_sec")
        _validate_uint32(self.timestamp_msec, "timestamp_msec")


Command: TypeAlias = (
    AckCmd
    | AcceptHeaderCmd
    | NackCmd
    | PublishFileCmd
    | RevokeFileCmd
    | OpenFileCmd
    | CloseFileCmd
    | HeartbeatRequestCmd
    | HeartbeatResponseCmd
    | PingRequestCmd
    | PingResponseCmd
)


def _encode_publish_file(file_info: FileInfo) -> bytes:
    """Encode a FileInfo into an RMF_CMD_FILE_INFO / PUBLISH_FILE payload."""
    if file_info.address == INVALID_ADDRESS:
        raise ValueError("FileInfo must have a valid start address before encoding")
    name_bytes = _encode_ascii_name(file_info.name, FILE_INFO_MAX_NAME_LEN, allow_empty=False)
    digest_bytes = (
        file_info.digest_data if file_info.digest_type == DigestType.SHA256 else bytes(SHA256_SIZE)
    )
    header = _ST_FILE_INFO_HEADER.pack(
        int(CmdType.PUBLISH_FILE),
        file_info.address,
        file_info.size,
        int(file_info.file_type),
        int(file_info.digest_type),
        digest_bytes,
    )
    return header + name_bytes + b"\x00"


def _encode_nack_cmd(cmd: NackCmd) -> bytes:
    """Encode an RMF_CMD_NACK payload."""
    name_bytes = _encode_ascii_name(cmd.name, NACK_MAX_NAME_LEN, allow_empty=True)
    return _ST_LE_2U32.pack(int(CmdType.NACK), cmd.error_code) + name_bytes + b"\x00"


_CMD_ENCODERS: dict[type[Command], Callable[[Any], bytes]] = {
    AckCmd: lambda _cmd: _ST_LE_U32.pack(int(CmdType.ACK)),
    AcceptHeaderCmd: lambda cmd: _ST_LE_2U32.pack(int(CmdType.ACCEPT_HEADER), cmd.connection_id),
    NackCmd: _encode_nack_cmd,
    PublishFileCmd: lambda cmd: _encode_publish_file(cmd.file_info),
    RevokeFileCmd: lambda cmd: _ST_LE_2U32.pack(int(CmdType.REVOKE_FILE), cmd.address),
    OpenFileCmd: lambda cmd: _ST_LE_2U32.pack(int(CmdType.OPEN_FILE), cmd.address),
    CloseFileCmd: lambda cmd: _ST_LE_2U32.pack(int(CmdType.CLOSE_FILE), cmd.address),
    HeartbeatRequestCmd: lambda _cmd: _ST_LE_U32.pack(int(CmdType.HEARTBEAT_RQST)),
    HeartbeatResponseCmd: lambda _cmd: _ST_LE_U32.pack(int(CmdType.HEARTBEAT_RSP)),
    PingRequestCmd: lambda cmd: _ST_LE_4U32.pack(
        int(CmdType.PING_RQST), cmd.address, cmd.timestamp_sec, cmd.timestamp_msec
    ),
    PingResponseCmd: lambda cmd: _ST_LE_4U32.pack(
        int(CmdType.PING_RSP), cmd.address, cmd.timestamp_sec, cmd.timestamp_msec
    ),
}


def encode_command(cmd: Command) -> bytes:
    """Encode a RemoteFile v1.1 control command into Little-Endian payload bytes."""
    encoder = _CMD_ENCODERS.get(type(cmd))
    if encoder is None:
        raise TypeError(f"unsupported command type: {type(cmd).__name__}")
    return encoder(cmd)


def _decode_simple_cmd(cmd_type: CmdType, payload_len: int) -> Command:
    """Decode 4-byte zero-argument control commands."""
    if payload_len != CMD_TYPE_SIZE:
        raise ValueError(f"{cmd_type.name} command must be exactly {CMD_TYPE_SIZE} bytes (got {payload_len})")
    if cmd_type == CmdType.ACK:
        return AckCmd()
    if cmd_type == CmdType.HEARTBEAT_RQST:
        return HeartbeatRequestCmd()
    return HeartbeatResponseCmd()


def _decode_u32_arg_cmd(cmd_type: CmdType, data: bytes | bytearray | memoryview,
                        offset: int, payload_len: int) -> Command:
    """Decode 8-byte control commands with a single U32LE argument."""
    if payload_len != 8:
        raise ValueError(f"{cmd_type.name} command must be exactly 8 bytes (got {payload_len})")
    arg = _ST_LE_U32.unpack_from(data, offset + CMD_TYPE_SIZE)[0]
    if cmd_type == CmdType.ACCEPT_HEADER:
        return AcceptHeaderCmd(connection_id=arg)
    if cmd_type == CmdType.REVOKE_FILE:
        return RevokeFileCmd(address=arg)
    if cmd_type == CmdType.OPEN_FILE:
        return OpenFileCmd(address=arg)
    return CloseFileCmd(address=arg)


def _decode_ping_cmd(cmd_type: CmdType, data: bytes | bytearray | memoryview,
                     offset: int, payload_len: int) -> Command:
    """Decode 16-byte Ping request/response commands."""
    if payload_len != 16:
        raise ValueError(f"{cmd_type.name} command must be exactly 16 bytes (got {payload_len})")
    _, address, ts_sec, ts_msec = _ST_LE_4U32.unpack_from(data, offset)
    if cmd_type == CmdType.PING_RQST:
        return PingRequestCmd(address=address, timestamp_sec=ts_sec, timestamp_msec=ts_msec)
    return PingResponseCmd(address=address, timestamp_sec=ts_sec, timestamp_msec=ts_msec)


def _decode_nack_cmd(data: bytes | bytearray | memoryview, offset: int, end: int) -> NackCmd:
    """Decode an RMF_CMD_NACK payload."""
    payload_len = end - offset
    if payload_len < NACK_HEADER_SIZE + 1:
        raise ValueError(f"NACK command too short: {payload_len} bytes (minimum {NACK_HEADER_SIZE + 1})")
    error_code = _ST_LE_U32.unpack_from(data, offset + CMD_TYPE_SIZE)[0]
    name = _decode_null_terminated_ascii(data, offset + NACK_HEADER_SIZE, end, allow_empty=True)
    return NackCmd(error_code=error_code, name=name)


def _decode_publish_file_cmd(data: bytes | bytearray | memoryview, offset: int, end: int) -> PublishFileCmd:
    """Decode an RMF_CMD_FILE_INFO / PUBLISH_FILE payload."""
    payload_len = end - offset
    if payload_len < FILE_INFO_HEADER_SIZE + 2:
        raise ValueError(f"PUBLISH_FILE command too short: {payload_len} bytes")
    _, address, size, raw_file_type, raw_digest_type, digest_bytes = _ST_FILE_INFO_HEADER.unpack_from(data, offset)
    try:
        file_type = FileType(raw_file_type)
    except ValueError as exc:
        raise ValueError(f"unsupported FileType value: {raw_file_type}") from exc
    try:
        digest_type = DigestType(raw_digest_type)
    except ValueError as exc:
        raise ValueError(f"unsupported DigestType value: {raw_digest_type}") from exc
    name = _decode_null_terminated_ascii(data, offset + FILE_INFO_HEADER_SIZE, end, allow_empty=False)
    digest_data = bytes(digest_bytes) if digest_type == DigestType.SHA256 else b""
    file_info = FileInfo(
        name=name,
        size=size,
        address=address,
        file_type=file_type,
        digest_type=digest_type,
        digest_data=digest_data,
    )
    return PublishFileCmd(file_info=file_info)


def decode_command(data: bytes | bytearray | memoryview,
                   offset: int = 0,
                   end: int | None = None) -> Command:
    """Decode a RemoteFile v1.1 control command from Little-Endian payload bytes.

    Raises:
        ValueError: If the payload is truncated, exceeds 1024 bytes, has an
            unknown command identifier, or fails field validation.
    """
    if end is None:
        end = len(data)
    payload_len = end - offset
    if offset < 0 or payload_len < CMD_TYPE_SIZE:
        raise ValueError(f"command payload too short: {payload_len} bytes")
    if payload_len > CMD_AREA_SIZE:
        raise ValueError(f"command payload length {payload_len} exceeds Control Area size {CMD_AREA_SIZE}")

    raw_cmd_type = _ST_LE_U32.unpack_from(data, offset)[0]
    try:
        cmd_type = CmdType(raw_cmd_type)
    except ValueError as exc:
        raise ValueError(f"unsupported command type: {raw_cmd_type}") from exc

    if cmd_type in (CmdType.ACK, CmdType.HEARTBEAT_RQST, CmdType.HEARTBEAT_RSP):
        return _decode_simple_cmd(cmd_type, payload_len)
    if cmd_type in (CmdType.ACCEPT_HEADER, CmdType.REVOKE_FILE, CmdType.OPEN_FILE, CmdType.CLOSE_FILE):
        return _decode_u32_arg_cmd(cmd_type, data, offset, payload_len)
    if cmd_type in (CmdType.PING_RQST, CmdType.PING_RSP):
        return _decode_ping_cmd(cmd_type, data, offset, payload_len)
    if cmd_type == CmdType.NACK:
        return _decode_nack_cmd(data, offset, end)
    return _decode_publish_file_cmd(data, offset, end)


def _encode_numheader(length: int, header_size: int) -> bytes:
    """Encode a message length using NumHeader16 or NumHeader32."""
    if header_size == 32:
        return numheader.encode32(length)
    if header_size == 16:
        return numheader.encode16(length)
    raise ValueError(f"unsupported header_size: {header_size} (expected 16 or 32)")


def encode_greeting_message(greeting: Greeting | None = None, header_size: int = 32) -> bytes:
    """Encode a NumHeader-framed RMFP/1.1 greeting message."""
    if greeting is None:
        greeting = Greeting(message_size=header_size)
    payload = greeting.encode()
    return _encode_numheader(len(payload), header_size) + payload


def encode_message(address: int,
                   payload: bytes | bytearray | memoryview,
                   more_bit: bool = False,
                   header_size: int = 32) -> bytes:
    """Encode a NumHeader-framed RemoteFile binary write message."""
    addr_header = encode_address_header(address, more_bit=more_bit)
    body_len = len(addr_header) + len(payload)
    return _encode_numheader(body_len, header_size) + addr_header + bytes(payload)


def encode_command_message(cmd: Command, header_size: int = 32) -> bytes:
    """Encode a NumHeader-framed RemoteFile control command targeting the Control Area."""
    cmd_payload = encode_command(cmd)
    if len(cmd_payload) > CMD_AREA_SIZE:
        raise ValueError(f"command payload length {len(cmd_payload)} exceeds Control Area size {CMD_AREA_SIZE}")
    return encode_message(CMD_AREA_START_ADDRESS, cmd_payload, more_bit=False, header_size=header_size)


def decode_frame(data: bytes | bytearray,
                 offset: int = 0,
                 end: int | None = None,
                 header_size: int = 32) -> tuple[int, bytes | None]:
    """Extract one complete NumHeader-framed message payload from a byte buffer.

    Args:
        data: Byte buffer containing one or more framed messages.
        offset: Starting byte index in ``data``.
        end: Ending byte index in ``data`` (defaults to ``len(data)``).
        header_size: NumHeader format in bits (``16`` or ``32``).

    Returns:
        ``(total_bytes_consumed, payload_bytes)`` if a complete frame is available,
        or ``(0, None)`` if more bytes are needed.
    """
    if end is None:
        end = len(data)
    if header_size == 32:
        hdr_len, payload_len = numheader.decode32(data, offset, end)
    elif header_size == 16:
        hdr_len, payload_len = numheader.decode16(data, offset, end)
    else:
        raise ValueError(f"unsupported header_size: {header_size} (expected 16 or 32)")

    if hdr_len == 0 or payload_len is None:
        return 0, None

    frame_end = offset + hdr_len + payload_len
    if frame_end > end:
        return 0, None
    return hdr_len + payload_len, bytes(data[offset + hdr_len:frame_end])


def decode_data_message(payload: bytes | bytearray | memoryview) -> tuple[AddressHeader, bytes]:
    """Decode a RemoteFile binary message payload into ``(AddressHeader, data_bytes)``."""
    hdr_len, addr_header = decode_address_header(payload, 0, len(payload))
    return addr_header, bytes(payload[hdr_len:])
