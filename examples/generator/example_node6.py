#!/usr/bin/env python3
"""Generate static C files for RefProvider and RefConsumer sharing RefNodes_Types.h."""
from __future__ import annotations

from pathlib import Path
import shutil

import apx

_SHARED_TYPES = [
    ("AmbientTemp_t", "c(-40,125)", None),
    ("GearMode_t", "C(0,3)", 'VT("Park","Reverse","Neutral","Drive")'),
    ("SteeringAngle_t", "s(-1000,1000)", None),
    ("EngineRpm_t", "S(0,20000)", None),
    ("TorqueNm_t", "l(-100000,100000)", None),
    ("OdometerKm_t", "L(0,1000000)", None),
    ("EnergyDelta_t", "q(-5000000000,5000000000)", None),
    ("TimestampNs_t", "Q", None),
    ("FaultActive_t", "b", None),
    ("ControlByte_t", "B", None),
    ("CanFrameIdBytes_t", "B[4]", None),
    ("PayloadBlob_t", "B[8*]", None),
    ("VinPrefix_t", "a[8]", None),
    ("StationName_t", "A[12]", None),
    ("DriverTag_t", "a[10*]", None),
    ("StatusText_t", "A[16*]", None),
    ("WheelSpeeds_t", "S(0,5000)[4]", None),
    ("SampleHistory_t", "s(-500,500)[6*]", None),
    ("DiagEvent_t", '{"Code"S(0,9999)"Label"A[8*]"Severity"C(0,3)"Active"b}', None),
    ("Coord2D_t", '{"X"s(-1000,1000)"Y"s(-1000,1000)}', None),
    ("VehiclePosition_t", '{"Coord"T["Coord2D_t"]"Heading"S(0,3599)}', None),
    ("SensorFrame_t", '{"Header"B[4]"Readings"s(-500,500)[3]"Payload"T["PayloadBlob_t"]"Seq"C}', None),
    ("WaypointList_t", 'T["Coord2D_t"][4]', None),
    ("DiagLog_t", 'T["DiagEvent_t"][4*]', None),
]

_SIGNAL_PORTS = [
    ("AmbientTemp", 'T["AmbientTemp_t"]', "=20"),
    ("GearMode", 'T["GearMode_t"]', "=0"),
    ("SteeringAngle", 'T["SteeringAngle_t"]', "=0"),
    ("EngineRpm", 'T["EngineRpm_t"]', "=800"),
    ("TorqueNm", 'T["TorqueNm_t"]', "=0"),
    ("OdometerKm", 'T["OdometerKm_t"]', "=0"),
    ("EnergyDelta", 'T["EnergyDelta_t"]', "=0"),
    ("TimestampNs", 'T["TimestampNs_t"]', "=0"),
    ("FaultActive", 'T["FaultActive_t"]', "=0"),
    ("ControlByte", 'T["ControlByte_t"]', None),
    ("CanFrameIdBytes", 'T["CanFrameIdBytes_t"]', None),
    ("PayloadBlob", 'T["PayloadBlob_t"]', "={}"),
    ("VinPrefix", 'T["VinPrefix_t"]', '="YV100000"'),
    ("StationName", 'T["StationName_t"]', '="Idle"'),
    ("DriverTag", 'T["DriverTag_t"]', '=""'),
    ("StatusText", 'T["StatusText_t"]', '=""'),
    ("WheelSpeeds", 'T["WheelSpeeds_t"]', "={0,0,0,0}"),
    ("SampleHistory", 'T["SampleHistory_t"]', "={}"),
    ("DiagEvent", 'T["DiagEvent_t"]', '={0,"",0,0}'),
    ("VehiclePosition", 'T["VehiclePosition_t"]', "={{0,0},0}"),
    ("SensorFrame", 'T["SensorFrame_t"]', None),
    ("Waypoints", 'T["WaypointList_t"]', "={{0,0},{0,0},{0,0},{0,0}}"),
    ("DiagLog", 'T["DiagLog_t"]', "={}"),
]

_POLLED_CONSUMER_PORTS = {"OdometerKm", "CanFrameIdBytes"}


def build_nodes() -> tuple[apx.Node, apx.Node]:
    """Construct the RefProvider and RefConsumer APX nodes."""
    provider = apx.Node("RefProvider")
    consumer = apx.Node("RefConsumer")
    for name, dsg, attr in _SHARED_TYPES:
        provider.append(apx.DataType(name, dsg, attr))
        consumer.append(apx.DataType(name, dsg, attr))
    for name, dsg, attr in _SIGNAL_PORTS:
        provider.append(apx.ProvidePort(name, dsg, attr))
        consumer.append(apx.RequirePort(name, dsg, attr))
    provider.append(apx.RequirePort("ConsumerAck", "L", "=0"))
    consumer.append(apx.ProvidePort("ConsumerAck", "L", "=0"))
    return provider, consumer


def main() -> None:
    """Generate RefProvider, RefConsumer, and shared RefNodes_Types.h into derived6/."""
    derived_dir = Path(__file__).resolve().parent / "derived6"
    if derived_dir.exists():
        shutil.rmtree(derived_dir)
    inc_dir = derived_dir / "include"
    src_dir = derived_dir / "src"
    inc_dir.mkdir(parents=True, exist_ok=True)
    src_dir.mkdir(parents=True, exist_ok=True)

    provider, consumer = build_nodes()
    base_cfg = apx.GeneratorConfig(
        output_dir=derived_dir,
        include_dir=inc_dir,
        src_dir=src_dir,
        types_header_name="RefNodes_Types.h",
        include_version=False,
    )
    apx.TypeHeaderGenerator.from_nodes([provider, consumer], "RefNodes_Types.h", config=base_cfg).write_file(inc_dir)

    prov_cfg = apx.GeneratorConfig(
        output_dir=derived_dir,
        include_dir=inc_dir,
        src_dir=src_dir,
        types_header_name="RefNodes_Types.h",
        connection_count_api="both",
        compress_definition=True,
        embed_definition_sha256=True,
        callbacks=apx.CallbackConfig(
            require_ports=True,
            provide_count="*",
            require_count=True,
            on_read_error=True,
        ),
        include_version=False,
    )
    cons_cbk_ports = [name for name, _, _ in _SIGNAL_PORTS if name not in _POLLED_CONSUMER_PORTS]
    cons_cfg = apx.GeneratorConfig(
        output_dir=derived_dir,
        include_dir=inc_dir,
        src_dir=src_dir,
        types_header_name="RefNodes_Types.h",
        connection_count_api="both",
        embed_definition_sha256=True,
        callbacks=apx.CallbackConfig(
            require_ports=cons_cbk_ports,
            provide_count=True,
            require_count="*",
            on_read_error=True,
        ),
        include_version=False,
    )

    apx.NodeGenerator(prov_cfg).generate(provider)
    apx.NodeGenerator(cons_cfg).generate(consumer)
    # Re-write merged shared header after per-node generation so all types are deduplicated cleanly
    apx.TypeHeaderGenerator.from_nodes([provider, consumer], "RefNodes_Types.h", config=base_cfg).write_file(inc_dir)
    apx.Writer().write_file(provider, str(derived_dir / f"{provider.name}.apx"))
    apx.Writer().write_file(consumer, str(derived_dir / f"{consumer.name}.apx"))


if __name__ == "__main__":
    main()
