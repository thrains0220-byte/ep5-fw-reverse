"""Exact stock image identity gate for every patch, relocation and call.

A firmware picture is identified by its **whole-image SHA-256** together with the
model/version it was decoded from and the load addresses the patch table was
derived for. A version string, a file name or a prefix signature is never enough:
two builds can carry the same marketing version and move bytes.

`verify()` fails closed and raises `StockIdentityError` with a stable reason code,
so a caller cannot continue on a partially matching image.
"""
from dataclasses import dataclass
import hashlib
from pathlib import Path

STOCK_HASH = "dfe255e4d5a43329712c1fdfd6861ee1f3ef54a268b6096628bf045d8cc590df"
MAIN_BASE = 0x7E101020
MAIN_BYTES = 15728576
PROFILE_WORD = 0x45108180
MODEL = "E-P5"
VERSION = "1.8"

# Patch points the project has ever written. Address, expected stock bytes and
# the label of the replacement. Anything outside this table is not a profile site.
PATCH_SITES = (
    (0x7E3ED8D1, "cdb36ff010", "_ep5_art_entry"),
    (0x7E3ED835, "dd62f20000a014", "_ep5_param_entry"),
    (0x7E3ED850, "dd57a700000014", "_ep5_wait_entry"),
    (0x7E3F2476, "cd4bb60004", "_ep5_release_entry"),
    (0x7E40B4E1, "cdab09b010", "_ep5_art_list_entry"),
    (0x7E3F242F, "838d1da500", "_ep5_caller_entry"),
    (0x7E28DD37, "cd09012008", "_ep5_file_entry"),
    (0x7E28DE51, "fcddffffffff", "FILEFGND bounded wait"),
    # W13: the stock GUI message-loop key hook. The five-byte call prefix is
    # replaced byte for byte; the decoder overlay hook was retired with the
    # self-drawn page path (Disp_LayerCustom stays stock).
    (0x7EAB7B61, "cd00fcf030", "_ep5_key_entry"),
)
# Ticket 07b: stock tone/matrix consumer hook points and the two ROM matrix
# literals redirected to the CORE-owned fixed consumer matrix cache.
QLUT_SITES = (
    (0x7E2342E7, "cd94e3c00c", "qlut_tone_selector_call"),
    (0x7E230447, "420c47104308", "qlut_matrix_consumer_entry"),
    (0x7E230500, "da6e457e", "qlut_matrix_rom_first_literal"),
    (0x7E23050B, "ec6e457e", "qlut_matrix_rom_second_literal"),
)
# Ticket 06: Setup fixed-count menu table and visibility slot stock bytes.
# These are data edits, not jump sites, and are verified before any overlay is
# applied.  Single source of truth: tools/setup_menu_hook.py imports this table.
SETUP_MENU_SITES = (
    (0x7ED9A82A, "0700", "setup_variant0_count"),
    (0x7ED9A82C, "32a5d97e", "setup_variant0_items"),
    (0x7ED98C9C, "0482d97e", "setup_page_f12_table"),
    (0x7ED98CA0, "0100", "setup_page_f12_count"),
    (0x7EDB6A46, "0700", "setup_label_descriptor_count"),
    (0x7EDB6A48, "685bdb7e", "setup_label_descriptor_labels"),
    (0x7EDB6A4C, "f85edb7e", "setup_label_descriptor_help"),
    (0x7E8E3F30, "f4e7667e", "setup_visibility_slot0"),
)
LANGUAGE_SHA256 = "3841b463195455554ebf0ec80ee7e15c53394e43a54fdc646457b2b7d5b718d8"
LANGUAGE_BYTES = 22_937_536
# Candidate code cave: freshly erased flash in the pinned image.
CAVE_BASE = 0x7E128010
CAVE_LIMIT = 0x7E130000


@dataclass(frozen=True)
class Profile:
    model: str
    version: str
    profile_word: int
    base: int
    bytes: int
    sha256: str
    cave: tuple = (CAVE_BASE, CAVE_LIMIT)


PROFILE = Profile(MODEL, VERSION, PROFILE_WORD, MAIN_BASE, MAIN_BYTES, STOCK_HASH)


class StockIdentityError(RuntimeError):
    """A stock image or recovery card failed an identity check."""

    def __init__(self, reason, detail):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


def verify(data, profile=PROFILE, sites=PATCH_SITES, setup_sites=None, qlut_sites=None):
    """Verify a complete stock image; return the bound identity record.

    `setup_sites` defaults to the pinned Ticket-06 Setup menu table sites only
    for the exact production profile; synthetic profiles use their own sites.
    """
    data = bytes(data)
    if len(data) != profile.bytes:
        raise StockIdentityError("EP5_STOCK_SIZE",
                                 f"expected {profile.bytes} bytes, saw {len(data)}")
    digest = hashlib.sha256(data).hexdigest()
    if digest != profile.sha256:
        # A same-version image with one changed byte lands here, which is the
        # whole point: the version and the file name are not the identity.
        raise StockIdentityError("EP5_STOCK_HASH",
                                 f"{profile.model} {profile.version} image hash {digest} != "
                                 f"{profile.sha256}")
    if profile.profile_word != PROFILE_WORD:
        raise StockIdentityError("EP5_STOCK_PROFILE",
                                 f"{profile.model} {profile.version} carries profile word "
                                 f"{profile.profile_word:#010x}, expected {PROFILE_WORD:#010x}")
    if profile.base != MAIN_BASE:
        raise StockIdentityError("EP5_STOCK_LOAD_ADDRESS",
                                 f"load base {profile.base:#010x} is not the pinned "
                                 f"{MAIN_BASE:#010x}")
    if setup_sites is None:
        setup_sites = SETUP_MENU_SITES if profile == PROFILE else ()
    if qlut_sites is None:
        qlut_sites = QLUT_SITES if profile == PROFILE else ()
    checked = []
    for address, expected, label in (*sites, *setup_sites, *qlut_sites):
        blob = bytes.fromhex(expected)
        if address < profile.base or address + len(blob) > profile.base + profile.bytes:
            raise StockIdentityError("EP5_STOCK_LOAD_ADDRESS",
                                     f"site {label} at {address:#010x} lies outside the image")
        offset = address - profile.base
        if data[offset:offset + len(blob)] != blob:
            raise StockIdentityError("EP5_STOCK_SITE",
                                     f"patch point {label} at {address:#010x} does not hold "
                                     f"the pinned bytes")
        checked.append(dict(address=hex(address), label=label, bytes=len(blob)))
    cave_base, cave_limit = profile.cave
    if not (profile.base <= cave_base < cave_limit <= profile.base + profile.bytes):
        raise StockIdentityError("EP5_STOCK_LOAD_ADDRESS",
                                 f"candidate region {cave_base:#010x}-{cave_limit:#010x} lies "
                                 "outside the image")
    cave = data[cave_base - profile.base:cave_limit - profile.base]
    if cave != b"\xff" * len(cave):
        raise StockIdentityError("EP5_STOCK_CAVE",
                                 f"candidate region {cave_base:#010x}-{cave_limit:#010x} is "
                                 "not erased in this image")
    return dict(model=profile.model, version=profile.version,
                profile_word=hex(profile.profile_word), base=hex(profile.base),
                bytes=profile.bytes, sha256=digest, sites=checked,
                setup_sites=len(setup_sites), qlut_sites=len(qlut_sites),
                cave=dict(base=hex(cave_base), limit=hex(cave_limit), erased=True),
                version_or_prefix_is_not_identity=True)


def verify_language(data):
    """Verify the pinned block-01 language payload before any language edit."""
    data = bytes(data)
    if len(data) != LANGUAGE_BYTES:
        raise StockIdentityError("EP5_LANGUAGE_SIZE",
                                 f"expected {LANGUAGE_BYTES} bytes, saw {len(data)}")
    digest = hashlib.sha256(data).hexdigest()
    if digest != LANGUAGE_SHA256:
        raise StockIdentityError("EP5_LANGUAGE_HASH",
                                 f"language block hash {digest} != {LANGUAGE_SHA256}")
    return dict(bytes=len(data), sha256=digest)


def verify_file(path):
    return verify(Path(path).read_bytes())


# The official recovery medium holds the *vendor updater container*, not the
# decoded MAIN image the patches are verified against. Their hashes differ, and
# confusing them would make an operator reject a correct recovery card.
RECOVERY_SHA256 = "cc59a4e13b3bf6c46405bd396975cb9c93a7634b7a4a36822259b1fc498b5cfd"
RECOVERY_NAME = "OLY_E_108_1800_0000_0000.BIN"
RECOVERY_BYTES = 44826624
RECOVERY_DIR = "DCOLYMP"
RECOVERY_CONTAINER = f"{RECOVERY_DIR}/E1089999.BIN"
# The recovery card must stay independent of the candidate: no add-on artefact of
# any kind, in any case, at any depth. Checksum/readme sidecars are allowed.
FORBIDDEN_SUFFIXES = (".e5p", ".ep5p", ".cfg", ".lut")
FORBIDDEN_NAMES = ("core.bin", "list.txt", "stage1.research.bin", "manifest.json")


def recovery_report(recovery, candidate=None):
    """Evaluate a recovery card without raising; `ok` requires a proven check.

    A valid recovery card alone proves only its own contents. `ok` stays false
    and a blocked code is recorded unless a candidate card was supplied *and* it
    is on a separate anchor, so "independence was not verified" can never look
    like a pass."""
    try:
        report = recovery_card(recovery, candidate)
    except StockIdentityError as error:
        return dict(ok=False, candidate_checked=candidate is not None,
                    reason=error.reason, detail=error.detail,
                    physical_media_proven=False)
    report["candidate_checked"] = candidate is not None
    if candidate is None:
        report["ok"] = False
        report["blocked"] = "EP5_RECOVERY_INDEPENDENCE_NOT_CHECKED"
        report["detail"] = ("the recovery card contents are valid, but no candidate card was "
                            "supplied, so independence from the candidate was not verified")
    elif report["independent_of_candidate"] is not True:
        report["ok"] = False
        report["blocked"] = "EP5_RECOVERY_SAME_VOLUME"
        report["detail"] = ("the candidate card is on the same volume as the recovery card; "
                            "path separation is not media independence")
    else:
        report["ok"] = True
    return report


def recovery_card(recovery, candidate=None):
    """Verify an official recovery card and its independence from a candidate."""
    recovery = Path(recovery)
    if not recovery.is_dir():
        raise StockIdentityError("EP5_RECOVERY_MISSING", f"{recovery} is not a directory")
    root = recovery.resolve()
    # Either the vendor file at the card root or the rebuild inside DCOLYMP/: both
    # are the same updater container and are verified by its own SHA-256.
    image = next((root / name for name in (RECOVERY_NAME, RECOVERY_CONTAINER)
                  if (root / name).is_file()), None)
    if image is None:
        raise StockIdentityError("EP5_RECOVERY_MISSING",
                                 f"neither {RECOVERY_NAME} nor {RECOVERY_CONTAINER} is on the card")
    data = image.read_bytes()
    if len(data) != RECOVERY_BYTES:
        raise StockIdentityError("EP5_RECOVERY_SIZE",
                                 f"{image.name} is {len(data)} B, expected {RECOVERY_BYTES}")
    digest = hashlib.sha256(data).hexdigest()
    if digest != RECOVERY_SHA256:
        raise StockIdentityError("EP5_RECOVERY_HASH",
                                 f"{image.name} hash {digest} != {RECOVERY_SHA256}")
    if not (root / RECOVERY_DIR).is_dir():
        raise StockIdentityError("EP5_RECOVERY_LAYOUT", f"{RECOVERY_DIR}/ is missing")
    offenders = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        name = path.name.lower()
        relative = path.relative_to(root).as_posix()
        allowed_container = relative in (RECOVERY_NAME, RECOVERY_CONTAINER)
        if name in FORBIDDEN_NAMES or name.startswith("stage1") or \
                (name.endswith(FORBIDDEN_SUFFIXES) and not allowed_container):
            offenders.append(relative)
    if offenders:
        raise StockIdentityError("EP5_RECOVERY_NOT_INDEPENDENT",
                                 "the recovery card contains add-on files: " + ", ".join(offenders))
    report = dict(recovery=str(root), image=str(image.relative_to(root)).replace("\\", "/"),
                  bytes=len(data), sha256=digest, directory=RECOVERY_DIR,
                  addon_files_found=[], independent_of_candidate=None,
                  physical_media_proven=False,
                  decoded_main_sha256=STOCK_HASH)
    if candidate is not None:
        candidate = Path(candidate)
        if not candidate.is_dir():
            raise StockIdentityError("EP5_CANDIDATE_MISSING",
                                     f"{candidate} is not a directory")
        card = candidate.resolve()
        if card == root:
            raise StockIdentityError("EP5_RECOVERY_NOT_INDEPENDENT",
                                     "the candidate card and the recovery card are the same path")
        for left, right in ((card, root), (root, card)):
            if left == right or left in right.parents:
                raise StockIdentityError(
                    "EP5_RECOVERY_NOT_INDEPENDENT",
                    f"{left} contains {right}; a nested card is not a separate medium")
        if card.anchor.lower() == root.anchor.lower():
            # Same volume: the model can only prove path separation, never media
            # independence, so this is reported instead of silently accepted.
            report["independent_of_candidate"] = False
        else:
            report["independent_of_candidate"] = True
        report["candidate"] = str(card)
        report["separate_volume"] = report["independent_of_candidate"]
    return report
