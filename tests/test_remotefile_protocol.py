"""Unit tests for apx.remotefile.protocol (RemoteFile v1.1 wire protocol)."""
# pylint: disable=missing-class-docstring, missing-function-docstring
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from apx.base import Result  # noqa: E402
from apx.remotefile import (  # noqa: E402
    CMD_AREA_SIZE,
    CMD_AREA_START_ADDRESS,
    FILE_INFO_HEADER_SIZE,
    FILE_INFO_MAX_NAME_LEN,
    HIGH_ADDR_MAX,
    HIGH_ADDR_MIN,
    INVALID_ADDRESS,
    LOW_ADDR_MAX,
    PORT_COUNT_AREA_START_ADDRESS,
    AcceptHeaderCmd,
    AckCmd,
    AddressHeader,
    CloseFileCmd,
    CmdType,
    DigestType,
    FileInfo,
    FileType,
    Greeting,
    HeartbeatRequestCmd,
    HeartbeatResponseCmd,
    NackCmd,
    OpenFileCmd,
    PingRequestCmd,
    PingResponseCmd,
    PublishFileCmd,
    RevokeFileCmd,
    decode_address_header,
    decode_command,
    decode_data_message,
    decode_frame,
    encode_address_header,
    encode_command,
    encode_command_message,
    encode_greeting_message,
    encode_message,
    needed_address_size,
)


class TestGreeting(unittest.TestCase):

    def test_encode_default_greeting(self):
        greeting = Greeting()
        raw = greeting.encode()
        self.assertEqual(raw, b"RMFP/1.1\nMessage-Size: 32\n\n")
        self.assertEqual(Greeting.decode(raw), greeting)

    def test_encode_message_size_16(self):
        greeting = Greeting(message_size=16)
        raw = greeting.encode()
        self.assertEqual(raw, b"RMFP/1.1\nMessage-Size: 16\n\n")
        self.assertEqual(Greeting.decode(raw), greeting)

    def test_decode_legacy_numheader_format_alias(self):
        raw = b"RMFP/1.1\nNumHeader-Format: 16\n\n"
        decoded = Greeting.decode(raw)
        self.assertEqual(decoded, Greeting(message_size=16))

    def test_decode_omitted_attributes_uses_defaults(self):
        decoded = Greeting.decode(b"RMFP/1.1\n\n")
        self.assertEqual(decoded, Greeting(message_size=32))

    def test_encode_greeting_message_framing(self):
        framed = encode_greeting_message()
        expected_payload = b"RMFP/1.1\nMessage-Size: 32\n\n"
        self.assertEqual(framed[0], len(expected_payload))
        self.assertEqual(framed[1:], expected_payload)

        consumed, payload = decode_frame(framed)
        self.assertEqual(consumed, len(framed))
        self.assertIsNotNone(payload)
        assert payload is not None
        self.assertEqual(Greeting.decode(payload), Greeting())

    def test_invalid_greetings_raise_value_error(self):
        invalid_cases = [
            b"",
            b"RMFP/1.0\nNumHeader-Format: 32\n\n",
            b"RMFP/1.1\r\nMessage-Size: 32\r\n\r\n",
            b"RMFP/1.1\nMessage-Size: 32\n",  # missing trailing empty line
            b"RMFP/1.1\nMessage-Size: 64\n\n",
            b"RMFP/1.1\nUnknown-Attr: 1\n\n",
            b"RMFP/1.1\nMalformedLine\n\n",
            b"RMFP/1.1\n\x00\n\n",
            b"RMFP/1.1\n" + b"A" * 120 + b"\n\n",  # > 127 bytes
        ]
        for raw in invalid_cases:
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    Greeting.decode(raw)

    def test_invalid_greeting_constructor(self):
        with self.assertRaises(ValueError):
            Greeting(message_size=64)


class TestAddressHeader(unittest.TestCase):

    def test_needed_address_size(self):
        self.assertEqual(needed_address_size(0), 2)
        self.assertEqual(needed_address_size(LOW_ADDR_MAX), 2)
        self.assertEqual(needed_address_size(HIGH_ADDR_MIN), 4)
        self.assertEqual(needed_address_size(CMD_AREA_START_ADDRESS), 4)
        self.assertEqual(needed_address_size(HIGH_ADDR_MAX), 4)

    def test_low_address_vectors(self):
        vectors = [
            (0x0000, False, b"\x00\x00"),
            (0x0000, True, b"\x40\x00"),
            (0x0123, False, b"\x01\x23"),
            (0x0123, True, b"\x41\x23"),
            (LOW_ADDR_MAX, False, b"\x3f\xff"),
            (LOW_ADDR_MAX, True, b"\x7f\xff"),
        ]
        for addr, more_bit, expected in vectors:
            with self.subTest(addr=hex(addr), more_bit=more_bit):
                hdr = AddressHeader(addr, more_bit)
                self.assertFalse(hdr.is_high)
                self.assertEqual(hdr.encoded_size, 2)
                raw = hdr.encode()
                self.assertEqual(raw, expected)
                consumed, decoded = AddressHeader.decode(raw)
                self.assertEqual(consumed, 2)
                self.assertEqual(decoded, hdr)

    def test_high_address_vectors(self):
        vectors = [
            (HIGH_ADDR_MIN, False, b"\x80\x00\x40\x00"),
            (HIGH_ADDR_MIN, True, b"\xc0\x00\x40\x00"),
            (PORT_COUNT_AREA_START_ADDRESS, False, b"\x88\x00\x00\x00"),
            (CMD_AREA_START_ADDRESS, False, b"\xbf\xff\xfc\x00"),
            (CMD_AREA_START_ADDRESS, True, b"\xff\xff\xfc\x00"),
            (HIGH_ADDR_MAX, False, b"\xbf\xff\xff\xff"),
            (HIGH_ADDR_MAX, True, b"\xff\xff\xff\xff"),
        ]
        for addr, more_bit, expected in vectors:
            with self.subTest(addr=hex(addr), more_bit=more_bit):
                hdr = AddressHeader(addr, more_bit)
                self.assertTrue(hdr.is_high)
                self.assertEqual(hdr.encoded_size, 4)
                raw = hdr.encode()
                self.assertEqual(raw, expected)
                consumed, decoded = decode_address_header(raw)
                self.assertEqual(consumed, 4)
                self.assertEqual(decoded, hdr)

    def test_decode_with_offset_and_end(self):
        buf = b"\xaa\xbb\xbf\xff\xfc\x00\xcc"
        consumed, decoded = decode_address_header(buf, offset=2, end=6)
        self.assertEqual(consumed, 4)
        self.assertEqual(decoded, AddressHeader(CMD_AREA_START_ADDRESS, more_bit=False))

    def test_invalid_address_values_and_truncated_buffers(self):
        for bad_addr in (-1, HIGH_ADDR_MAX + 1, True):
            with self.assertRaises(ValueError):
                encode_address_header(bad_addr)
            with self.assertRaises(ValueError):
                AddressHeader(bad_addr)

        for truncated in (b"", b"\x00", b"\x80", b"\x80\x00", b"\x80\x00\x40"):
            with self.subTest(truncated=truncated):
                with self.assertRaises(ValueError):
                    decode_address_header(truncated)


class TestControlCommands(unittest.TestCase):

    def test_ack_command(self):
        raw = encode_command(AckCmd())
        self.assertEqual(raw, struct.pack("<I", CmdType.ACK))
        self.assertEqual(decode_command(raw), AckCmd())

    def test_accept_header_command(self):
        cmd = AcceptHeaderCmd(connection_id=0x12345678)
        raw = encode_command(cmd)
        self.assertEqual(raw, struct.pack("<II", CmdType.ACCEPT_HEADER, 0x12345678))
        self.assertEqual(decode_command(raw), cmd)

    def test_nack_command_with_and_without_name(self):
        cmd_empty = NackCmd(error_code=Result.INVALID_HEADER_ERROR.value)
        raw_empty = encode_command(cmd_empty)
        self.assertEqual(len(raw_empty), 9)
        self.assertEqual(raw_empty, struct.pack("<II", CmdType.NACK, 65) + b"\x00")
        self.assertEqual(decode_command(raw_empty), cmd_empty)

        cmd_named = NackCmd(error_code=Result.NODE_ALREADY_EXISTS_ERROR.value, name="SimpleClient")
        raw_named = encode_command(cmd_named)
        self.assertEqual(raw_named, struct.pack("<II", CmdType.NACK, 21) + b"SimpleClient\x00")
        self.assertEqual(decode_command(raw_named), cmd_named)

    def test_nack_decode_validation(self):
        # Too short (missing NUL)
        with self.assertRaises(ValueError):
            decode_command(struct.pack("<II", CmdType.NACK, 1))
        # Missing NUL terminator
        with self.assertRaises(ValueError):
            decode_command(struct.pack("<II", CmdType.NACK, 1) + b"Node")
        # Stray bytes after NUL
        with self.assertRaises(ValueError):
            decode_command(struct.pack("<II", CmdType.NACK, 1) + b"Node\x00extra")

    def test_publish_file_command_without_digest(self):
        file_info = FileInfo(
            name="SimpleClient.apx",
            size=64,
            address=0x04000000,
            file_type=FileType.FIXED,
            digest_type=DigestType.NONE,
        )
        cmd = PublishFileCmd(file_info=file_info)
        raw = encode_command(cmd)
        self.assertEqual(len(raw), FILE_INFO_HEADER_SIZE + len("SimpleClient.apx") + 1)
        expected = (
            struct.pack("<IIIHH32s", CmdType.PUBLISH_FILE, 0x04000000, 64, FileType.FIXED, DigestType.NONE, bytes(32))
            + b"SimpleClient.apx\x00"
        )
        self.assertEqual(raw, expected)
        self.assertEqual(decode_command(raw), cmd)

    def test_publish_file_command_with_sha256_and_file_types(self):
        digest = bytes(range(32))
        for file_type in FileType:
            with self.subTest(file_type=file_type):
                file_info = FileInfo(
                    name="Node.out",
                    size=128,
                    address=0x00000000,
                    file_type=file_type,
                    digest_type=DigestType.SHA256,
                    digest_data=digest,
                )
                cmd = PublishFileCmd(file_info=file_info)
                raw = encode_command(cmd)
                self.assertEqual(decode_command(raw), cmd)

    def test_publish_file_validation_errors(self):
        # Retired SHA-1 digest_type = 1 must be rejected on decode
        retired_sha1 = (
            struct.pack("<IIIHH32s", CmdType.PUBLISH_FILE, 0, 10, FileType.FIXED, 1, bytes(32))
            + b"Node.apx\x00"
        )
        with self.assertRaises(ValueError):
            decode_command(retired_sha1)

        # Unknown FileType
        bad_file_type = (
            struct.pack("<IIIHH32s", CmdType.PUBLISH_FILE, 0, 10, 99, DigestType.NONE, bytes(32))
            + b"Node.apx\x00"
        )
        with self.assertRaises(ValueError):
            decode_command(bad_file_type)

        # Missing NUL terminator
        no_nul = (
            struct.pack("<IIIHH32s", CmdType.PUBLISH_FILE, 0, 10, FileType.FIXED, DigestType.NONE, bytes(32))
            + b"Node.apx"
        )
        with self.assertRaises(ValueError):
            decode_command(no_nul)

        # Empty name
        empty_name = (
            struct.pack("<IIIHH32s", CmdType.PUBLISH_FILE, 0, 10, FileType.FIXED, DigestType.NONE, bytes(32))
            + b"\x00"
        )
        with self.assertRaises(ValueError):
            decode_command(empty_name)

        # Encoding FileInfo without assigned address
        unassigned = FileInfo(name="Node.apx", size=10, address=INVALID_ADDRESS)
        with self.assertRaises(ValueError):
            encode_command(PublishFileCmd(unassigned))

        # File overlapping control area
        with self.assertRaises(ValueError):
            FileInfo(name="Node.out", size=16, address=CMD_AREA_START_ADDRESS - 8)

        # Name exceeding maximum 975 bytes
        with self.assertRaises(ValueError):
            FileInfo(name="A" * (FILE_INFO_MAX_NAME_LEN + 1), size=10, address=0)

        # Wrong SHA-256 digest length
        with self.assertRaises(ValueError):
            FileInfo(name="Node.apx", size=10, address=0, digest_type=DigestType.SHA256, digest_data=b"\x01" * 16)

    def test_revoke_open_close_commands(self):
        for cmd_cls, cmd_type, addr in (
            (RevokeFileCmd, CmdType.REVOKE_FILE, 0x00000400),
            (OpenFileCmd, CmdType.OPEN_FILE, 0x08000000),
            (CloseFileCmd, CmdType.CLOSE_FILE, 0x04000000),
        ):
            with self.subTest(cmd_cls=cmd_cls.__name__):
                cmd = cmd_cls(address=addr)
                raw = encode_command(cmd)
                self.assertEqual(raw, struct.pack("<II", cmd_type, addr))
                self.assertEqual(decode_command(raw), cmd)

        with self.assertRaises(ValueError):
            OpenFileCmd(address=CMD_AREA_START_ADDRESS)
        with self.assertRaises(ValueError):
            CloseFileCmd(address=CMD_AREA_START_ADDRESS)
        with self.assertRaises(ValueError):
            RevokeFileCmd(address=CMD_AREA_START_ADDRESS)

    def test_diagnostic_commands(self):
        for cmd in (
            HeartbeatRequestCmd(),
            HeartbeatResponseCmd(),
            PingRequestCmd(address=0xFFFFFFFF, timestamp_sec=100, timestamp_msec=250),
            PingResponseCmd(address=0x00000100, timestamp_sec=100, timestamp_msec=250),
        ):
            with self.subTest(cmd=cmd):
                raw = encode_command(cmd)
                self.assertEqual(decode_command(raw), cmd)

    def test_decode_command_error_cases(self):
        # Too short
        with self.assertRaises(ValueError):
            decode_command(b"\x00\x01")
        # Unknown command ID
        with self.assertRaises(ValueError):
            decode_command(struct.pack("<I", 999))
        # Wrong length for ACK
        with self.assertRaises(ValueError):
            decode_command(struct.pack("<II", CmdType.ACK, 0))
        # Wrong length for OPEN_FILE
        with self.assertRaises(ValueError):
            decode_command(struct.pack("<III", CmdType.OPEN_FILE, 0, 0))
        # Exceeds Control Area 1024 bytes
        with self.assertRaises(ValueError):
            decode_command(bytes(CMD_AREA_SIZE + 1))


class TestFramingAndMessages(unittest.TestCase):

    def test_four_framing_scenarios(self):
        scenarios = [
            # (address, payload, more_bit, header_size, expected_numhdr_len, expected_addr_len)
            (0x0000, b"\x01\x02", False, 32, 1, 2),          # Short & Low
            (0x0010, bytes(200), True, 32, 4, 2),            # Long & Low (NumHeader32)
            (0x0010, bytes(200), False, 16, 2, 2),           # Long & Low (NumHeader16)
            (0x08000000, b"\x01\x00", False, 32, 1, 4),      # Short & High
            (0x04000000, bytes(256), True, 32, 4, 4),        # Long & High (NumHeader32)
        ]
        for addr, data, more_bit, hdr_size, exp_nh, exp_ah in scenarios:
            with self.subTest(addr=hex(addr), size=len(data), hdr_size=hdr_size):
                frame = encode_message(addr, data, more_bit=more_bit, header_size=hdr_size)
                self.assertEqual(len(frame), exp_nh + exp_ah + len(data))

                consumed, payload = decode_frame(frame, header_size=hdr_size)
                self.assertEqual(consumed, len(frame))
                self.assertIsNotNone(payload)
                assert payload is not None

                addr_hdr, body = decode_data_message(payload)
                self.assertEqual(addr_hdr, AddressHeader(address=addr, more_bit=more_bit))
                self.assertEqual(body, data)

    def test_streaming_partial_and_concatenated_frames(self):
        frame1 = encode_command_message(AcceptHeaderCmd(connection_id=42))
        frame2 = encode_message(0x0004, b"\xde\xad\xbe\xef")
        stream = frame1 + frame2

        # Every truncated prefix of frame1 must yield (0, None)
        for prefix_len in range(len(frame1)):
            consumed, payload = decode_frame(stream[:prefix_len])
            self.assertEqual((consumed, payload), (0, None))

        # Decode both frames sequentially using offset
        consumed1, payload1 = decode_frame(stream, offset=0)
        self.assertEqual(consumed1, len(frame1))
        assert payload1 is not None
        hdr1, body1 = decode_data_message(payload1)
        self.assertEqual(hdr1, AddressHeader(CMD_AREA_START_ADDRESS, more_bit=False))
        self.assertEqual(decode_command(body1), AcceptHeaderCmd(connection_id=42))

        consumed2, payload2 = decode_frame(stream, offset=consumed1)
        self.assertEqual(consumed2, len(frame2))
        assert payload2 is not None
        hdr2, body2 = decode_data_message(payload2)
        self.assertEqual(hdr2, AddressHeader(0x0004, more_bit=False))
        self.assertEqual(body2, b"\xde\xad\xbe\xef")

    def test_encode_command_message_control_area_layout(self):
        cmd = OpenFileCmd(address=PORT_COUNT_AREA_START_ADDRESS)
        frame = encode_command_message(cmd)
        # 1-byte NumHeader (12 = 4-byte high addr + 8-byte cmd)
        # + 4-byte Control Area address (0xBFFFFC00)
        # + 8-byte OpenFileCmd (10, 0x08000000)
        expected = bytes([12]) + b"\xbf\xff\xfc\x00" + struct.pack("<II", CmdType.OPEN_FILE, 0x08000000)
        self.assertEqual(frame, expected)


if __name__ == "__main__":
    unittest.main()
