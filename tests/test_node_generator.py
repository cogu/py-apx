"""Unit and C compilation tests for apx.generator."""
# pylint: disable=missing-class-docstring, missing-function-docstring
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import apx
from apx.generator import GeneratorConfig, NodeGenerator

_TESTS_DIR = Path(__file__).resolve().parent
_C_STUBS_INCLUDE = _TESTS_DIR / "c_stubs"
_CC_BIN = shutil.which("cc")

_STATIC_RUNTIME_STUB_C = """\
#include "apx/static_node.h"
#include <string.h>

struct apx_client_tag
{
  int dummy;
};

struct apx_node_instance_tag
{
  apx_static_node_desc_t const *desc;
  uint8_t out_buf[64];
  uint8_t in_buf[64];
  apx_port_count_t out_cnt;
  apx_port_count_t in_cnt;
  bool connected;
};

static struct apx_node_instance_tag g_inst;

apx_error_t apx_client_attach_static_node(
  struct apx_client_tag *self,
  apx_static_node_desc_t const *desc,
  apx_static_node_handlers_t const *handlers,
  struct apx_node_instance_tag **out_node)
{
  (void)handlers;
  if ((self == NULL) || (desc == NULL) || (out_node == NULL))
  {
    return APX_INVALID_ARGUMENT_ERROR;
  }
  if ((desc->num_provide_ports == 0u) && (desc->provide_data_size > 0u))
  {
    return APX_INVALID_ARGUMENT_ERROR;
  }
  if ((desc->num_require_ports == 0u) && ((desc->require_data_size > 0u) || (desc->require_port_offsets_u16 != NULL)))
  {
    return APX_INVALID_ARGUMENT_ERROR;
  }
  memset(&g_inst, 0, sizeof(g_inst));
  g_inst.desc = desc;
  g_inst.connected = true;
  if ((desc->provide_init_data != NULL) && (desc->provide_data_size > 0u))
  {
    memcpy(&g_inst.out_buf[0], desc->provide_init_data, desc->provide_data_size);
  }
  if ((desc->require_init_data != NULL) && (desc->require_data_size > 0u))
  {
    memcpy(&g_inst.in_buf[0], desc->require_init_data, desc->require_data_size);
  }
  *out_node = &g_inst;
  return APX_NO_ERROR;
}

apx_error_t apx_static_node_read_require_data(
  struct apx_node_instance_tag const *self, apx_size_t offset, uint8_t *dest, apx_size_t size)
{
  if ((self == NULL) || (dest == NULL) || ((offset + size) > self->desc->require_data_size))
  {
    return APX_INVALID_ARGUMENT_ERROR;
  }
  memcpy(dest, &self->in_buf[offset], size);
  return APX_NO_ERROR;
}

apx_error_t apx_static_node_write_provide_data(
  struct apx_node_instance_tag *self, apx_size_t offset, uint8_t const *src, apx_size_t size)
{
  if ((self == NULL) || (src == NULL) || ((offset + size) > self->desc->provide_data_size))
  {
    return APX_INVALID_ARGUMENT_ERROR;
  }
  memcpy(&self->out_buf[offset], src, size);
  return APX_NO_ERROR;
}

bool apx_static_node_is_connected(struct apx_node_instance_tag const *self)
{
  return (self != NULL) && self->connected;
}

apx_port_count_t apx_static_node_get_provide_port_connection_count(
  struct apx_node_instance_tag const *self, apx_port_id_t port_id)
{
  return ((self != NULL) && (port_id == 0u)) ? self->out_cnt : 0u;
}

apx_port_count_t apx_static_node_get_require_port_connection_count(
  struct apx_node_instance_tag const *self, apx_port_id_t port_id)
{
  return ((self != NULL) && (port_id == 0u)) ? self->in_cnt : 0u;
}
"""


class TestNodeGeneratorLayoutAndRendering(unittest.TestCase):

    def test_single_provide_port_named_type_with_signed_limits(self) -> None:
        apx_text = (
            "APX/1.3\n"
            'N"TempSensor"\n'
            'T"AmbientTemp_t"c(-40,125)\n'
            'P"AmbientTemp"T["AmbientTemp_t"]:=20\n'
        )
        rendered = NodeGenerator().render_strings(apx_text)
        self.assertEqual(
            set(rendered.keys()),
            {"TempSensor_Types.h", "ApxNode_TempSensor.h", "ApxNode_TempSensor.c"},
        )

        types_h = rendered["TempSensor_Types.h"]
        self.assertIn("#include <stdint.h>", types_h)
        self.assertNotIn("#include <stdbool.h>", types_h)
        self.assertIn("typedef int8_t AmbientTemp_t;", types_h)
        self.assertIn("#define AmbientTemp_t_LOWER_LIMIT ((AmbientTemp_t)-40)", types_h)
        self.assertIn("#define AmbientTemp_t_UPPER_LIMIT ((AmbientTemp_t)125)", types_h)

        node_h = rendered["ApxNode_TempSensor.h"]
        self.assertIn('#include "TempSensor_Types.h"', node_h)
        self.assertIn("#define APX_TEMPSENSOR_PROVIDE_PORT_AMBIENTTEMP ((apx_port_id_t)0u)", node_h)
        self.assertIn("apx_error_t ApxNode_Write_TempSensor_AmbientTemp(AmbientTemp_t val);", node_h)
        self.assertNotIn("ApxNode_Read_", node_h)

        node_c = rendered["ApxNode_TempSensor.c"]
        self.assertIn("0x14u, // AmbientTemp := 20", node_c)
        self.assertNotIn("m_require_init_data", node_c)
        self.assertNotIn("m_require_port_offsets", node_c)
        self.assertIn(
            "if ((val < AmbientTemp_t_LOWER_LIMIT) || (val > AmbientTemp_t_UPPER_LIMIT))",
            node_c,
        )
        self.assertIn("cutil_pack_i8(&buf[0], val);", node_c)

    def test_single_require_port_inline_unsigned_uses_c_type_and_limit_macros(self) -> None:
        node = apx.Node("SpeedDisplay")
        node.append(apx.RequirePort("EngineRpm", "S(0,20000)", "=800"))

        rendered = NodeGenerator().render_strings(node)
        types_h = rendered["SpeedDisplay_Types.h"]
        self.assertNotIn("typedef", types_h)
        self.assertIn("#include <stdint.h>", types_h)
        self.assertIn("#define EngineRpm_LOWER_LIMIT ((uint16_t)0u)", types_h)
        self.assertIn("#define EngineRpm_UPPER_LIMIT ((uint16_t)20000u)", types_h)

        node_h = rendered["ApxNode_SpeedDisplay.h"]
        self.assertIn('#include "SpeedDisplay_Types.h"', node_h)
        self.assertIn("#include <stdint.h>", node_h)
        self.assertIn("apx_error_t ApxNode_Read_SpeedDisplay_EngineRpm(uint16_t *val);", node_h)

        node_c = rendered["ApxNode_SpeedDisplay.c"]
        self.assertNotIn("m_provide_init_data", node_c)
        self.assertIn("0x20u, 0x03u, // EngineRpm := 800", node_c)
        self.assertIn("static uint16_t const m_require_port_offsets[APX_NUM_REQUIRE_PORTS + 1u] = {", node_c)
        # Must check only upper limit so unsigned comparison with 0u never triggers -Wtype-limits
        self.assertIn("if (parsed > EngineRpm_UPPER_LIMIT)", node_c)
        self.assertNotIn("EngineRpm_LOWER_LIMIT", node_c)

    def test_inline_port_without_limits_omits_types_header_by_default(self) -> None:
        node = apx.Node("LampNode")
        node.append(apx.ProvidePort("WarningLamp", "b", "=0"))

        rendered = NodeGenerator().render_strings(node)
        self.assertEqual(set(rendered.keys()), {"ApxNode_LampNode.h", "ApxNode_LampNode.c"})

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = GeneratorConfig(
                output_dir=root,
                include_dir=root / "include",
                src_dir=root / "src",
                omit_zero_init_data=True,
            )
            written = NodeGenerator(cfg).generate(node)
            self.assertIsNone(written.types_header)
            self.assertEqual(written.node_header, root / "include" / "ApxNode_LampNode.h")
            self.assertEqual(written.node_source, root / "src" / "ApxNode_LampNode.c")
            self.assertFalse((root / "include" / "LampNode_Types.h").exists())
            self.assertTrue(written.node_header.is_file())
            self.assertTrue(written.node_source.is_file())

            hdr_text = written.node_header.read_text(encoding="utf-8")
            self.assertNotIn("_Types.h", hdr_text)
            self.assertIn("apx_error_t ApxNode_Write_LampNode_WarningLamp(bool val);", hdr_text)

            src_text = written.node_source.read_text(encoding="utf-8")
            self.assertNotIn("m_provide_init_data", src_text)
            self.assertIn("buf[0] = val ? 1u : 0u;", src_text)

    def test_create_port_types_option_synthesizes_port_typedefs(self) -> None:
        node = apx.Node("LampNode")
        node.append(apx.ProvidePort("WarningLamp", "b", "=0"))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = GeneratorConfig(
                output_dir=root,
                include_dir=root / "include",
                src_dir=root / "src",
                types_header_name="SharedLamp_Types.h",
                create_port_types=True,
                omit_zero_init_data=True,
            )
            written = NodeGenerator(cfg).generate(node)
            self.assertEqual(written.types_header, root / "include" / "SharedLamp_Types.h")
            assert written.types_header is not None
            self.assertTrue(written.types_header.is_file())

            types_text = written.types_header.read_text(encoding="utf-8")
            self.assertIn("#ifndef SHAREDLAMP_TYPES_H", types_text)
            self.assertIn("#include <stdbool.h>", types_text)
            self.assertNotIn("#include <stdint.h>", types_text)
            self.assertIn("typedef bool WarningLamp_t;", types_text)

            hdr_text = written.node_header.read_text(encoding="utf-8")
            self.assertIn('#include "SharedLamp_Types.h"', hdr_text)
            self.assertIn("apx_error_t ApxNode_Write_LampNode_WarningLamp(WarningLamp_t val);", hdr_text)

    def test_unsupported_features_and_limit_validation(self) -> None:
        gen = NodeGenerator()

        with self.assertRaisesRegex(NotImplementedError, "not yet supported in py-apx"):
            gen.render_strings(apx.Node("EmptyNode"))

        two_ports = apx.Node("SimpleClient")
        two_ports.append(apx.ProvidePort("IsVehicleMoving", "b", "=0"))
        two_ports.append(apx.RequirePort("VehicleSpeed", "S", "=0"))
        with self.assertRaisesRegex(NotImplementedError, "multiple ports are not yet supported in py-apx"):
            gen.render_strings(two_ports)

        queued = apx.Node("QueuedNode")
        queued.append(apx.ProvidePort("EventId", "C", "=0, Q[4]"))
        with self.assertRaisesRegex(NotImplementedError, "queued ports.*not yet supported in py-apx"):
            gen.render_strings(queued)

        arr_node = apx.Node("ArrNode")
        arr_node.append(apx.ProvidePort("Payload", "B[4]"))
        with self.assertRaisesRegex(
            NotImplementedError, "arrays, strings, and records are not yet supported in py-apx"
        ):
            gen.render_strings(arr_node)

        rec_node = apx.Node("RecNode")
        rec_node.append(apx.ProvidePort("Coord", '{"X"s"Y"s}'))
        with self.assertRaisesRegex(
            NotImplementedError, "arrays, strings, and records are not yet supported in py-apx"
        ):
            gen.render_strings(rec_node)

        char_node = apx.Node("CharNode")
        char_node.append(apx.ProvidePort("Letter", "a"))
        with self.assertRaisesRegex(NotImplementedError, "character/string.*not yet supported in py-apx"):
            gen.render_strings(char_node)

        bad_limits = 'APX/1.3\nN"BadLim"\nP"Val"C(10,5):=5\n'
        with self.assertRaisesRegex(ValueError, "lower > upper"):
            gen.render_strings(bad_limits)


@unittest.skipIf(_CC_BIN is None, "C compiler (cc) not available")
class TestNodeGeneratorCompilationAndExecution(unittest.TestCase):

    def _compile_object(self, inc_dir: Path, src_file: Path, out_obj: Path) -> None:
        assert _CC_BIN is not None
        cmd = [
            _CC_BIN,
            "-std=c99",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-Wpedantic",
            f"-I{inc_dir}",
            f"-I{_C_STUBS_INCLUDE}",
            "-c",
            str(src_file),
            "-o",
            str(out_obj),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        self.assertEqual(
            proc.returncode,
            0,
            f"C compile failed for {src_file.name}:\n{proc.stderr}",
        )

    def test_all_scalar_types_compile_cleanly(self) -> None:
        cases = [
            ("NodeI8", "P", "Sig", "c(-128,127)", "=-5"),
            ("NodeU8", "P", "Sig", "C(1,200)", "=10"),
            ("NodeI16", "R", "Sig", "s(-1000,1000)", "=-250"),
            ("NodeU16", "R", "Sig", "S(0,65535)", "=1024"),
            ("NodeI32", "P", "Sig", "l(-2147483648,2147483647)", "=0"),
            ("NodeU32", "R", "Sig", "L(0,1000000)", "=500"),
            ("NodeI64", "P", "Sig", "q(-9223372036854775808,9223372036854775807)", "=-42"),
            ("NodeU64", "R", "Sig", "Q", "=123456789"),
            ("NodeBool", "P", "Sig", "b", "=1"),
            ("NodeByte", "R", "Sig", "B", None),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = GeneratorConfig(
                output_dir=root,
                include_dir=root / "include",
                src_dir=root / "src",
            )
            gen = NodeGenerator(cfg)
            for idx, (node_name, direction, port_name, dsg, attr) in enumerate(cases):
                node = apx.Node(node_name)
                if direction == "P":
                    node.append(apx.ProvidePort(port_name, dsg, attr))
                else:
                    node.append(apx.RequirePort(port_name, dsg, attr))
                files = gen.generate(node)
                self._compile_object(root / "include", files.node_source, root / f"obj_{idx}.o")

    def test_generated_pack_unpack_and_range_checks_execute_end_to_end(self) -> None:
        assert _CC_BIN is not None
        provider = apx.Node("RpmProvider")
        provider.append(apx.DataType("EngineRpm_t", "S(100,8000)"))
        provider.append(apx.ProvidePort("EngineRpm", 'T["EngineRpm_t"]', "=800"))

        consumer = apx.Node("RpmConsumer")
        consumer.append(apx.DataType("EngineRpm_t", "S(100,8000)"))
        consumer.append(apx.RequirePort("EngineRpm", 'T["EngineRpm_t"]', "=800"))

        harness_c = """\
#include "ApxNode_RpmProvider.h"
#include "ApxNode_RpmConsumer.h"

int main(void)
{
  struct apx_client_tag client = {0};

  /* Write before attach must return APX_NULL_PTR_ERROR */
  if (ApxNode_Write_RpmProvider_EngineRpm(1000u) != APX_NULL_PTR_ERROR) return 1;

  if (ApxNode_Attach_RpmProvider(&client) != APX_NO_ERROR) return 2;
  if (!ApxNode_IsConnected_RpmProvider()) return 3;
  struct apx_node_instance_tag *prov_inst = ApxNode_GetNodeInstance_RpmProvider();
  /* Initial value 800 == 0x0320 LE */
  if ((prov_inst->out_buf[0] != 0x20u) || (prov_inst->out_buf[1] != 0x03u)) return 4;

  /* Out-of-range writes rejected symmetrically without corrupting out_buf */
  if (ApxNode_Write_RpmProvider_EngineRpm(99u) != APX_VALUE_RANGE_ERROR) return 5;
  if (ApxNode_Write_RpmProvider_EngineRpm(8001u) != APX_VALUE_RANGE_ERROR) return 6;
  if ((prov_inst->out_buf[0] != 0x20u) || (prov_inst->out_buf[1] != 0x03u)) return 7;

  if (ApxNode_Write_RpmProvider_EngineRpm(2500u) != APX_NO_ERROR) return 8;
  uint8_t saved0 = prov_inst->out_buf[0];
  uint8_t saved1 = prov_inst->out_buf[1];
  ApxNode_Detach_RpmProvider();

  /* Now attach consumer, copy wire bytes, verify Read and corrupted-wire range rejection */
  if (ApxNode_Attach_RpmConsumer(&client) != APX_NO_ERROR) return 9;
  struct apx_node_instance_tag *cons_inst = ApxNode_GetNodeInstance_RpmConsumer();
  EngineRpm_t rpm = 0u;
  if (ApxNode_Read_RpmConsumer_EngineRpm(NULL) != APX_INVALID_ARGUMENT_ERROR) return 10;
  if (ApxNode_Read_RpmConsumer_EngineRpm(&rpm) != APX_NO_ERROR) return 11;
  if (rpm != 800u) return 12;

  cons_inst->in_buf[0] = saved0;
  cons_inst->in_buf[1] = saved1;
  if (ApxNode_Read_RpmConsumer_EngineRpm(&rpm) != APX_NO_ERROR) return 13;
  if (rpm != 2500u) return 14;

  /* Inject out-of-range wire value 9000 (0x2328 LE) -> Read must reject and preserve rpm */
  cons_inst->in_buf[0] = 0x28u;
  cons_inst->in_buf[1] = 0x23u;
  if (ApxNode_Read_RpmConsumer_EngineRpm(&rpm) != APX_VALUE_RANGE_ERROR) return 15;
  if (rpm != 2500u) return 16;

  return 0;
}
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inc_dir = root / "include"
            src_dir = root / "src"
            gen = NodeGenerator(
                GeneratorConfig(
                    output_dir=root,
                    include_dir=inc_dir,
                    src_dir=src_dir,
                    types_header_name="RpmShared_Types.h",
                )
            )
            prov_files = gen.generate(provider)
            cons_files = gen.generate(consumer)

            stub_path = src_dir / "runtime_stub.c"
            stub_path.write_text(_STATIC_RUNTIME_STUB_C + "\n" + harness_c, encoding="utf-8")
            exe_path = root / "test_harness"

            cmd = [
                _CC_BIN,
                "-std=c99",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-Wpedantic",
                f"-I{inc_dir}",
                f"-I{_C_STUBS_INCLUDE}",
                str(prov_files.node_source),
                str(cons_files.node_source),
                str(stub_path),
                "-o",
                str(exe_path),
            ]
            compile_proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
            self.assertEqual(compile_proc.returncode, 0, f"Harness build failed:\n{compile_proc.stderr}")

            run_proc = subprocess.run([str(exe_path)], capture_output=True, text=True, check=False)
            self.assertEqual(run_proc.returncode, 0, f"Harness exited with step {run_proc.returncode}")


if __name__ == "__main__":
    unittest.main()
