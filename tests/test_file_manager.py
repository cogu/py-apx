"""Unit tests for File, FileMap, FileManager, and TestConnection."""
# pylint: disable=missing-class-docstring, missing-function-docstring
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from apx.base import Result  # noqa: E402
from apx.remotefile import (  # noqa: E402
    CMD_AREA_START_ADDRESS,
    DEFINITION_ADDRESS_ALIGNMENT,
    DEFINITION_ADDRESS_START,
    PORT_COUNT_ADDRESS_ALIGNMENT,
    PORT_COUNT_ADDRESS_START,
    PORT_DATA_ADDRESS_ALIGNMENT,
    PORT_DATA_ADDRESS_START,
    USER_DEFINED_ADDRESS_ALIGNMENT,
    USER_DEFINED_ADDRESS_START,
    AcceptHeaderCmd,
    AddressHeader,
    ApxFileType,
    CloseFileCmd,
    File,
    FileInfo,
    FileManager,
    FileMap,
    Greeting,
    HeartbeatRequestCmd,
    HeartbeatResponseCmd,
    NackCmd,
    OpenFileCmd,
    PingRequestCmd,
    PingResponseCmd,
    PublishFileCmd,
    RevokeFileCmd,
    encode_message,
    infer_apx_file_type,
)
from apx.transport import TestConnection  # noqa: E402


class TestFile(unittest.TestCase):

    def test_infer_apx_file_type(self):
        self.assertEqual(infer_apx_file_type("Node.apx"), ApxFileType.DEFINITION)
        self.assertEqual(infer_apx_file_type("Node.out"), ApxFileType.PROVIDE_PORT_DATA)
        self.assertEqual(infer_apx_file_type("Node.in"), ApxFileType.REQUIRE_PORT_DATA)
        self.assertEqual(infer_apx_file_type("Node.cout"), ApxFileType.PROVIDE_PORT_COUNT)
        self.assertEqual(infer_apx_file_type("Node.cin"), ApxFileType.REQUIRE_PORT_COUNT)
        self.assertEqual(infer_apx_file_type("custom.bin"), ApxFileType.UNKNOWN)

    def test_file_lifecycle_callbacks_and_range(self):
        events: list[str] = []
        f = File(FileInfo(name="Node.out", size=16, address=0x100), is_remote=False)
        f.on_open = lambda file_obj: events.append(f"open:{file_obj.name}")
        f.on_close = lambda file_obj: events.append(f"close:{file_obj.name}")
        f.on_write = lambda file_obj, off, data: events.append(f"write:{off}:{len(data)}")
        f.on_revoke = lambda file_obj: events.append(f"revoke:{file_obj.name}")

        self.assertEqual(f.end_address, 0x110)
        self.assertTrue(f.address_in_range(0x100, 16))
        self.assertTrue(f.address_in_range(0x104, 4))
        self.assertFalse(f.address_in_range(0x0FF, 1))
        self.assertFalse(f.address_in_range(0x108, 9))

        f.open()
        f.open()  # idempotent
        f.notify_write(4, b"\x01\x02")
        f.notify_revoke()  # closes then revokes
        f.close()  # already closed, no-op

        self.assertFalse(f.is_open)
        self.assertEqual(events, ["open:Node.out", "write:4:2", "close:Node.out", "revoke:Node.out"])


class TestFileMap(unittest.TestCase):

    def test_auto_assign_regions_and_alignment(self):
        fmap = FileMap(is_remote=False)

        out1 = fmap.add(FileInfo(name="NodeA.out", size=12))
        out2 = fmap.add(FileInfo(name="NodeB.out", size=20))
        apx1 = fmap.add(FileInfo(name="NodeA.apx", size=120))
        apx2 = fmap.add(FileInfo(name="NodeB.apx", size=50))
        cout1 = fmap.add(FileInfo(name="NodeA.cout", size=4))
        cin1 = fmap.add(FileInfo(name="NodeA.cin", size=6))
        user1 = fmap.add(FileInfo(name="extra.dat", size=100))
        user2 = fmap.add(FileInfo(name="extra2.dat", size=50))

        self.assertEqual(out1.address, PORT_DATA_ADDRESS_START)
        self.assertEqual(out2.address, PORT_DATA_ADDRESS_START + PORT_DATA_ADDRESS_ALIGNMENT)
        self.assertEqual(apx1.address, DEFINITION_ADDRESS_START)
        self.assertEqual(apx2.address, DEFINITION_ADDRESS_START + DEFINITION_ADDRESS_ALIGNMENT)
        self.assertEqual(cout1.address, PORT_COUNT_ADDRESS_START)
        self.assertEqual(cin1.address, PORT_COUNT_ADDRESS_START + PORT_COUNT_ADDRESS_ALIGNMENT)
        self.assertEqual(user1.address, USER_DEFINED_ADDRESS_START)
        self.assertEqual(user2.address, USER_DEFINED_ADDRESS_START + USER_DEFINED_ADDRESS_ALIGNMENT)
        self.assertEqual(len(fmap), 8)

    def test_explicit_addresses_lookup_and_removal(self):
        fmap = FileMap(is_remote=True)
        f2 = fmap.add(FileInfo(name="B.in", size=8, address=0x400))
        f1 = fmap.add(FileInfo(name="A.in", size=16, address=0x000))

        self.assertEqual([f.name for f in fmap], ["A.in", "B.in"])
        self.assertIs(fmap.find_by_address(0x000), f1)
        self.assertIs(fmap.find_by_address(0x00F), f1)
        self.assertIsNone(fmap.find_by_address(0x010))
        self.assertIs(fmap.find_by_address(0x407), f2)
        self.assertIs(fmap.find_by_start_address(0x400), f2)
        self.assertIsNone(fmap.find_by_start_address(0x401))
        self.assertIs(fmap.find_by_name("A.in"), f1)

        removed = fmap.remove(f1)
        self.assertIs(removed, f1)
        self.assertIsNone(fmap.find_by_name("A.in"))
        self.assertIsNone(fmap.find_by_address(0x000))
        self.assertEqual(len(fmap), 1)

    def test_overlap_and_duplicate_name_rejected(self):
        fmap = FileMap()
        fmap.add(FileInfo(name="A.out", size=16, address=0x100))

        # Duplicate name
        with self.assertRaises(ValueError):
            fmap.add(FileInfo(name="A.out", size=8, address=0x200))

        # Exact same address
        with self.assertRaises(ValueError):
            fmap.add(FileInfo(name="B.out", size=4, address=0x100))

        # Overlapping tail
        with self.assertRaises(ValueError):
            fmap.add(FileInfo(name="C.out", size=8, address=0x108))

        # Overlapping head
        with self.assertRaises(ValueError):
            fmap.add(FileInfo(name="D.out", size=8, address=0x0FC))

        # Adjacent before and after are allowed
        fmap.add(FileInfo(name="Before.out", size=16, address=0x0F0))
        fmap.add(FileInfo(name="After.out", size=16, address=0x110))
        self.assertEqual(len(fmap), 3)


class TestFileManager(unittest.TestCase):

    def _setup_pair(self, max_chunk_size: int = 1024) -> tuple[FileManager, TestConnection]:
        conn = TestConnection(header_size=32)
        fm = FileManager(header_size=32, max_chunk_size=max_chunk_size)
        conn.attach_file_manager(fm)
        return fm, conn

    def test_handshake_publishes_pre_registered_local_files(self):
        fm, conn = self._setup_pair()
        connected_ids: list[int] = []
        fm.on_connected = connected_ids.append

        apx_file = fm.create_local_file(FileInfo(name="SimpleClient.apx", size=40))
        out_file = fm.create_local_file(FileInfo(name="SimpleClient.out", size=4))
        self.assertEqual(conn.sent_bytes, b"")  # nothing sent before handshake

        fm.start_handshake()
        self.assertEqual(conn.pop_sent_greeting(), Greeting(message_size=32))
        self.assertFalse(fm.is_connected)

        # Server accepts header
        conn.receive_command(AcceptHeaderCmd(connection_id=7))
        self.assertTrue(fm.is_connected)
        self.assertEqual(fm.connection_id, 7)
        self.assertEqual(connected_ids, [7])

        # Local files published in address order (.out at 0x0, .apx at 0x04000000)
        cmd1 = conn.pop_next_command()
        cmd2 = conn.pop_next_command()
        self.assertEqual(cmd1, PublishFileCmd(out_file.file_info))
        self.assertEqual(cmd2, PublishFileCmd(apx_file.file_info))
        self.assertIsNone(conn.pop_next_command())

    def test_local_file_open_write_fragmentation_and_close(self):
        fm, conn = self._setup_pair(max_chunk_size=4)
        out_file = fm.create_local_file(FileInfo(name="Node.out", size=16))

        fm.start_handshake()
        conn.pop_sent_greeting()
        conn.receive_command(AcceptHeaderCmd(connection_id=1))
        conn.pop_next_command()  # PublishFileCmd

        # Writing before server opens file must not transmit
        self.assertFalse(fm.write_local_file(out_file, 0, b"\x01\x02"))
        self.assertEqual(conn.sent_bytes, b"")

        opened: list[str] = []
        closed: list[str] = []
        out_file.on_open = lambda f: opened.append(f.name)
        out_file.on_close = lambda f: closed.append(f.name)

        # Server opens file
        conn.receive_command(OpenFileCmd(address=out_file.address))
        self.assertTrue(out_file.is_open)
        self.assertEqual(opened, ["Node.out"])

        # 10-byte write at offset 2 with max_chunk_size=4 -> 3 fragments
        payload = bytes(range(10))
        self.assertTrue(fm.write_local_file(out_file, 2, payload))

        msg1 = conn.pop_next_message()
        msg2 = conn.pop_next_message()
        msg3 = conn.pop_next_message()
        self.assertEqual(msg1, (AddressHeader(out_file.address + 2, more_bit=True), payload[0:4]))
        self.assertEqual(msg2, (AddressHeader(out_file.address + 6, more_bit=True), payload[4:8]))
        self.assertEqual(msg3, (AddressHeader(out_file.address + 10, more_bit=False), payload[8:10]))
        self.assertIsNone(conn.pop_next_message())

        # Out-of-bounds write raises ValueError
        with self.assertRaises(ValueError):
            fm.write_local_file(out_file, 14, b"\x00\x00\x00")

        # Server closes file
        conn.receive_command(CloseFileCmd(address=out_file.address))
        self.assertFalse(out_file.is_open)
        self.assertEqual(closed, ["Node.out"])
        self.assertFalse(fm.write_local_file(out_file, 0, b"\xaa"))

    def test_remote_file_publish_open_reassemble_and_revoke(self):
        fm, conn = self._setup_pair()
        published: list[File] = []
        revoked: list[File] = []
        writes: list[tuple[int, bytes]] = []

        fm.on_remote_file_published = published.append
        fm.on_remote_file_revoked = revoked.append

        fm.start_handshake()
        conn.pop_sent_greeting()
        conn.receive_command(AcceptHeaderCmd(connection_id=2))

        remote_info = FileInfo(name="SimpleClient.in", size=12, address=0x00000000)
        conn.receive_command(PublishFileCmd(remote_info))
        self.assertEqual(len(published), 1)
        remote_file = published[0]
        remote_file.on_write = lambda _f, off, data: writes.append((off, data))

        # Open remote file
        fm.open_remote_file(remote_file)
        self.assertEqual(conn.pop_next_command(), OpenFileCmd(address=0x00000000))
        self.assertTrue(remote_file.is_open)

        # Deliver a 3-fragment write byte-by-byte to test both stream framing & MORE_BIT reassembly
        raw_stream = (
            encode_message(0x0002, b"\x11\x22\x33", more_bit=True)
            + encode_message(0x0005, b"\x44\x55", more_bit=True)
            + encode_message(0x0007, b"\x66\x77\x88", more_bit=False)
        )
        for idx, byte_val in enumerate(raw_stream):
            conn.receive(bytes([byte_val]))
            if idx < len(raw_stream) - 1:
                self.assertEqual(writes, [])  # must not fire before final byte

        self.assertEqual(writes, [(2, b"\x11\x22\x33\x44\x55\x66\x77\x88")])

        # Close remote file
        fm.close_remote_file(remote_file)
        self.assertEqual(conn.pop_next_command(), CloseFileCmd(address=0x00000000))
        self.assertFalse(remote_file.is_open)

        # Server revokes remote file
        conn.receive_command(RevokeFileCmd(address=0x00000000))
        self.assertEqual(revoked, [remote_file])
        self.assertIsNone(fm.remote_files.find_by_name("SimpleClient.in"))

    def test_nack_and_diagnostics(self):
        fm, conn = self._setup_pair()
        nacks: list[tuple[int, str]] = []
        fm.on_nack = lambda code, name: nacks.append((code, name))

        fm.start_handshake()
        conn.pop_sent_greeting()
        conn.receive_command(AcceptHeaderCmd(connection_id=3))

        conn.receive_command(NackCmd(error_code=Result.NODE_ALREADY_EXISTS_ERROR.value, name="DupNode"))
        self.assertEqual(nacks, [(Result.NODE_ALREADY_EXISTS_ERROR.value, "DupNode")])

        conn.receive_command(HeartbeatRequestCmd())
        self.assertEqual(conn.pop_next_command(), HeartbeatResponseCmd())

        conn.receive_command(PingRequestCmd(address=0xFFFFFFFF, timestamp_sec=10, timestamp_msec=500))
        self.assertEqual(
            conn.pop_next_command(),
            PingResponseCmd(address=0xFFFFFFFF, timestamp_sec=10, timestamp_msec=500),
        )

    def test_protocol_errors_reported_without_crashing(self):
        fm, conn = self._setup_pair()
        errors: list[str] = []
        fm.on_protocol_error = errors.append

        fm.start_handshake()
        conn.pop_sent_greeting()
        conn.receive_command(AcceptHeaderCmd(connection_id=4))

        # 1. Write to unmapped address
        conn.receive_data(0x00000100, b"\x01\x02")
        self.assertEqual(len(errors), 1)

        # 2. Write to unopened remote file
        conn.receive_command(PublishFileCmd(FileInfo(name="Node.in", size=8, address=0x0000)))
        conn.receive_data(0x0000, b"\x01\x02")
        self.assertEqual(len(errors), 2)

        # 3. Write exceeding file bounds after open
        fm.open_remote_file(0x0000)
        conn.pop_next_command()
        conn.receive_data(0x0006, b"\x01\x02\x03")
        self.assertEqual(len(errors), 3)

        # 4. Non-contiguous fragment write
        conn.receive_data(0x0000, b"\x01\x02", more_bit=True)
        conn.receive_data(0x0004, b"\x03\x04", more_bit=False)
        self.assertEqual(len(errors), 4)

        # 5. Illegal control-area write at non-base address
        conn.receive_data(CMD_AREA_START_ADDRESS + 4, b"\x00\x00\x00\x00")
        self.assertEqual(len(errors), 5)

        # 6. Fragmented control command
        conn.receive_data(CMD_AREA_START_ADDRESS, b"\x00\x00\x00\x00", more_bit=True)
        self.assertEqual(len(errors), 6)

    def test_reset_session_and_reconnect_republishes_local_files(self):
        fm, conn = self._setup_pair()
        local_file = fm.create_local_file(FileInfo(name="Node.out", size=4))

        # First session
        fm.start_handshake()
        conn.pop_sent_greeting()
        conn.receive_command(AcceptHeaderCmd(connection_id=10))
        self.assertEqual(conn.pop_next_command(), PublishFileCmd(local_file.file_info))
        conn.receive_command(OpenFileCmd(address=local_file.address))
        conn.receive_command(PublishFileCmd(FileInfo(name="Node.cin", size=2, address=PORT_COUNT_ADDRESS_START)))
        self.assertTrue(local_file.is_open)
        self.assertEqual(len(fm.remote_files), 1)

        # Disconnect & reconnect
        conn.simulate_disconnect()
        fm.reset_session()
        self.assertFalse(fm.is_connected)
        self.assertIsNone(fm.connection_id)
        self.assertFalse(local_file.is_open)
        self.assertEqual(len(fm.remote_files), 0)
        self.assertEqual(len(fm.local_files), 1)

        # Second session automatically re-publishes local file
        conn.reconnect()
        fm.start_handshake()
        self.assertEqual(conn.pop_sent_greeting(), Greeting(message_size=32))
        conn.receive_command(AcceptHeaderCmd(connection_id=11))
        self.assertEqual(fm.connection_id, 11)
        self.assertEqual(conn.pop_next_command(), PublishFileCmd(local_file.file_info))

    def test_revoke_local_file_sends_command_when_connected(self):
        fm, conn = self._setup_pair()
        local_file = fm.create_local_file(FileInfo(name="Node.out", size=4))

        fm.start_handshake()
        conn.pop_sent_greeting()
        conn.receive_command(AcceptHeaderCmd(connection_id=12))
        conn.pop_next_command()  # PublishFileCmd

        fm.revoke_local_file(local_file)
        self.assertEqual(conn.pop_next_command(), RevokeFileCmd(address=local_file.address))
        self.assertEqual(len(fm.local_files), 0)


if __name__ == "__main__":
    unittest.main()
