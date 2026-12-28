"""OE container loader and E-P5 1.8 memory-plan builder.

Clean-room Python implementation of the documented Olympus update container
format (32-byte head + body + 32-byte tail; scrambled bodies use a 16-byte
permutation + XOR 0xFF; additive u32 checksum over head, decoded body and tail).
The format facts are also exercised by the project's existing Apache-2.0
``oly_container`` reference and the MIT ``flatpanda/om-emu`` reader; no code from
GPL-3.0 sources (notably ``cmdada/em10-fw``) is used or linked here.

The loader never writes unpacked firmware to disk.  Callers must keep original
images and trace dumps out of version control; ``tools/ep5-emu/.gitignore``
guards the common paths.
"""

from __future__ import annotations

from array import array
from dataclasses import dataclass, field, asdict
import hashlib
from pathlib import Path
import struct
import sys
from typing import Iterable, Sequence

# 16-byte body permutation, decoded[k] = encoded[PERM[k]] ^ 0xFF.
PERM: tuple[int, ...] = (1, 3, 0, 2, 6, 4, 7, 5, 11, 10, 9, 8, 13, 14, 12, 15)
INVERT = bytes(i ^ 0xFF for i in range(256))
CONTAINER_TYPES = ("OE", "OM", "OA", "OL")

# Official E-P5 1.8 (model bytes "1080", build 1800) identities.
E_P5_CONTAINER_SHA256 = "cc59a4e13b3bf6c46405bd396975cb9c93a7634b7a4a36822259b1fc498b5cfd"
E_P5_MAIN_SHA256 = "dfe255e4d5a43329712c1fdfd6861ee1f3ef54a268b6096628bf045d8cc590df"
E_P5_MAIN_LENGTH = 15_728_576


class LoaderError(ValueError):
    """Malformed container or failed integrity/profile check."""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sum32(data: bytes) -> int:
    """Additive little-endian u32 sum over whole words (partial tail ignored)."""
    words = array("I")
    if words.itemsize != 4:
        raise LoaderError("host unsigned int is not 32-bit")
    words.frombytes(data[: len(data) - (len(data) % 4)])
    if sys.byteorder != "little":
        words.byteswap()
    return sum(words) & 0xFFFFFFFF


def descramble(src: bytes) -> bytes:
    """Decode a scrambled OE body.  Partial 16-byte tails are copied as-is."""
    n = len(src) - (len(src) % 16)
    out = bytearray(len(src))
    for k, source_index in enumerate(PERM):
        out[k:n:16] = src[source_index:n:16].translate(INVERT)
    out[n:] = src[n:]
    return bytes(out)


def scramble(plain: bytes) -> bytes:
    """Inverse of :func:`descramble` (used by synthetic test containers)."""
    n = len(plain) - (len(plain) % 16)
    out = bytearray(len(plain))
    for k, target_index in enumerate(PERM):
        out[target_index:n:16] = plain[k:n:16].translate(INVERT)
    out[n:] = plain[n:]
    return bytes(out)


@dataclass(frozen=True)
class OEBlock:
    index: int
    offset: int
    signature: str
    model: str
    load_address: int
    length: int
    version: int
    flags: int
    checksum: int
    scrambled: bool
    checksum_valid: bool
    header_matches_trailer: bool
    payload: bytes

    @property
    def payload_sha256(self) -> str:
        return sha256(self.payload)

    def summary(self) -> dict:
        """Small JSON-safe metadata record (never contains the payload)."""
        return {
            "index": self.index,
            "container_offset": f"0x{self.offset:x}",
            "signature": self.signature,
            "model": self.model,
            "load_address": f"0x{self.load_address:08x}",
            "length": self.length,
            "version": f"0x{self.version:04x}",
            "flags": f"0x{self.flags:04x}",
            "checksum": f"0x{self.checksum:08x}",
            "scrambled": self.scrambled,
            "checksum_valid": self.checksum_valid,
            "header_matches_trailer": self.header_matches_trailer,
            "payload_sha256": self.payload_sha256,
        }


@dataclass(frozen=True)
class Container:
    source_size: int
    source_sha256: str
    blocks: tuple[OEBlock, ...]

    @property
    def main_block(self) -> OEBlock:
        if not self.blocks:
            raise LoaderError("container has no blocks")
        first = self.blocks[0]
        if first.signature != "OE" or first.flags != 0x0100:
            raise LoaderError(
                f"block 0 is not OE MAIN (signature={first.signature!r}, flags=0x{first.flags:04x})"
            )
        return first

    def summary(self, include_payload_hashes: bool = True) -> dict:
        return {
            "source_size": self.source_size,
            "source_sha256": self.source_sha256,
            "blocks": [
                b.summary() if include_payload_hashes else {k: v for k, v in b.summary().items() if k != "payload_sha256"}
                for b in self.blocks
            ],
        }


def _parse_head(head: bytes) -> dict:
    if len(head) != 32:
        raise LoaderError("truncated block header")
    load_address, length = struct.unpack_from("<II", head, 8)
    version = struct.unpack_from("<H", head, 16)[0]
    flags = struct.unpack_from("<H", head, 20)[0]
    checksum = struct.unpack_from("<I", head, 28)[0]
    try:
        signature = head[:2].decode("ascii")
        model = head[2:4].hex()
    except UnicodeDecodeError as exc:  # pragma: no cover - ASCII check below
        raise LoaderError("non-ASCII block signature") from exc
    return {
        "signature": signature,
        "model": model,
        "load_address": load_address,
        "length": length,
        "version": version,
        "flags": flags,
        "checksum": checksum,
    }


def parse_container(data: bytes) -> Container:
    """Walk and validate all OE blocks in a container image."""
    if not data:
        raise LoaderError("empty container image")
    blocks: list[OEBlock] = []
    offset = 0
    model = None
    while offset < len(data):
        if len(data) - offset < 64:
            raise LoaderError(f"truncated block at 0x{offset:x}")
        head = data[offset : offset + 32]
        meta = _parse_head(head)
        if meta["signature"] not in CONTAINER_TYPES:
            raise LoaderError(f"unsupported block signature {meta['signature']!r} at 0x{offset:x}")
        if model is None:
            model = meta["model"]
        elif meta["model"] != model:
            raise LoaderError(f"mixed model identifiers at 0x{offset:x}")
        length = meta["length"]
        if length <= 0:
            raise LoaderError(f"invalid zero-length block at 0x{offset:x}")
        total = 64 + length
        if offset + total > len(data):
            raise LoaderError(f"block at 0x{offset:x} overruns image")
        trailer = data[offset + 32 + length : offset + total]
        head_matches_trailer = head[:28] == trailer[:28]
        payload_raw = data[offset + 32 : offset + 32 + length]
        scrambled = meta["flags"] != 0
        payload = descramble(payload_raw) if scrambled else payload_raw
        total_sum = (sum32(head) + sum32(payload) + sum32(trailer)) & 0xFFFFFFFF
        checksum_valid = total_sum == 0
        if not head_matches_trailer:
            raise LoaderError(f"header/trailer metadata mismatch at 0x{offset:x}")
        if not checksum_valid:
            raise LoaderError(f"checksum mismatch at 0x{offset:x} (sum=0x{total_sum:08x})")
        blocks.append(
            OEBlock(
                index=len(blocks),
                offset=offset,
                signature=meta["signature"],
                model=meta["model"],
                load_address=meta["load_address"],
                length=length,
                version=meta["version"],
                flags=meta["flags"],
                checksum=meta["checksum"],
                scrambled=scrambled,
                checksum_valid=checksum_valid,
                header_matches_trailer=head_matches_trailer,
                payload=payload,
            )
        )
        offset += total
    if len(blocks) == 0:
        raise LoaderError("container contains no blocks")
    return Container(len(data), sha256(data), tuple(blocks))


def encode_block(
    payload: bytes,
    *,
    load_address: int,
    signature: str = "OE",
    model: bytes = b"\x10\x80",
    version: int = 0x1800,
    flags: int = 0x0100,
    scramble_body: bool | None = None,
) -> bytes:
    """Build one container block (used by synthetic tests and fixture tooling)."""
    if len(signature) != 2:
        raise LoaderError("signature must be two characters")
    if len(model) != 2:
        raise LoaderError("model must be two bytes")
    if flags == 0:
        if scramble_body:
            raise LoaderError("flags=0 means an unscrambled body")
        scrambled = False
    else:
        scrambled = True if scramble_body is None else bool(scramble_body)
    if scrambled and len(payload) % 16:
        raise LoaderError("scrambled block length must be a multiple of 16 bytes")
    head = bytearray(32)
    head[0:2] = signature.encode("ascii")
    head[2:4] = model
    struct.pack_into("<II", head, 8, load_address & 0xFFFFFFFF, len(payload))
    struct.pack_into("<HH", head, 16, version & 0xFFFF, 0)
    struct.pack_into("<H", head, 20, flags & 0xFFFF)
    body = scramble(payload) if scrambled else payload
    tail = bytearray(head)
    struct.pack_into("<I", tail, 28, 0)
    # sum32(head)+sum32(payload)+sum32(tail) must be 0; head checksum is zero.
    checksum = (-(sum32(head) + sum32(payload) + sum32(tail))) & 0xFFFFFFFF
    struct.pack_into("<I", tail, 28, checksum)
    return bytes(head) + body + bytes(tail)


def encode_container(blocks: Iterable[bytes]) -> bytes:
    return b"".join(blocks)


@dataclass(frozen=True)
class LoaderProfile:
    """Address-map assumptions for one build."""

    name: str = "generic"
    image_base: int = 0x7E101020
    container_sha256: str | None = None
    main_sha256: str | None = None
    flash_base: int = 0x50000000
    flash_size: int = 0x02000000
    flash_window_base: int | None = None
    flash_window_size: int | None = None
    dram_base: int = 0x60000000
    dram_size: int = 0x20000000  # 512 MiB: covers 0x7e101020 runtime image + 0xa33ff000 stack alias
    low_ram_size: int = 0x40000
    sram_base: int = 0x8FF00000
    sram_size: int = 0x1000
    onchip_base: int | None = None  # E-P5 on-chip/library RAM window (e.g. 0x47000000, 0x2000)
    onchip_size: int = 0
    # Read-only auxiliary windows (e.g. cache purge data reads at 0x28a00000/0x28a80000).
    aux_read_windows: tuple[tuple[int, int], ...] = ()
    reset_pc: int = 0x50000000  # reset head executes at the flash view
    reset_sp: int = 0xA33FF000
    vector_page: int | None = 0x7E110000
    preloads: tuple[tuple[int, int, int], ...] = ()  # (file offset, length, RAM destination)
    expected_entry: int | None = None
    erased_flash_fill: int = 0xFF
    ram_fill: int = 0x00


E_P5_PROFILE = LoaderProfile(
    name="e-p5-1.8",
    image_base=0x7E101020,
    container_sha256=E_P5_CONTAINER_SHA256,
    main_sha256=E_P5_MAIN_SHA256,
    # E-P5 flash layout: block 0 payload starts at 0x402c0020; the reset head
    # runs there and jumps to the runtime copy at 0x7e101115.  Other blocks
    # have their own payload addresses (load_address + 0x20).
    flash_base=0x402C0020,
    flash_size=0x02000000,
    flash_window_base=0x40000000,
    flash_window_size=0x04400000,
    vector_page=0x7E110000,
    preloads=(
        (0xE000, 0x6F4, 0x60000FE0),
        (0x48DFE0, 0x1C3E4, 0x602A9B40),
    ),
    expected_entry=0x7E101115,
    # Reset head 0x7e1010de..0x7e1010f0 sets SP = 0x47001000 + 0x800 - 4;
    # E118/E122-class board maps its 8 KiB library/on-chip RAM at 0x47000000.
    onchip_base=0x47000000,
    onchip_size=0x2000,
    # 0x7e14b661 cache_refresh reads 512 words at 0x28a00000 and 0x28a80000
    # (static disassembly: mov 0x28a00000,a0 / mov 0x28a80000,a0 loops).
    aux_read_windows=((0x28A00000, 0x800), (0x28A80000, 0x800)),
    reset_pc=0x402C0020,
    reset_sp=0xA33FF000,
    erased_flash_fill=0xFF,
)


@dataclass(frozen=True)
class Segment:
    name: str
    base: int
    data: bytes
    writable: bool
    source: str

    @property
    def size(self) -> int:
        return len(self.data)

    def summary(self) -> dict:
        return {
            "name": self.name,
            "base": f"0x{self.base:08x}",
            "end": f"0x{self.base + len(self.data):08x}",
            "size": len(self.data),
            "writable": self.writable,
            "source": self.source,
            "sha256": sha256(self.data),
        }


@dataclass(frozen=True)
class ErasedRegion:
    name: str
    base: int
    size: int
    fill: int

    def summary(self) -> dict:
        return {
            "name": self.name,
            "base": f"0x{self.base:08x}",
            "size": self.size,
            "fill": f"0x{self.fill & 0xFF:02x}",
        }


@dataclass(frozen=True)
class ResetInfo:
    pc: int
    sp: int
    entry: int | None
    vector_page: int | None

    def summary(self) -> dict:
        return {
            "pc": f"0x{self.pc:08x}",
            "sp": f"0x{self.sp:08x}",
            "entry": None if self.entry is None else f"0x{self.entry:08x}",
            "vector_page": None if self.vector_page is None else f"0x{self.vector_page:08x}",
        }


@dataclass(frozen=True)
class MemoryPlan:
    profile_name: str
    main_sha256: str
    container_sha256: str
    main_length: int
    segments: tuple[Segment, ...]
    erased_regions: tuple[ErasedRegion, ...]
    reset: ResetInfo
    container: Container
    onchip_base: int | None = None
    onchip_size: int = 0

    def summary(self) -> dict:
        return {
            "profile": self.profile_name,
            "container": self.container.summary(include_payload_hashes=False),
            "main": {"length": self.main_length, "sha256": self.main_sha256},
            "segments": [s.summary() for s in self.segments],
            "erased_regions": [e.summary() for e in self.erased_regions],
            "onchip_ram": None
            if self.onchip_base is None
            else {"base": f"0x{self.onchip_base:08x}", "size": self.onchip_size},
            "reset": self.reset.summary(),
        }


def detect_reset_entry(payload: bytes, image_base: int, search_bytes: int = 0x400) -> int | None:
    """Locate the reset-head ``mov entry,a0; jmp (a0)`` pair near offset 0."""
    end = min(len(payload), search_bytes) - 8
    for off in range(0, max(0, end) + 1):
        if payload[off : off + 2] != b"\xfc\xdc":
            continue
        if payload[off + 6 : off + 8] != b"\xf0\xf4":
            continue
        target = struct.unpack_from("<I", payload, off + 2)[0]
        if image_base <= target < image_base + len(payload):
            return target
    return None


def build_plan(
    container: Container,
    profile: LoaderProfile = E_P5_PROFILE,
    *,
    extra_erased: Sequence[ErasedRegion] = (),
    verify_hashes: bool = True,
) -> MemoryPlan:
    """Turn a parsed container into segments, erased regions and reset state."""
    if verify_hashes:
        if profile.container_sha256 and container.source_sha256 != profile.container_sha256:
            raise LoaderError(
                f"container SHA-256 mismatch: got {container.source_sha256}, expected {profile.container_sha256}"
            )
    main = container.main_block
    if verify_hashes and profile.main_sha256 and main.payload_sha256 != profile.main_sha256:
        raise LoaderError(
            f"MAIN payload SHA-256 mismatch: got {main.payload_sha256}, expected {profile.main_sha256}"
        )
    payload = main.payload
    if len(payload) > profile.flash_size:
        raise LoaderError(
            f"MAIN length 0x{len(payload):x} exceeds flash window 0x{profile.flash_size:x}"
        )
    if profile.image_base < profile.dram_base or profile.image_base + len(payload) > profile.dram_base + profile.dram_size:
        raise LoaderError(
            f"runtime image 0x{profile.image_base:08x}+0x{len(payload):x} is outside DRAM "
            f"0x{profile.dram_base:08x}+0x{profile.dram_size:x}"
        )

    segments: list[Segment] = [
        Segment(
            name="flash-view-main",
            base=profile.flash_base,
            data=payload,
            writable=False,
            source=f"OE block 0 (flags=0x{main.flags:04x}) payload in flash",
        ),
        Segment(
            name="runtime-main",
            base=profile.image_base,
            data=payload,
            writable=True,
            source=f"OE block 0 decoded payload copied to DRAM at 0x{profile.image_base:08x}",
        ),
    ]
    if profile.flash_window_base is not None:
        if profile.flash_base != container.blocks[0].load_address + 0x20:
            raise LoaderError(
                f"profile flash_base 0x{profile.flash_base:08x} does not match block 0 payload "
                f"0x{container.blocks[0].load_address + 0x20:08x}"
            )
        for block in container.blocks[1:]:
            segments.append(
                Segment(
                    name=f"flash-block-{block.index}",
                    base=block.load_address + 0x20,
                    data=block.payload,
                    writable=False,
                    source=f"OE block {block.index} (flags=0x{block.flags:04x}) payload in flash",
                )
            )
    for index, (offset, length, destination) in enumerate(profile.preloads):
        if offset < 0 or length < 0 or offset + length > len(payload):
            raise LoaderError(
                f"reset-head preload {index} file range 0x{offset:x}+0x{length:x} outside MAIN"
            )
        if not (profile.dram_base <= destination and destination + length <= profile.dram_base + profile.dram_size):
            raise LoaderError(f"reset-head preload {index} destination 0x{destination:08x} outside DRAM")
        segments.append(
            Segment(
                name=f"reset-preload-{index}",
                base=destination,
                data=payload[offset : offset + length],
                writable=True,
                source=f"flash-copy preload file[0x{offset:x}]+0x{length:x} -> 0x{destination:08x}",
            )
        )

    erased: list[ErasedRegion] = list(extra_erased)
    if profile.flash_window_base is not None and profile.flash_window_size is not None:
        window_lo = profile.flash_window_base
        window_hi = profile.flash_window_base + profile.flash_window_size
        intervals = []
        for block in container.blocks:
            lo = block.load_address + 0x20
            hi = lo + len(block.payload)
            if lo < window_lo or hi > window_hi:
                raise LoaderError(
                    f"OE block {block.index} payload 0x{lo:08x}..0x{hi:08x} is outside flash window "
                    f"0x{window_lo:08x}..0x{window_hi:08x}"
                )
            intervals.append((lo, hi))
        intervals.sort()
        cursor = window_lo
        gap_index = 0
        for lo, hi in intervals:
            if lo > cursor:
                erased.append(
                    ErasedRegion(
                        name=f"flash-erased-gap-{gap_index}",
                        base=cursor,
                        size=lo - cursor,
                        fill=profile.erased_flash_fill,
                    )
                )
                gap_index += 1
            cursor = max(cursor, hi)
        if cursor < window_hi:
            erased.append(
                ErasedRegion(
                    name=f"flash-erased-gap-{gap_index}",
                    base=cursor,
                    size=window_hi - cursor,
                    fill=profile.erased_flash_fill,
                )
            )
    else:
        tail = profile.flash_size - len(payload)
        if tail > 0:
            erased.append(
                ErasedRegion(
                    name="flash-erased-static-tail",
                    base=profile.flash_base + len(payload),
                    size=tail,
                    fill=profile.erased_flash_fill,
                )
            )

    entry = detect_reset_entry(payload, profile.image_base)
    if profile.expected_entry is not None:
        if verify_hashes and entry is None:
            raise LoaderError(
                f"reset-head jump target not found; profile expects 0x{profile.expected_entry:08x}"
            )
        if entry is not None and entry != profile.expected_entry:
            if verify_hashes:
                raise LoaderError(
                    f"reset-head entry 0x{entry:08x} differs from profile 0x{profile.expected_entry:08x}"
                )
            entry = profile.expected_entry
        elif entry is None:
            entry = profile.expected_entry
    reset = ResetInfo(
        pc=profile.reset_pc,
        sp=profile.reset_sp,
        entry=entry,
        vector_page=profile.vector_page,
    )
    return MemoryPlan(
        profile_name=profile.name,
        main_sha256=main.payload_sha256,
        container_sha256=container.source_sha256,
        main_length=len(payload),
        segments=tuple(segments),
        erased_regions=tuple(erased),
        reset=reset,
        container=container,
        onchip_base=profile.onchip_base,
        onchip_size=profile.onchip_size,
    )


def load_image(
    path: str | Path,
    profile: LoaderProfile = E_P5_PROFILE,
    *,
    verify_hashes: bool = True,
    extra_erased: Sequence[ErasedRegion] = (),
) -> MemoryPlan:
    """Read an OE .BIN, validate it, and return the initial memory plan."""
    data = Path(path).read_bytes()
    container = parse_container(data)
    return build_plan(
        container,
        profile,
        extra_erased=extra_erased,
        verify_hashes=verify_hashes,
    )


def plan_to_dict(plan: MemoryPlan) -> dict:
    return plan.summary()


def profile_to_dict(profile: LoaderProfile) -> dict:
    payload = asdict(profile)
    for key in (
        "image_base", "flash_base", "flash_window_base", "dram_base", "sram_base",
        "onchip_base", "reset_pc", "reset_sp", "expected_entry",
    ):
        if payload.get(key) is not None:
            payload[key] = f"0x{payload[key]:08x}"
    if profile.vector_page is not None:
        payload["vector_page"] = f"0x{profile.vector_page:08x}"
    payload["preloads"] = [
        {"file_offset": f"0x{off:x}", "length": f"0x{length:x}", "destination": f"0x{dst:08x}"}
        for off, length, dst in profile.preloads
    ]
    payload["aux_read_windows"] = [
        {"base": f"0x{base:08x}", "size": size} for base, size in profile.aux_read_windows
    ]
    return payload
