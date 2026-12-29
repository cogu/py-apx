"""Unit tests for AUTOSAR SWC -> APX IDL v1.3 importer (apx.autosar)."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import warnings

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import autosar.model as ar_model
import autosar.xml as ar_xml
import autosar.xml.element as ar_element
import autosar.xml.enumeration as ar_enum

import apx
import apx.autosar as apx_autosar
from apx.generator import GeneratorConfig, NodeGenerator
from apx.parser.attribute import AttributeParser
from apx.runtime.node_instance import NodeInstance
from apx.writer import Writer

_C_STUBS_DIR = Path(__file__).resolve().parent / "c_stubs"


def _make_autosar_workspace() -> tuple[
    ar_xml.Workspace,
    dict[str, ar_element.Package],
    dict[str, ar_element.ImplementationDataType],
]:
    """Create an AUTOSAR R22-11 workspace with standard platform scalar and char types."""
    ws = ar_xml.Workspace()
    pkgs: dict[str, ar_element.Package] = {
        "bt": ws.make_packages("DataTypes/BaseTypes"),
        "idt": ws.make_packages("DataTypes/ImplementationDataTypes"),
        "adt": ws.make_packages("DataTypes/ApplicationDataTypes"),
        "cm": ws.make_packages("DataTypes/CompuMethods"),
        "dc": ws.make_packages("DataTypes/DataConstrs"),
        "units": ws.make_packages("DataTypes/Units"),
        "const": ws.make_packages("Constants"),
        "dtm": ws.make_packages("DataTypeMappings"),
        "iface": ws.make_packages("PortInterfaces"),
        "swc": ws.make_packages("ComponentTypes"),
    }

    base_specs = [
        ("boolean", 8, ar_enum.BaseTypeEncoding.BOOLEAN, "boolean"),
        ("uint8", 8, ar_enum.BaseTypeEncoding.NONE, "uint8"),
        ("uint16", 16, ar_enum.BaseTypeEncoding.NONE, "uint16"),
        ("uint32", 32, ar_enum.BaseTypeEncoding.NONE, "uint32"),
        ("sint16", 16, ar_enum.BaseTypeEncoding.TWOS_COMPLEMENT, "sint16"),
        ("sint32", 32, ar_enum.BaseTypeEncoding.TWOS_COMPLEMENT, "sint32"),
        ("float32", 32, ar_enum.BaseTypeEncoding.IEEE754, "float32"),
        ("char", 8, ar_enum.BaseTypeEncoding.ISO_8859_1, "char"),
        ("char8", 8, ar_enum.BaseTypeEncoding.UTF_8, "char"),
    ]
    idts: dict[str, ar_element.ImplementationDataType] = {}
    for name, size, encoding, native in base_specs:
        bt = ar_element.SwBaseType(name, size=size, encoding=encoding, native_declaration=native)
        pkgs["bt"].append(bt)
        idt = ar_element.ImplementationDataType(
            name,
            category="VALUE",
            sw_data_def_props=ar_element.SwDataDefPropsConditional(base_type_ref=bt.ref()),
        )
        pkgs["idt"].append(idt)
        idts[name] = idt

    return ws, pkgs, idts


class TestAutosarImportBasicAndCompu(unittest.TestCase):
    """Tests for scalar ports, DataConstraints, ValueTables, RationalScaling, and booleans."""

    def test_import_scalars_booleans_vt_rs_and_ref_types(self) -> None:
        ws, pkgs, idts = _make_autosar_workspace()

        unit_kmh = ar_element.Unit("KmPerHour", display_name="km/h")
        unit_degc = ar_element.Unit("DegC", display_name="°C")
        pkgs["units"].append(unit_kmh)
        pkgs["units"].append(unit_degc)

        # SCALE_LINEAR_AND_TEXTTABLE: 0..250 scaled by 1/2 km/h, 254=ERROR, 255=NOT_AVAILABLE
        cm_speed = ar_element.CompuMethod(
            "CM_Speed",
            category="SCALE_LINEAR_AND_TEXTTABLE",
            unit_ref=unit_kmh.ref(),
            int_to_phys=ar_element.Computation(
                compu_scales=[
                    ar_element.CompuScale(
                        ar_element.CompuRational((0, 0.5), (1,)),
                        lower_limit=0,
                        upper_limit=250,
                    ),
                    ar_element.CompuScale(
                        ar_element.CompuConst("ERROR"),
                        lower_limit=254,
                        upper_limit=254,
                        symbol="SPEED_ERROR",
                    ),
                    ar_element.CompuScale(
                        ar_element.CompuConst("NOT_AVAILABLE"),
                        lower_limit=255,
                        upper_limit=255,
                        symbol="SPEED_NOT_AVAILABLE",
                    ),
                ]
            ),
        )
        pkgs["cm"].append(cm_speed)

        dc_speed = ar_element.DataConstraint.make_internal("DC_Speed", 0, 255)
        pkgs["dc"].append(dc_speed)
        idt_speed = ar_element.ImplementationDataType(
            "VehicleSpeed_t",
            category="TYPE_REFERENCE",
            sw_data_def_props=ar_element.SwDataDefPropsConditional(
                impl_data_type_ref=idts["uint8"].ref(),
                compu_method_ref=cm_speed.ref(),
                data_constraint_ref=dc_speed.ref(),
            ),
        )
        pkgs["idt"].append(idt_speed)

        # Negative slope linear scaling: phys = (100 - 1 * raw) / 10
        cm_temp = ar_element.CompuMethod(
            "CM_Temp",
            category="LINEAR",
            unit_ref=unit_degc.ref(),
            int_to_phys=ar_element.Computation(
                compu_scales=[
                    ar_element.CompuScale(
                        ar_element.CompuRational((100, -1), (10,)),
                        lower_limit=-40,
                        upper_limit=125,
                    )
                ]
            ),
        )
        pkgs["cm"].append(cm_temp)
        dc_temp = ar_element.DataConstraint.make_internal("DC_Temp", -40, 125)
        pkgs["dc"].append(dc_temp)
        idt_temp = ar_element.ImplementationDataType(
            "AmbientTemp_t",
            category="TYPE_REFERENCE",
            sw_data_def_props=ar_element.SwDataDefPropsConditional(
                impl_data_type_ref=idts["sint16"].ref(),
                compu_method_ref=cm_temp.ref(),
                data_constraint_ref=dc_temp.ref(),
            ),
        )
        pkgs["idt"].append(idt_temp)

        # TEXTTABLE enum
        cm_mode = ar_element.CompuMethod(
            "CM_DriveMode",
            category="TEXTTABLE",
            int_to_phys=ar_element.Computation.make_value_table(["OFF", "AUTO", "MANUAL"]),
        )
        pkgs["cm"].append(cm_mode)
        dc_mode = ar_element.DataConstraint.make_internal("DC_DriveMode", 0, 2)
        pkgs["dc"].append(dc_mode)
        idt_mode = ar_element.ImplementationDataType(
            "DriveMode_t",
            category="TYPE_REFERENCE",
            sw_data_def_props=ar_element.SwDataDefPropsConditional(
                impl_data_type_ref=idts["uint8"].ref(),
                compu_method_ref=cm_mode.ref(),
                data_constraint_ref=dc_mode.ref(),
            ),
        )
        pkgs["idt"].append(idt_mode)

        # Interfaces
        if_speed = ar_element.SenderReceiverInterface(
            "IF_VehicleSpeed",
            data_elements=[ar_element.VariableDataPrototype("Value", type_ref=idt_speed.ref())],
        )
        if_temp = ar_element.SenderReceiverInterface(
            "IF_AmbientTemp",
            data_elements=[ar_element.VariableDataPrototype("Value", type_ref=idt_temp.ref())],
        )
        if_mode = ar_element.SenderReceiverInterface(
            "IF_DriveMode",
            data_elements=[ar_element.VariableDataPrototype("Value", type_ref=idt_mode.ref())],
        )
        if_flag = ar_element.SenderReceiverInterface(
            "IF_FaultActive",
            data_elements=[ar_element.VariableDataPrototype("Value", type_ref=idts["boolean"].ref())],
        )
        for iface in (if_speed, if_temp, if_mode, if_flag):
            pkgs["iface"].append(iface)

        swc = ar_element.ApplicationSoftwareComponentType("ChassisCtrl")
        swc.create_provide_port(
            "VehicleSpeed",
            if_speed,
            com_spec={"init_value": ar_element.NumericalValueSpecification(value=0)},
        )
        swc.create_provide_port(
            "FaultActive",
            if_flag,
            com_spec={"init_value": ar_element.NumericalValueSpecification(value=0)},
        )
        swc.create_require_port(
            "AmbientTemp",
            if_temp,
            com_spec={"init_value": ar_element.NumericalValueSpecification(value=20)},
        )
        swc.create_require_port(
            "DriveMode",
            if_mode,
            com_spec={"init_value": ar_element.TextValueSpecification(value="AUTO")},
        )
        pkgs["swc"].append(swc)

        # Import by string reference and by BaseRef wrapper
        node_by_str = apx.import_autosar_swc(ws, "/ComponentTypes/ChassisCtrl")
        node_by_ref = apx.import_autosar_swc(ws, swc.ref())
        apx_str = Writer().write_str(node_by_str)
        self.assertEqual(apx_str, Writer().write_str(node_by_ref))

        self.assertEqual(node_by_str.name, "ChassisCtrl")
        self.assertEqual([p.name for p in node_by_str.provide_ports], ["FaultActive", "VehicleSpeed"])
        self.assertEqual([p.name for p in node_by_str.require_ports], ["AmbientTemp", "DriveMode"])

        # Boolean uses false literal; TEXTTABLE "AUTO" resolved to 1; RS & VT preserved
        self.assertIn('P"FaultActive"b:=false', apx_str)
        self.assertIn('R"DriveMode"T["DriveMode_t"]:=1', apx_str)
        self.assertIn('T"DriveMode_t"C(0,2):VT("OFF", "AUTO", "MANUAL")', apx_str)
        self.assertIn(
            'T"VehicleSpeed_t"C(0,255):RS(0, 250, 0, 1, 2, "km/h"), VT(254, "SPEED_ERROR", "SPEED_NOT_AVAILABLE")',
            apx_str,
        )
        self.assertIn('T"AmbientTemp_t"s(-40,125):RS(-40, 125, 10, -1, 10, "°C")', apx_str)

        # Verify AttributeParser parses negative numerator accurately (regression check)
        attr_parser = AttributeParser()
        rc, parsed_attr = attr_parser.parse_type_attributes('RS(-40, 125, 10, -1, 10, "°C")')
        self.assertEqual(rc, apx.base.NO_ERROR)
        assert parsed_attr is not None
        rs = parsed_attr.computations[0]
        assert isinstance(rs, apx.model.RationalScaling)
        self.assertEqual(rs.numerator, -1)
        self.assertEqual(rs.denominator, 10)


class TestAutosarImportApplicationTypesAndMultiElement(unittest.TestCase):
    """Tests for ApplicationDataTypes, DataTypeMappingSet, and multi-element SR ports."""

    def test_application_data_types_mapped_to_same_platform_type(self) -> None:
        ws, pkgs, idts = _make_autosar_workspace()

        dc_speed = ar_element.DataConstraint.make_internal("DC_Speed", 0, 250)
        dc_rpm = ar_element.DataConstraint.make_internal("DC_Rpm", 0, 20000)
        pkgs["dc"].append(dc_speed)
        pkgs["dc"].append(dc_rpm)

        adt_speed = ar_element.ApplicationPrimitiveDataType(
            "VehicleSpeed_ADT",
            category="VALUE",
            sw_data_def_props=ar_element.SwDataDefPropsConditional(data_constraint_ref=dc_speed.ref()),
        )
        adt_rpm = ar_element.ApplicationPrimitiveDataType(
            "EngineRpm_ADT",
            category="VALUE",
            sw_data_def_props=ar_element.SwDataDefPropsConditional(data_constraint_ref=dc_rpm.ref()),
        )
        pkgs["adt"].append(adt_speed)
        pkgs["adt"].append(adt_rpm)

        mapping_set = ar_element.DataTypeMappingSet(
            "MainMappings",
            data_type_maps=[
                ar_element.DataTypeMap(adt_speed.ref(), idts["uint16"].ref()),
                ar_element.DataTypeMap(adt_rpm.ref(), idts["uint16"].ref()),
            ],
        )
        pkgs["dtm"].append(mapping_set)

        # Multi-element SR interface containing both ApplicationDataTypes
        if_powertrain = ar_element.SenderReceiverInterface(
            "IF_Powertrain",
            data_elements=[
                ar_element.VariableDataPrototype("Speed", type_ref=adt_speed.ref()),
                ar_element.VariableDataPrototype("Rpm", type_ref=adt_rpm.ref()),
            ],
        )
        pkgs["iface"].append(if_powertrain)

        # SWC without SwcInternalBehavior -> pass data_type_mapping_refs explicitly
        swc = ar_element.ApplicationSoftwareComponentType("PowertrainDisplay")
        swc.create_require_port("Powertrain", if_powertrain)
        pkgs["swc"].append(swc)

        node = apx.import_autosar_swc(
            ws,
            swc.ref(),
            data_type_mapping_refs=[mapping_set.ref()],
            mirror=True,
            name="PowertrainSim",
        )
        self.assertEqual(node.name, "PowertrainSim")
        # Mirrored: require ports became provide ports, expanded as <Port>_<Element>
        self.assertEqual([p.name for p in node.provide_ports], ["Powertrain_Rpm", "Powertrain_Speed"])
        self.assertEqual(node.require_ports, [])
        # Both ADTs kept distinct APX DataTypes despite sharing uint16
        self.assertEqual([dt.name for dt in node.data_types], ["EngineRpm_ADT", "VehicleSpeed_ADT"])
        apx_text = Writer().write_str(node)
        self.assertIn('T"VehicleSpeed_ADT"S(0,250)', apx_text)
        self.assertIn('T"EngineRpm_ADT"S(0,20000)', apx_text)


class TestAutosarImportCompositeAndCodegen(unittest.TestCase):
    """Tests for records, arrays, strings, VSA, ARXML round-trip, and static C99 codegen."""

    def _build_composite_workspace(self) -> tuple[ar_xml.Workspace, ar_element.ApplicationSoftwareComponentType]:
        ws, pkgs, idts = _make_autosar_workspace()

        # Coord2D_t { x: sint32, y: sint32 }
        idt_coord = ar_element.ImplementationDataType(
            "Coord2D_t",
            category="STRUCTURE",
            sub_elements=[
                ar_element.ImplementationDataTypeElement(
                    "x",
                    category="TYPE_REFERENCE",
                    sw_data_def_props=ar_element.SwDataDefPropsConditional(impl_data_type_ref=idts["sint32"].ref()),
                ),
                ar_element.ImplementationDataTypeElement(
                    "y",
                    category="TYPE_REFERENCE",
                    sw_data_def_props=ar_element.SwDataDefPropsConditional(impl_data_type_ref=idts["sint32"].ref()),
                ),
            ],
        )
        pkgs["idt"].append(idt_coord)

        # VehiclePosition_t { pos: Coord2D_t, heading: uint16(0..359) }
        dc_heading = ar_element.DataConstraint.make_internal("DC_Heading", 0, 359)
        pkgs["dc"].append(dc_heading)
        idt_heading = ar_element.ImplementationDataType(
            "Heading_t",
            category="TYPE_REFERENCE",
            sw_data_def_props=ar_element.SwDataDefPropsConditional(
                impl_data_type_ref=idts["uint16"].ref(),
                data_constraint_ref=dc_heading.ref(),
            ),
        )
        pkgs["idt"].append(idt_heading)
        idt_pos = ar_element.ImplementationDataType(
            "VehiclePosition_t",
            category="STRUCTURE",
            sub_elements=[
                ar_element.ImplementationDataTypeElement(
                    "pos",
                    category="TYPE_REFERENCE",
                    sw_data_def_props=ar_element.SwDataDefPropsConditional(impl_data_type_ref=idt_coord.ref()),
                ),
                ar_element.ImplementationDataTypeElement(
                    "heading",
                    category="TYPE_REFERENCE",
                    sw_data_def_props=ar_element.SwDataDefPropsConditional(impl_data_type_ref=idt_heading.ref()),
                ),
            ],
        )
        pkgs["idt"].append(idt_pos)

        # Fixed array: WheelSpeeds_t = uint16[4]
        idt_wheels = ar_element.ImplementationDataType(
            "WheelSpeeds_t",
            category="ARRAY",
            sub_elements=[
                ar_element.ImplementationDataTypeElement(
                    "Element",
                    category="TYPE_REFERENCE",
                    array_size=4,
                    array_size_semantics=ar_enum.ArraySizeSemantics.FIXED_SIZE,
                    sw_data_def_props=ar_element.SwDataDefPropsConditional(impl_data_type_ref=idts["uint16"].ref()),
                )
            ],
        )
        pkgs["idt"].append(idt_wheels)

        # Fixed UTF-8 string: StationName_t = char8[16]
        idt_station = ar_element.ImplementationDataType(
            "StationName_t",
            category="ARRAY",
            sub_elements=[
                ar_element.ImplementationDataTypeElement(
                    "Element",
                    category="TYPE_REFERENCE",
                    array_size=16,
                    array_size_semantics=ar_enum.ArraySizeSemantics.FIXED_SIZE,
                    sw_data_def_props=ar_element.SwDataDefPropsConditional(impl_data_type_ref=idts["char8"].ref()),
                )
            ],
        )
        pkgs["idt"].append(idt_station)

        # Dynamic array: Payload_t = uint8[32*]
        idt_payload = ar_element.ImplementationDataType(
            "Payload_t",
            category="ARRAY",
            sub_elements=[
                ar_element.ImplementationDataTypeElement(
                    "Element",
                    category="TYPE_REFERENCE",
                    array_size=32,
                    array_size_semantics=ar_enum.ArraySizeSemantics.VARIABLE_SIZE,
                    sw_data_def_props=ar_element.SwDataDefPropsConditional(impl_data_type_ref=idts["uint8"].ref()),
                )
            ],
        )
        pkgs["idt"].append(idt_payload)

        # ConstantSpecification for VehiclePosition init value
        const_pos = ar_element.ConstantSpecification(
            "C_PosInit",
            value=ar_element.RecordValueSpecification(
                fields=[
                    ar_element.RecordValueSpecification(
                        label="pos",
                        fields=[
                            ar_element.NumericalValueSpecification(label="x", value=10),
                            ar_element.NumericalValueSpecification(label="y", value=-20),
                        ],
                    ),
                    ar_element.NumericalValueSpecification(label="heading", value=180),
                ]
            ),
        )
        pkgs["const"].append(const_pos)

        if_pos = ar_element.SenderReceiverInterface(
            "IF_Pos",
            data_elements=[ar_element.VariableDataPrototype("Value", type_ref=idt_pos.ref())],
        )
        if_wheels = ar_element.SenderReceiverInterface(
            "IF_Wheels",
            data_elements=[ar_element.VariableDataPrototype("Value", type_ref=idt_wheels.ref())],
        )
        if_station = ar_element.SenderReceiverInterface(
            "IF_Station",
            data_elements=[ar_element.VariableDataPrototype("Value", type_ref=idt_station.ref())],
        )
        if_payload = ar_element.SenderReceiverInterface(
            "IF_Payload",
            data_elements=[ar_element.VariableDataPrototype("Value", type_ref=idt_payload.ref())],
        )
        if_cs = ar_element.ClientServerInterface(
            "IF_Diag",
            operations=[ar_element.ClientServerOperation("Reset")],
        )
        for iface in (if_pos, if_wheels, if_station, if_payload, if_cs):
            pkgs["iface"].append(iface)

        swc = ar_element.ApplicationSoftwareComponentType("NavUnit")
        swc.create_provide_port(
            "VehiclePosition",
            if_pos,
            com_spec={"init_value": ar_element.ConstantReference(const_pos.ref())},
        )
        swc.create_provide_port(
            "WheelSpeeds",
            if_wheels,
            com_spec={
                "init_value": ar_element.ArrayValueSpecification(
                    elements=[ar_element.NumericalValueSpecification(value=i) for i in (1, 2, 3, 4)]
                ),
            },
        )
        swc.create_provide_port(
            "StationName",
            if_station,
            com_spec={"init_value": ar_element.TextValueSpecification(value="Malmö")},
        )
        swc.create_require_port(
            "Payload",
            if_payload,
            com_spec={"init_value": ar_element.ArrayValueSpecification(elements=[])},
        )
        # Non-SR port that should be skipped with a warning (unless strict=True)
        swc.create_require_port("DiagService", if_cs)
        pkgs["swc"].append(swc)

        return ws, swc

    def test_composite_types_arxml_roundtrip_and_c99_codegen(self) -> None:
        ws, swc = self._build_composite_workspace()

        with tempfile.TemporaryDirectory() as tmp:
            # 1. Write ARXML to disk and reload into a fresh Workspace
            ws.document_root = tmp
            ws.create_document(
                "nav_unit.arxml",
                packages=["/DataTypes", "/Constants", "/PortInterfaces", "/ComponentTypes"],
            )
            ws.write_documents()

            ws_loaded = ar_xml.Workspace()
            ws_loaded.load_document(str(Path(tmp) / "nav_unit.arxml"))

            # 2. strict=True rejects ClientServer port; strict=False skips with warning
            with self.assertRaises(NotImplementedError):
                apx.import_autosar_swc(ws_loaded, "/ComponentTypes/NavUnit", strict=True)

            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                node = apx.import_autosar_swc(ws_loaded, "/ComponentTypes/NavUnit")
            self.assertTrue(any("DiagService" in str(w.message) for w in caught))

            # 3. Verify APX model & runtime init values
            inst = NodeInstance(node)
            self.assertEqual(inst.read_port("VehiclePosition"), {"pos": {"x": 10, "y": -20}, "heading": 180})
            self.assertEqual(inst.read_port("WheelSpeeds"), [1, 2, 3, 4])
            self.assertEqual(inst.read_port("StationName"), "Malmö")
            self.assertEqual(inst.read_port("Payload"), [])

            # 4. Generate static C99 APX node directly from imported AUTOSAR SWC and compile!
            gen_dir = Path(tmp) / "gen"
            gen_cfg = GeneratorConfig(output_dir=gen_dir, include_version=False)
            generated = NodeGenerator(gen_cfg).generate_nodes([node])[0]
            self.assertTrue(generated.node_source.exists())
            self.assertTrue(generated.node_header.exists())

            gcc = shutil.which("gcc")
            if gcc is not None:
                obj_path = gen_dir / "ApxNode_NavUnit.o"
                res = subprocess.run(
                    [
                        gcc,
                        "-std=c99",
                        "-Wall",
                        "-Wextra",
                        "-Werror",
                        "-Wpedantic",
                        "-c",
                        str(generated.node_source),
                        f"-I{_C_STUBS_DIR}",
                        f"-I{gen_dir}",
                        "-o",
                        str(obj_path),
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(res.returncode, 0, msg=f"gcc failed:\n{res.stderr}")

    def test_from_component_model_and_error_cases(self) -> None:
        ws, pkgs, idts = _make_autosar_workspace()

        if_f32 = ar_element.SenderReceiverInterface(
            "IF_Float",
            data_elements=[ar_element.VariableDataPrototype("Value", type_ref=idts["float32"].ref())],
        )
        pkgs["iface"].append(if_f32)
        swc_f32 = ar_element.ApplicationSoftwareComponentType("FloatSwc")
        swc_f32.create_provide_port("Ratio", if_f32)
        pkgs["swc"].append(swc_f32)

        with self.assertRaises(ValueError):
            apx.import_autosar_swc(ws, "/ComponentTypes/DoesNotExist")
        with self.assertRaises(ValueError):
            apx.import_autosar_swc(ws, "/PortInterfaces/IF_Float")
        with self.assertRaises(NotImplementedError):
            apx.import_autosar_swc(ws, swc_f32.ref())

        # Direct from_component_model entry point
        if_u8 = ar_element.SenderReceiverInterface(
            "IF_U8",
            data_elements=[ar_element.VariableDataPrototype("Value", type_ref=idts["uint8"].ref())],
        )
        pkgs["iface"].append(if_u8)
        swc_ok = ar_element.ApplicationSoftwareComponentType("SimpleSwc")
        swc_ok.create_provide_port("Count", if_u8)
        pkgs["swc"].append(swc_ok)
        comp_model = ar_model.ComponentModel.from_xml(ws, swc_ok)
        node = apx_autosar.from_component_model(comp_model)
        self.assertEqual(node.name, "SimpleSwc")
        self.assertEqual([p.name for p in node.provide_ports], ["Count"])

    def test_queued_port_skipped_and_vsa_wrapper_record(self) -> None:
        ws, pkgs, idts = _make_autosar_workspace()

        # VSA_LINEAR wrapper struct { length: uint16, payload: uint8[16*] }
        idt_vsa_payload = ar_element.ImplementationDataType(
            "VsaBuf_t",
            category="ARRAY",
            sub_elements=[
                ar_element.ImplementationDataTypeElement(
                    "Element",
                    category="TYPE_REFERENCE",
                    array_size=16,
                    array_size_semantics=ar_enum.ArraySizeSemantics.VARIABLE_SIZE,
                    sw_data_def_props=ar_element.SwDataDefPropsConditional(impl_data_type_ref=idts["uint8"].ref()),
                )
            ],
        )
        pkgs["idt"].append(idt_vsa_payload)
        idt_vsa_rec = ar_element.ImplementationDataType(
            "DynPacket_t",
            category="STRUCTURE",
            dynamic_array_size_profile="VSA_LINEAR",
            sub_elements=[
                ar_element.ImplementationDataTypeElement(
                    "size",
                    category="TYPE_REFERENCE",
                    sw_data_def_props=ar_element.SwDataDefPropsConditional(impl_data_type_ref=idts["uint16"].ref()),
                ),
                ar_element.ImplementationDataTypeElement(
                    "data",
                    category="TYPE_REFERENCE",
                    sw_data_def_props=ar_element.SwDataDefPropsConditional(
                        impl_data_type_ref=idt_vsa_payload.ref()
                    ),
                ),
            ],
        )
        pkgs["idt"].append(idt_vsa_rec)

        if_vsa = ar_element.SenderReceiverInterface(
            "IF_Vsa",
            data_elements=[ar_element.VariableDataPrototype("Value", type_ref=idt_vsa_rec.ref())],
        )
        if_q = ar_element.SenderReceiverInterface(
            "IF_Event",
            data_elements=[
                ar_element.VariableDataPrototype(
                    "Code",
                    type_ref=idts["uint16"].ref(),
                    sw_data_def_props=ar_element.SwDataDefPropsConditional(
                        impl_policy=ar_enum.SwImplPolicy.QUEUED
                    ),
                )
            ],
        )
        pkgs["iface"].append(if_vsa)
        pkgs["iface"].append(if_q)

        swc = ar_element.ApplicationSoftwareComponentType("VsaSwc")
        swc.create_provide_port("Packet", if_vsa)
        swc.create_require_port(
            "EventQueue",
            if_q,
            com_spec={"queue_length": 8},
        )
        pkgs["swc"].append(swc)

        with self.assertRaises(NotImplementedError):
            apx.import_autosar_swc(ws, swc.ref(), strict=True)

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            node = apx.import_autosar_swc(ws, swc.ref())
        self.assertTrue(any("EventQueue" in str(w.message) for w in caught))
        self.assertEqual([p.name for p in node.provide_ports], ["Packet"])
        self.assertEqual(node.require_ports, [])
        self.assertIn('T"DynPacket_t"C[16*]', Writer().write_str(node))


if __name__ == "__main__":
    unittest.main()
