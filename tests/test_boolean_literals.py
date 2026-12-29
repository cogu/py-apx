"""Unit tests for APX IDL v1.3 boolean literal initializers (false / true)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import apx
import apx.base as apx_base
from apx.exception import ParseError
from apx.generator import GeneratorConfig, NodeGenerator
from apx.parser.attribute import AttributeParser
from apx.parser.node import NodeParser
from apx.runtime.node_instance import NodeInstance
from apx.vm.compiler import Compiler
from apx.vm.machine import VirtualMachine
import apx.vm.base as apx_vm_base
from apx.writer import Writer


class TestBooleanLiteralAttributeParser(unittest.TestCase):
    """Tests for parsing false and true literals in AttributeParser."""

    def test_parse_false_and_true_scalars(self) -> None:
        parser = AttributeParser()
        rc_f, attr_f = parser.parse_port_attributes("=false")
        self.assertEqual(rc_f, apx_base.NO_ERROR)
        assert attr_f is not None
        self.assertIs(attr_f.init_value, False)

        rc_t, attr_t = parser.parse_port_attributes("=true")
        self.assertEqual(rc_t, apx_base.NO_ERROR)
        assert attr_t is not None
        self.assertIs(attr_t.init_value, True)

    def test_parse_boolean_in_lists_and_with_other_attributes(self) -> None:
        parser = AttributeParser()
        rc, attr = parser.parse_port_attributes("={false, true, {true, 42}}, P")
        self.assertEqual(rc, apx_base.NO_ERROR)
        assert attr is not None
        self.assertEqual(attr.init_value, [False, True, [True, 42]])
        self.assertIs(attr.init_value[0], False)
        self.assertIs(attr.init_value[1], True)
        self.assertIs(attr.init_value[2][0], True)
        self.assertTrue(attr.is_parameter)

    def test_reject_invalid_boolean_tokens(self) -> None:
        parser = AttributeParser()
        for bad in ("=True", "=False", "=TRUE", "=FALSE", "=falsehood", "=true1", "=true_val", "=fals"):
            with self.subTest(attr=bad):
                rc, attr = parser.parse_port_attributes(bad)
                self.assertEqual(rc, apx_base.PARSE_ERROR)
                self.assertIsNone(attr)


class TestBooleanLiteralModelAndWriter(unittest.TestCase):
    """Tests for NodeParser, DataElement derivation, Writer, and runtime/generator."""

    def test_boolean_scalar_array_and_record_initializers(self) -> None:
        apx_text = (
            'APX/1.3\n'
            'N"BoolNode"\n'
            'T"Status_t"{"active"b"code"C}\n'
            'P"FlagFalse"b:=false\n'
            'P"FlagTrue"b:=true\n'
            'P"FlagZero"b:=0\n'
            'P"FlagOne"b:=1\n'
            'P"Flags"b[3]:={false, true, false}\n'
            'P"Status"T["Status_t"]:={true, 7}\n'
        )
        node = NodeParser().loads(apx_text, sort=False)

        self.assertIs(node.port_map["FlagFalse"].proper_init_value, False)
        self.assertIs(node.port_map["FlagTrue"].proper_init_value, True)
        self.assertEqual(node.port_map["FlagZero"].proper_init_value, 0)
        self.assertEqual(node.port_map["FlagOne"].proper_init_value, 1)
        self.assertEqual(node.port_map["Flags"].proper_init_value, [False, True, False])
        self.assertEqual(node.port_map["Status"].proper_init_value, {"active": True, "code": 7})

        # Writer preserves false/true in APX/1.3 and falls back to 0/1 in APX/1.2
        rendered_v13 = Writer(version="APX/1.3").write_str(node)
        self.assertIn('P"FlagFalse"b:=false', rendered_v13)
        self.assertIn('P"FlagTrue"b:=true', rendered_v13)
        self.assertIn('P"Flags"b[3]:={false, true, false}', rendered_v13)
        self.assertIn('P"Status"T["Status_t"]:={true, 7}', rendered_v13)

        rendered_v12 = Writer(version="APX/1.2").write_str(node)
        self.assertIn('P"FlagFalse"b:=0', rendered_v12)
        self.assertIn('P"FlagTrue"b:=1', rendered_v12)

        # Runtime NodeInstance packs init bytes accurately
        inst = NodeInstance(node)
        self.assertEqual(inst.read_port("FlagFalse"), False)
        self.assertEqual(inst.read_port("FlagTrue"), True)
        self.assertEqual(inst.read_port("FlagZero"), False)
        self.assertEqual(inst.read_port("FlagOne"), True)
        self.assertEqual(inst.read_port("Flags"), [False, True, False])
        self.assertEqual(inst.read_port("Status"), {"active": True, "code": 7})

        # Static C node generator renders false/true init comments cleanly
        rendered_c = NodeGenerator(GeneratorConfig(include_version=False)).render_nodes([node])
        c_src = rendered_c["ApxNode_BoolNode.c"]
        self.assertIn("FlagFalse := false", c_src)
        self.assertIn("FlagTrue := true", c_src)
        self.assertIn("0x01u, // FlagTrue := true", c_src)

    def test_reject_boolean_literal_on_non_boolean_types(self) -> None:
        bad_cases = [
            'APX/1.3\nN"Bad"\nP"U8"C:=true\n',
            'APX/1.3\nN"Bad"\nP"U16"S:=false\n',
            'APX/1.3\nN"Bad"\nP"Byte"B:=true\n',
            'APX/1.3\nN"Bad"\nP"Str"a[4]:=false\n',
            'APX/1.3\nN"Bad"\nP"Arr"C[2]:={0, true}\n',
            'APX/1.3\nN"Bad"\nP"Rec"{"x"C"y"b}:={false, true}\n',
        ]
        for apx_text in bad_cases:
            with self.subTest(apx_text=apx_text):
                parser = NodeParser()
                with self.assertRaises(ParseError):
                    parser.loads(apx_text)
                self.assertEqual(parser.result, apx_base.VALUE_TYPE_ERROR)


class TestBooleanStrictVMPacking(unittest.TestCase):
    """Tests that VM serializer rejects bool values on non-boolean types."""

    def _pack_port(self, sig: str, value: object) -> apx_base.Result:
        node = apx.Node("PackTest")
        node.append(apx.ProvidePort("Sig", sig))
        model_node = NodeParser().from_base_node(node)
        port = model_node.provide_ports[0]
        rc, prog = Compiler().compile_port(port, apx_vm_base.ProgramType.PACK)
        self.assertEqual(rc, apx_base.NO_ERROR)
        assert prog is not None
        vm = VirtualMachine()
        self.assertEqual(vm.select_program(prog), apx_base.NO_ERROR)
        buf = bytearray(64)
        self.assertEqual(vm.set_write_buffer(buf), apx_base.NO_ERROR)
        return vm.pack_value(value)

    def test_reject_bool_when_packing_non_boolean_types(self) -> None:
        self.assertEqual(self._pack_port("C", True), apx_base.VALUE_TYPE_ERROR)
        self.assertEqual(self._pack_port("C(0,10)", False), apx_base.VALUE_TYPE_ERROR)
        self.assertEqual(self._pack_port("S", True), apx_base.VALUE_TYPE_ERROR)
        self.assertEqual(self._pack_port("B", True), apx_base.VALUE_TYPE_ERROR)
        self.assertEqual(self._pack_port("B[2]", [0, True]), apx_base.VALUE_TYPE_ERROR)
        self.assertEqual(self._pack_port("C[2]", [1, False]), apx_base.VALUE_TYPE_ERROR)
        self.assertEqual(self._pack_port("C(0,10)[2]", [1, False]), apx_base.VALUE_TYPE_ERROR)
        self.assertEqual(self._pack_port("a[4]", True), apx_base.VALUE_TYPE_ERROR)

    def test_accept_bool_and_int_for_boolean_ports(self) -> None:
        self.assertEqual(self._pack_port("b", False), apx_base.NO_ERROR)
        self.assertEqual(self._pack_port("b", True), apx_base.NO_ERROR)
        self.assertEqual(self._pack_port("b", 0), apx_base.NO_ERROR)
        self.assertEqual(self._pack_port("b", 1), apx_base.NO_ERROR)
        self.assertEqual(self._pack_port("b[2]", [False, True]), apx_base.NO_ERROR)


if __name__ == "__main__":
    unittest.main()
