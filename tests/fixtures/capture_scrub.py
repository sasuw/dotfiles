"""Scrub envmaker journals and check staged captures before publication."""

import json
import os
from pathlib import Path
import re
import sys


UUID = re.compile(rb"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
WHITESPACE = re.compile(r"[ \t\r\n]*")
RECOVERY = "recover.pending.txt"
GENERATION = re.compile(rb"\bgeneration_[0-9a-f]{32}\b")
APPLY_OPERATION = re.compile(rb'"operation"\s*:\s*"([0-9a-f]{32})"')
CAPTURE_TIME = re.compile(rb"\ncaptured\t\d{4}-\d{2}-\d{2}T00:00Z\n$")


class CaptureError(Exception):
    pass


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate key")
    return fields


def reject_constant(_value):
    raise ValueError("non-JSON constant")


DECODER = json.JSONDecoder(object_pairs_hook=unique_fields, parse_constant=reject_constant)


def skip_space(text, start):
    return WHITESPACE.match(text, start).end()


def object_fields(text, start):
    """Yield the members and value spans of an already validated object."""
    cursor = skip_space(text, start + 1)
    while text[cursor] != "}":
        key_start = cursor
        key, end = DECODER.raw_decode(text, cursor)
        colon = skip_space(text, end)
        start = skip_space(text, colon + 1)
        value, end = DECODER.raw_decode(text, start)
        yield key, value, start, end, key_start
        cursor = skip_space(text, end)
        if text[cursor] == ",":
            cursor = skip_space(text, cursor + 1)


def array_items(text, start):
    cursor = skip_space(text, start + 1)
    while text[cursor] != "]":
        value, end = DECODER.raw_decode(text, cursor)
        yield value, cursor
        cursor = skip_space(text, end)
        if text[cursor] == ",":
            cursor = skip_space(text, cursor + 1)


def scrub_journal(contents, *, recovery=False, operations=None):
    try:
        text = contents.decode("utf-8")
        journal = DECODER.decode(text)
    except (ValueError, RecursionError):
        label = "recovery" if recovery else "completed journal"
        raise CaptureError(f"malformed {label} JSON") from None
    if not isinstance(journal, dict):
        raise CaptureError("journal must be a JSON object")
    if recovery and not isinstance(journal.get("parents_before"), dict):
        raise CaptureError(f"{RECOVERY}: invalid parents_before")

    replacements = []

    def replace_identifier(value, start, end, placeholder, label):
        if value is None or value == "":
            return
        if not isinstance(value, str) or not UUID.fullmatch(value.encode("utf-8", "surrogatepass")):
            raise CaptureError(f"invalid filesystem context {label}")
        replacements.append((start, end, json.dumps(placeholder)))

    def scrub_context(context, start):
        if context is None:
            return
        if not isinstance(context, dict):
            raise CaptureError("invalid filesystem context")
        for key, value, start, end, _ in object_fields(text, start):
            if key == "boot_id":
                replace_identifier(value, start, end, "@BOOT_ID@", "boot_id")
            elif key == "devices":
                if not isinstance(value, dict):
                    raise CaptureError("invalid filesystem context devices")
                for device, uuid, value_start, value_end, key_start in object_fields(text, start):
                    replace_identifier(uuid, value_start, value_end, "@FS_UUID@", "devices value")
                    if operations is not None:
                        key_end = DECODER.raw_decode(text, key_start)[1]
                        replacements.append((key_start, key_end, json.dumps(device_id(device))))

    devices, inodes, pids = {}, {}, {}

    def device_id(device):
        if not re.fullmatch(r"[0-9]+", device):
            raise CaptureError("invalid filesystem context device")
        return str(devices.setdefault(device, len(devices) + 1))

    def scrub_recovery_fields():
        operation = journal.get("id")
        if operation is not None:
            if not isinstance(operation, str) or not re.fullmatch(r"[0-9a-f]{32}", operation):
                raise CaptureError("invalid recovery operation ID")
            register_id(operations, operation.encode("ascii"))

        for _, pair, start, end, _ in object_fields(text, fields["parents_before"]):
            if not isinstance(pair, str) or not re.fullmatch(r"[0-9]+:[0-9]+", pair):
                raise CaptureError("invalid recovery device/inode pair")
            device, _ = pair.split(":")
            inode = inodes.setdefault(pair, len(inodes) + 1001)
            replacements.append((start, end, json.dumps(f"{device_id(device)}:{inode}")))

        manifests = {}
        for state in ("old", "new"):
            if state not in fields:
                continue
            if not isinstance(journal[state], dict):
                raise CaptureError("invalid recovery state")
            for key, value, start, end, _ in object_fields(text, fields[state]):
                if key == "manifest_sha256" and value is not None:
                    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
                        raise CaptureError("invalid recovery manifest digest")
                    index = manifests.setdefault(value, len(manifests) + 1)
                    replacements.append((start, end, json.dumps(f"{index:064x}")))

        scopes = [skip_space(text, 0)]
        if "runs" in fields:
            if not isinstance(journal["runs"], list):
                raise CaptureError("invalid recovery runs")
            for run, start in array_items(text, fields["runs"]):
                if not isinstance(run, dict):
                    raise CaptureError("invalid recovery run")
                scopes.append(start)
        for scope in scopes:
            for key, value, start, end, _ in object_fields(text, scope):
                if key in ("pid", "started", "finished"):
                    if type(value) is not int or value < 0:
                        raise CaptureError("invalid recovery process or timestamp field")
                    number = pids.setdefault(value, len(pids) + 1001) if key == "pid" else 946684800
                    replacements.append((start, end, str(number)))

    if operations is not None:
        fields = {key: start for key, _, start, _, _ in object_fields(text, skip_space(text, 0))}
        scrub_recovery_fields()

    def visit(value, start):
        if isinstance(value, dict):
            for key, child, child_start, _, _ in object_fields(text, start):
                if key.endswith("_filesystem"):
                    scrub_context(child, child_start)
                visit(child, child_start)
        elif isinstance(value, list):
            for child, child_start in array_items(text, start):
                visit(child, child_start)

    visit(journal, skip_space(text, 0))
    for start, end, replacement in sorted(replacements, reverse=True):
        text = text[:start] + replacement + text[end:]
    return text.encode("utf-8")


def capture_files(directory):
    for path in directory.iterdir():
        if path.is_symlink():
            raise CaptureError("unexpected symlink in capture tree")
        if path.is_dir():
            yield from capture_files(path)
        elif path.is_file():
            yield path
        else:
            raise CaptureError("unexpected file type in capture tree")


def check_capture(name, contents):
    if UUID.search(os.fsencode(name)):
        raise CaptureError("UUID-shaped token remains in a capture filename")
    if UUID.search(contents):
        raise CaptureError(f"{name}: UUID-shaped token remains")


def scan(directory):
    for path in capture_files(directory):
        check_capture(path.relative_to(directory), path.read_bytes())


def register_id(values, original, prefix=b""):
    if original not in values:
        values[original] = prefix + f"{len(values) + 1:032x}".encode("ascii")


def normalize_onboard(captures, operations):
    generations = {}
    for contents in captures.values():
        for match in GENERATION.finditer(contents):
            register_id(generations, match[0], b"generation_")
    # Replace each ID once, including copies in paths and link text.
    ids = {**generations, **operations}
    if ids:
        pattern = re.compile(b"|".join(re.escape(old) for old in ids))
        for name, contents in captures.items():
            captures[name] = pattern.sub(lambda match: ids[match[0]], contents)


def onboard_provenance(captures, baseline):
    versions_name = Path("VERSIONS.tsv")
    provenance_name = Path("PROVENANCE.md")
    versions = captures[versions_name]
    if not CAPTURE_TIME.search(versions):
        raise CaptureError("invalid capture timestamp")
    old_versions = baseline / versions_name
    provenance = baseline / provenance_name
    if not provenance.is_file():
        raise CaptureError("missing onboarding provenance")
    if (old_versions.is_file()
            and CAPTURE_TIME.sub(b"", old_versions.read_bytes()) == CAPTURE_TIME.sub(b"", versions)
            and {p.relative_to(baseline) for p in capture_files(baseline)} == {*captures, provenance_name}
            and all((baseline / name).read_bytes() == contents
                    for name, contents in captures.items() if name != versions_name)):
        captures[versions_name] = old_versions.read_bytes()
        captures[provenance_name] = provenance.read_bytes()
        return

    values = dict(row.split("\t", 1) for row in versions.decode("ascii").splitlines())
    text = provenance.read_text(encoding="utf-8")
    fields = {
        "Program": ("revision \x60", r"[0-9a-f]{40}", values["envmaker"]),
        "Stow": ("", r"[0-9]+(?:\.[0-9]+)+", values["stow"]),
        "Perl": ("", r"v[0-9]+(?:\.[0-9]+)+", values["perl"]),
        "Captured": ("", r"\d{4}-\d{2}-\d{2}", values["captured"][:10]),
    }
    for field, (prefix, pattern, value) in fields.items():
        row = rf"(^\| {field}\s+\| [^|\n]*?{re.escape(prefix)}){pattern}"
        text, count = re.subn(row, lambda match: match[1] + value, text, count=1, flags=re.MULTILINE)
        if count != 1:
            raise CaptureError("cannot update onboarding provenance")
    text = re.sub(r"/opt/stow-[0-9.]+/bin/stow", f"/opt/stow-{values['stow']}/bin/stow", text)
    captures[provenance_name] = text.encode("utf-8")


def publish(staged, destination_root, path_values=None, baseline=None):
    substitutions = []
    if path_values is not None:
        recovery = staged / RECOVERY
        status = staged / "recover.pending.rc"
        if not recovery.is_file() or not status.is_file() or status.read_bytes() != b"0\n":
            raise CaptureError(f"{RECOVERY}: missing successful recovery capture")
        paths = zip(path_values, (b"@ROOT@", b"@STOW_MODULE@", b"@PERL@", b"@ENVMAKER@"))
        substitutions = [(os.fsencode(old), new) for old, new in paths if old]

    captures = {}
    operations = {}
    for path in sorted(capture_files(staged)):
        name = path.relative_to(staged)
        contents = path.read_bytes()
        if path_values is not None and name == Path(RECOVERY):
            contents = scrub_journal(contents, recovery=True, operations=operations)
        if path_values is not None and name.name.startswith("apply.") and name.suffix == ".json":
            for match in APPLY_OPERATION.finditer(contents):
                register_id(operations, match[1])
        for old, new in substitutions:
            contents = contents.replace(old, new)
        captures[name] = contents

    if path_values is not None:
        normalize_onboard(captures, operations)
        if baseline is not None:
            onboard_provenance(captures, baseline)
    for name, contents in captures.items():
        check_capture(name, contents)

    if path_values is not None:
        destination_root.parent.mkdir(parents=True, exist_ok=True)
    destination_root.mkdir()
    for name, contents in captures.items():
        destination = destination_root / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as stream:
            stream.write(contents)


def dispatch(args):
    command, *operands = args
    if command == "scrub-journal" and len(operands) == 1:
        sys.stdout.buffer.write(scrub_journal(Path(operands[0]).read_bytes()))
    elif command == "scan" and len(operands) == 1:
        scan(Path(operands[0]))
    elif command == "publish" and len(operands) == 2:
        publish(Path(operands[0]), Path(operands[1]))
    elif command == "publish-onboard" and len(operands) >= 2:
        baseline = Path(operands[6]) if len(operands) == 7 else None
        publish(Path(operands[0]), Path(operands[1]), operands[2:6], baseline)
    else:
        raise CaptureError("invalid capture scrub arguments")


try:
    dispatch(sys.argv[1:])
except CaptureError as error:
    print(error, file=sys.stderr)
    sys.exit(1)
except Exception:
    # Exceptions from parsers and I/O can contain raw capture contents.
    print("cannot process captures", file=sys.stderr)
    sys.exit(1)
