"""Trace record formatting (JSON-safe dictionary plus human-readable text)."""

from __future__ import annotations


SCHEMA = "ep5-emu-trace/1"


def hex32(value: int | None) -> str | None:
    return None if value is None else f"0x{value & 0xFFFFFFFF:08x}"


def format_text(trace: dict) -> str:
    lines: list[str] = []
    lines.append("EP5 1.8 offline emulator POC trace")
    lines.append(f"schema: {trace['schema']}")
    lines.append(f"profile: {trace['profile']['name']}")
    image = trace["image"]
    lines.append(
        f"container: size={image['source_size']} sha256={image['source_sha256']}"
    )
    lines.append(
        f"main: block0 length=0x{image['main_length']:x} sha256={image['main_sha256']}"
    )
    lines.append("blocks:")
    for block in image["blocks"]:
        lines.append(
            "  "
            f"#{block['index']} off={block['container_offset']} sig={block['signature']} "
            f"model={block['model']} flags={block['flags']} load={block['load_address']} "
            f"len={block['length']} ver={block['version']} cksum_ok={block['checksum_valid']} "
            f"payload_sha256={block['payload_sha256']}"
        )
    lines.append("memory map:")
    for segment in trace["memory_map"]["segments"]:
        lines.append(
            f"  segment {segment['name']}: {segment['base']}..{segment['end']} "
            f"size=0x{segment['size']:x} writable={segment['writable']} source={segment['source']}"
        )
    for erased in trace["memory_map"]["erased_regions"]:
        lines.append(
            f"  erased {erased['name']}: {erased['base']} size=0x{erased['size']:x} fill={erased['fill']}"
        )
    reset = trace["reset"]
    lines.append(
        f"reset: pc={reset['pc']} sp={reset['sp']} entry={reset['entry']} "
        f"vector_page={reset['vector_page']}"
    )
    onchip = trace["memory_map"].get("onchip_ram")
    if onchip:
        lines.append(f"onchip ram: {onchip['base']} size=0x{onchip['size']:x}")
    run = trace["run"]
    stop = run["stop"]
    lines.append(
        f"run: mmio_mode={run['mmio_mode']} max_steps={run['max_steps']} "
        f"attempted_steps={run['attempted_steps']} executed_steps={run['executed_steps']}"
    )
    lines.append(
        f"stop: reason={stop['reason']} step={stop['step']} pc={stop['pc']} detail={stop['detail']}"
    )
    regs = run["registers"]
    lines.append(
        "registers: "
        + " ".join(f"{name}={value}" for name, value in regs.items())
    )
    stack = run["stack"]
    lines.append(f"stack: sp={stack['sp']} words={stack['words']}")
    lines.append("steps:")
    for step in trace["steps"]:
        lines.append(
            f"  {step['index']:>4} pc={step['pc']} sp={step['sp']} "
            f"bytes={step['bytes']} {step.get('mnemonic', '')}"
        )
    mmio = trace["mmio_accesses"]
    lines.append(
        f"mmio accesses: total={trace['memory_bus_stats']['mmio_total']} "
        f"kept={len(mmio)} dropped={trace['memory_bus_stats']['mmio_accesses_dropped']}"
    )
    for item in mmio[:128]:
        lines.append(
            f"  step={item['step']} pc={item['pc']} {item['kind']} "
            f"addr={item['address']} width={item['width']} value={item['value']} "
            f"device={item['device']} status={item['status']}"
        )
    if len(mmio) > 128:
        lines.append(f"  ... {len(mmio) - 128} more (see JSON trace)")
    lines.append("unimplemented MMIO registers:")
    for register in trace["unimplemented_mmio"]:
        lines.append(
            f"  {register['device']} {register['direction']} {register['address']} "
            f"width={register['width']} count={register['count']} "
            f"first_pc={register['first_pc']} first_step={register['first_step']} "
            f"first_value={register['first_value']}"
        )
    lines.append("mmio hotspots:")
    for hotspot in trace["mmio_hotspots"][:32]:
        lines.append(
            f"  {hotspot['device']} {hotspot['direction']} {hotspot['address']} "
            f"width={hotspot['width']} status={hotspot['status']} count={hotspot['count']}"
        )
    alignment = trace["alignment_traps"]
    lines.append(f"alignment traps: {len(alignment)}")
    for item in alignment[:16]:
        lines.append(
            f"  step={item['step']} pc={item['pc']} {item['kind']} {item['width']} "
            f"at 0x{item['address']:08x}"
        )
    milestones = trace.get("milestones", {})
    lines.append("milestones:")
    for name, item in milestones.items():
        lines.append(f"  {name}: step={item['step']} pc={item['pc']} sp={item['sp']}")
    hle = trace.get("boot_sync_hle", {})
    lines.append(f"boot_sync_hle: enabled={hle.get('enabled')} events={len(hle.get('events', []))}")
    for event in hle.get("events", []):
        lines.append(
            f"  step={event['step']} pc={event['pc']} {event['action']} "
            f"{event['address']} {event['before']} -> {event['after']}"
        )
    faults = trace["bus_faults"]
    lines.append(f"bus/CPU faults: {len(faults)}")
    for item in faults[:16]:
        lines.append(f"  step={item['step']} pc={item['pc']} {item['kind']} {item.get('message', '')}")
    stubs = trace["osd_vsc_stubs"]
    for name in ("vsc", "osd"):
        stub = stubs[name]
        lines.append(
            f"stub {name}: placeholder={stub['placeholder']} accesses={stub['accesses']} "
            f"reads={stub['reads']} writes={stub['writes']} base={stub['base']}"
        )
    for name, device in trace.get("mmio_devices", {}).items():
        if name in ("vsc", "osd"):
            continue
        lines.append(
            f"device {name}: placeholder={device['placeholder']} accesses={device['accesses']} "
            f"reads={device['reads']} writes={device['writes']} base={device['base']}"
        )
        if "handshake" in device:
            handshake = device["handshake"]
            lines.append(
                f"  handshake {name}: status={handshake['status']} "
                f"triggers={handshake['triggers']} status_sets={handshake['status_sets']} "
                f"clear_writes={handshake['status_clear_writes']} "
                f"clear_bits={handshake['status_clear_bits']} fifo_writes={handshake['fifo_writes']}"
            )
        if "command_writes" in device:
            lines.append(f"  command_writes {name}: {device['command_writes']}")
    lines.append("notes:")
    for note in trace["notes"]:
        lines.append(f"  - {note}")
    return "\n".join(lines) + "\n"
