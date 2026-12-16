"""One card layout, and the gate that proves a delivery is that layout.

W19 exists because the W18 package shipped the *containers*:

    installer/DCOLYMP/E1089999.BIN   15,490,568 B, starts with PK\x03\x04
    recovery/DCOLYMP/E1089999.BIN    15,312,694 B, starts with PK\x03\x04

The camera wants the 44,826,624-byte raw image that is *inside* those zips.
Copying the shell to the card makes the update lamp stay solid (no flash, no
timeout) and the only way out is pulling the battery.  So this module owns:

  * the one on-card layout (which member lives where, byte identity included);
  * `gate()`, a fail-closed check used by the packer, by the audit and by the
    tier-3 verification step;
  * `negative_control()`, which re-runs the gate on a package where the shell
    is put back on purpose - the gate must fail there.

Nothing here executes firmware, opens a camera or writes a card.
"""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
import sys

RAW_BYTES = 44_826_624
RAW_MAGIC = b"\x4f\x45\x10\x80"
SHELL_MAGIC = b"PK\x03\x04"

CARD_IMAGE = "DCOLYMP/E1089999.BIN"
RECOVERY_IMAGE = "RECOVERY/E1089999.BIN.recovery"
CARD_DOCS = ("READ-ME.txt", "READ-SD-UPDATE.txt", "先读.txt")
CORE_CARD_FILES = ("EP5MODS/CORE.BIN", "EP5MODS/LUT.E5P",
                   "EP5MODS/L0000001.LUT", "EP5MODS/LIST.TXT")

# The stale sentences the shell's W16/12-08 documents carried.  They may not
# reappear in the delivered documents: one package must not hold two stories.
STALE_DOC_MARKERS = ("真机目前看不到这个菜单", "没有 surface", "2026-12-08",
                     "本版本未在机身安装或拍摄")
READ_ME_REQUIRED = ("44,826,624", "4F 45 10 80", "LUT风格", "ART 设置页", "EP5UI.STAT", "常亮",
                    "不可", "恢复卡", "卡根")
READ_SD_REQUIRED = ("44,826,624", "DCOLYMP", "LUT风格", "ART", "常亮",
                    "恢复", "不可")


class CardPackageError(ValueError):
    """The package is not a card the camera can consume."""


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read_members(source):
    """Return {member name: bytes} for a directory or a ZIP."""
    source = Path(source)
    members = {}
    if source.is_dir():
        for path in sorted(source.rglob("*")):
            if path.is_file():
                members[path.relative_to(source).as_posix()] = path.read_bytes()
        return members
    if not source.is_file():
        raise CardPackageError("no such package: %s" % source)
    with ZipFile(source) as bundle:
        if bundle.testzip():
            raise CardPackageError("corrupt ZIP: %s" % source)
        for info in bundle.infolist():
            if info.is_dir():
                continue
            members[info.filename] = bundle.read(info)
    return members


def check_image(name, data):
    """The card image must be the raw 44,826,624-byte image, never a shell."""
    if data[:4] == SHELL_MAGIC:
        raise CardPackageError(
            "%s is a ZIP shell (PK\\x03\\x04, %d B); copy the raw %d B image inside it"
            % (name, len(data), RAW_BYTES))
    if len(data) != RAW_BYTES:
        raise CardPackageError(
            "%s is %d B, expected the raw image's %d B" % (name, len(data), RAW_BYTES))
    if data[:4] != RAW_MAGIC:
        raise CardPackageError(
            "%s starts with %s, expected raw MN103 image magic %s"
            % (name, data[:4].hex(" "), RAW_MAGIC.hex(" ")))


def extract_image(container):
    """Return the raw card image stored inside a trial/recovery container."""
    container = Path(container)
    with ZipFile(container) as bundle:
        if CARD_IMAGE not in bundle.namelist():
            raise CardPackageError("%s has no %s" % (container, CARD_IMAGE))
        data = bundle.read(CARD_IMAGE)
    check_image(str(container) + ":" + CARD_IMAGE, data)
    return data


def parse_sums(text):
    entries = {}
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        parts = line.split(None, 1)
        if len(parts) != 2 or len(parts[0]) != 64 or any(
                char not in "0123456789abcdef" for char in parts[0].lower()):
            raise CardPackageError("SHA256SUMS line %d is malformed: %r" % (number, line))
        digest, name = parts[0], parts[1].strip()
        if name in entries:
            raise CardPackageError("SHA256SUMS lists %s twice" % name)
        entries[name] = digest
    return entries


def expected_card_files(members):
    """Card files = both images, the three documents and every EP5MODS member."""
    ep5mods = sorted(name for name in members if name.startswith("EP5MODS/"))
    missing = [name for name in CORE_CARD_FILES if name not in members]
    if missing:
        raise CardPackageError("the card is missing " + ", ".join(missing))
    return [CARD_IMAGE, RECOVERY_IMAGE, *CARD_DOCS, *ep5mods]


def gate(members, expected=None):
    """Fail closed unless the package is exactly the card the camera reads.

    `expected` is an optional {member: sha256} map the caller got from the
    verified build (the packer uses it to bind the shipped bytes to the build).
    """
    members = dict(members)
    checks = {}

    def check(name, condition, detail):
        if not condition:
            raise CardPackageError("%s failed: %s" % (name, detail))
        checks[name] = detail

    images = sorted(name for name in members if name.rsplit("/", 1)[-1] == "E1089999.BIN")
    check("one_card_image", images == [CARD_IMAGE],
          "exactly one E1089999.BIN and it is the card image: %s" % (images or "none"))
    check("no_container_paths",
          not [name for name in members
               if name.startswith(("installer/", "recovery/")) or name.endswith(".zip")],
          "no installer//recovery/ container paths and no nested *.zip")
    if CARD_IMAGE not in members:
        raise CardPackageError("missing %s" % CARD_IMAGE)
    if RECOVERY_IMAGE not in members:
        raise CardPackageError("missing %s" % RECOVERY_IMAGE)
    check_image(CARD_IMAGE, members[CARD_IMAGE])
    checks["installer_raw_image"] = (
        "%s = %d B, head %s, sha256 %s"
        % (CARD_IMAGE, len(members[CARD_IMAGE]), members[CARD_IMAGE][:4].hex(" ").upper(),
           sha256(members[CARD_IMAGE])))
    check_image(RECOVERY_IMAGE, members[RECOVERY_IMAGE])
    checks["recovery_raw_image"] = (
        "%s = %d B, head %s, sha256 %s"
        % (RECOVERY_IMAGE, len(members[RECOVERY_IMAGE]),
           members[RECOVERY_IMAGE][:4].hex(" ").upper(), sha256(members[RECOVERY_IMAGE])))
    shells = [name for name, data in members.items() if data[:4] == SHELL_MAGIC]
    check("no_zip_shell_content", not shells,
          "no member is a PK zip shell" if not shells
          else "PK zip shells at: " + ", ".join(shells))

    card_files = expected_card_files(members)
    if "SHA256SUMS" not in members:
        raise CardPackageError("missing SHA256SUMS")
    entries = parse_sums(members["SHA256SUMS"].decode("utf-8"))
    check("sha256sums_complete", sorted(entries) == sorted(card_files),
          "SHA256SUMS lists exactly the %d card files (missing: %s; extra: %s)"
          % (len(card_files), sorted(set(card_files) - set(entries)),
             sorted(set(entries) - set(card_files))))
    wrong = [name for name, digest in entries.items() if sha256(members[name]) != digest]
    check("sha256sums_match", not wrong,
          "every listed hash matches the shipped bytes" if not wrong
          else "hash mismatch: " + ", ".join(wrong))

    read_me = members.get("READ-ME.txt", b"").decode("utf-8", "replace")
    read_sd = members.get("READ-SD-UPDATE.txt", b"").decode("utf-8", "replace")
    stale = [marker for marker in STALE_DOC_MARKERS if marker in read_me + read_sd]
    check("docs_no_stale_claims", not stale,
          "the W16/12-08 sentences are gone" if not stale else "stale text: " + ", ".join(stale))
    installer_sha, recovery_sha = sha256(members[CARD_IMAGE]), sha256(members[RECOVERY_IMAGE])
    check("read_me_matches_images",
          installer_sha in read_me and recovery_sha in read_me,
          "READ-ME.txt prints the hashes of the two images it ships")
    missing = [token for token in READ_ME_REQUIRED if token not in read_me]
    check("read_me_w18_steps", not missing,
          "READ-ME.txt carries the raw size/magic, both hashes, the card-root layout, "
          "the W19 ART row rename (no menu step) and the solid-lamp warning"
          if not missing else "READ-ME.txt missing: " + ", ".join(missing))
    missing = [token for token in READ_SD_REQUIRED if token not in read_sd]
    check("read_sd_update_w18_steps", not missing,
          "READ-SD-UPDATE.txt carries the W19 ART rename step and the solid-lamp warning"
          if not missing else "READ-SD-UPDATE.txt missing: " + ", ".join(missing))

    if expected:
        wrong = [name for name, digest in expected.items()
                 if name not in members or sha256(members[name]) != digest]
        check("expected_hashes", not wrong,
              "%d build-bound member hashes match" % len(expected) if not wrong
              else "unexpected bytes: " + ", ".join(wrong))
    return {"ok": True, "checks": checks, "sha256sums_entries": len(entries)}


def sums_text(members):
    return "".join("%s  %s\n" % (sha256(members[name]), name)
                   for name in sorted(expected_card_files(members))).encode("utf-8")


def assemble(installer_raw, recovery_raw, card_dir, read_me, read_sd_update,
             read_first, verification=None):
    """Build the complete package in memory from verified inputs."""
    check_image(CARD_IMAGE, installer_raw)
    check_image(RECOVERY_IMAGE, recovery_raw)
    card_dir = Path(card_dir)
    members = {CARD_IMAGE: installer_raw, RECOVERY_IMAGE: recovery_raw}
    for path in sorted((card_dir / "EP5MODS").iterdir()):
        if path.is_file():
            members["EP5MODS/" + path.name] = path.read_bytes()
    members["READ-ME.txt"] = read_me
    members["READ-SD-UPDATE.txt"] = read_sd_update
    members["先读.txt"] = read_first
    for name, data in (verification or {}).items():
        members[name if name.startswith("verification/") else "verification/" + name] = data
    members["SHA256SUMS"] = sums_text(members)
    return members


def write_layout(members, out):
    out = Path(out)
    if out.exists():
        raise FileExistsError(out)
    for name, data in members.items():
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return out


def write_zip(members, target):
    target = Path(target)
    if target.exists():
        raise FileExistsError(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(target, "x", ZIP_DEFLATED) as bundle:
        for name in sorted(members):
            info = ZipInfo(name, (2026, 12, 14, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            if not name.isascii():
                info.flag_bits |= 0x800
            bundle.writestr(info, members[name])
    with ZipFile(target) as bundle:
        if bundle.testzip():
            raise CardPackageError("corrupt ZIP: %s" % target)
        if sorted(bundle.namelist()) != sorted(members):
            raise CardPackageError("ZIP members differ from the layout")
        for name, data in members.items():
            if bundle.read(name) != data:
                raise CardPackageError("ZIP readback mismatch: " + name)
    return target


def shell_of(members):
    """A faithful reproduction of the W18 mistake: zip the raw image again."""
    import io
    buffer = io.BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as bundle:
        info = ZipInfo(CARD_IMAGE, (2026, 12, 8, 0, 0, 0))
        info.compress_type = ZIP_DEFLATED
        bundle.writestr(info, members[CARD_IMAGE])
    return buffer.getvalue()


def negative_control(members):
    """Put the shell back on purpose; the gate must refuse each variant."""
    results = []
    shell = shell_of(members)

    def attempt(name, variant):
        try:
            gate(variant)
        except CardPackageError as error:
            return dict(name=name, expected="fail", observed="fail", error=str(error))
        return dict(name=name, expected="fail", observed="pass",
                    error="the gate accepted a shell - this is a defect")

    # 1. The exact W18 layout: shell at the card path, stale sums.
    variant = dict(members)
    variant[CARD_IMAGE] = shell
    results.append(attempt("shell_at_card_path", variant))
    # 2. Harder: shell at the card path with the mismatch hidden by new sums.
    variant = dict(members)
    variant[CARD_IMAGE] = shell
    variant["SHA256SUMS"] = sums_text(variant)
    results.append(attempt("shell_with_matching_sums", variant))
    # 3. The W18 path itself, shell next to the raw image.
    variant = dict(members)
    variant["installer/" + CARD_IMAGE] = shell
    results.append(attempt("old_installer_path", variant))
    # 4. A second same-named card image under RECOVERY/.
    variant = dict(members)
    variant["RECOVERY/" + CARD_IMAGE] = members[RECOVERY_IMAGE]
    results.append(attempt("second_same_named_bin", variant))

    failures = [item for item in results if item["observed"] != "fail"]
    if failures:
        raise CardPackageError("negative control did not fail: "
                               + ", ".join(item["name"] for item in failures))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, required=True,
                        help="package directory or ZIP to gate")
    parser.add_argument("--expect", type=Path, default=None,
                        help="JSON {member: sha256} the package must match")
    parser.add_argument("--negative-control", action="store_true",
                        help="also prove the gate rejects a shell at the card path")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    expected = json.loads(args.expect.read_text(encoding="utf-8")) if args.expect else None
    try:
        members = read_members(args.package)
        report = gate(members, expected)
        if args.negative_control:
            report["negative_controls"] = negative_control(members)
    except CardPackageError as error:
        report = {"ok": False, "error": str(error)}
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                            encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if report.get("ok") is not True:
        raise SystemExit(1)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    main()
