import hashlib
import struct
from pathlib import Path

import pytest

from reflexive import unwrap as MODULE
from reflexive.unwrap import Strategy


class FakeOptionalHeader:
    def __init__(self, entrypoint: int) -> None:
        self.AddressOfEntryPoint = entrypoint


class FakeSection:
    def __init__(self, *, virtual_address: int, virtual_size: int, raw_size: int, raw_offset: int) -> None:
        self.VirtualAddress = virtual_address
        self.Misc_VirtualSize = virtual_size
        self.SizeOfRawData = raw_size
        self.PointerToRawData = raw_offset


class FakePE:
    def __init__(self, entrypoint: int, sections: list[FakeSection]) -> None:
        self.OPTIONAL_HEADER = FakeOptionalHeader(entrypoint)
        self.sections = sections


IMAGE_BASE = 0x400000
TEXT_RVA = 0x1000
TEXT_OFFSET = 0x200
ENTRY_OFFSET = 0x60
CONFIG_TEXT = b"App Version String=Rev. 4876\r\nApplication Name=Test\r\nDemo Time Seconds=3600\r\n"


def align(value: int, alignment: int) -> int:
    return (value + alignment - 1) // alignment * alignment


def x86_code(function_count: int) -> bytes:
    # push ebp; mov ebp, esp; sub esp, 0x10; push esi; mov eax, [ebp+8]; test eax, eax; je +5;
    # call next; pop esi; mov esp, ebp; pop ebp; ret
    function = bytes.fromhex("558bec83ec10568b450885c07405e8000000005e8be55dc3")
    return function * function_count


def build_pe(code: bytes, entry_offset: int) -> bytes:
    raw_size = align(len(code), 0x200)
    image_size = TEXT_RVA + align(len(code), 0x1000)
    coff_header = struct.pack("<4sHHIIIHH", b"PE\0\0", 0x14C, 1, 0, 0, 0, 0xE0, 0x102)
    optional_header = struct.pack(
        "<HBBIIIIIIIIIHHHHHHIIIIHHIIIIII",
        0x10B, 6, 0, raw_size, 0, 0, TEXT_RVA + entry_offset, TEXT_RVA, TEXT_RVA + raw_size,
        IMAGE_BASE, 0x1000, 0x200, 4, 0, 0, 0, 4, 0, 0, image_size, TEXT_OFFSET, 0, 2, 0,
        0x100000, 0x1000, 0x100000, 0x1000, 0, 16,
    ) + bytes(16 * 8)
    section_header = struct.pack(
        "<8sIIIIIIHHI", b".text", len(code), TEXT_RVA, raw_size, TEXT_OFFSET, 0, 0, 0, 0, 0x60000020
    )
    headers = b"MZ" + bytes(0x3A) + struct.pack("<I", 0x40) + coff_header + optional_header + section_header
    return headers.ljust(TEXT_OFFSET, b"\0") + code.ljust(raw_size, b"\0")


def encrypt_with_stream(data: bytes, seed: int) -> bytes:
    state, a, b = MODULE.initialize_stream(seed)
    output = bytearray(len(data))
    for index, value in enumerate(data):
        key, a, b = MODULE.stream_next_byte(state, a, b)
        output[index] = (value + key) & 0xFF
    return bytes(output)


def write_wrapped_game(tmp_path: Path, *, wrapper_skips_entry: bool, payload_skip: int) -> tuple[Path, Strategy, bytes]:
    wrapper_root = tmp_path / "Game"
    reflexive_dir = wrapper_root / "ReflexiveArcade"
    reflexive_dir.mkdir(parents=True)

    wrapper_binary = wrapper_root / "game.exe"
    wrapper_binary.write_bytes(b"MZ" + (MODULE.NATIVE_ENTRY_SKIP_MARKER if wrapper_skips_entry else b""))
    (reflexive_dir / "RAW_003.wdt").write_bytes(bytes(0x100))

    plain_child = build_pe(x86_code(64), ENTRY_OFFSET)
    config_path = reflexive_dir / "RAW_002.wdt"
    encrypted_config = encrypt_with_stream(CONFIG_TEXT, len(plain_child))
    config_path.write_bytes(encrypted_config)

    seed2 = MODULE.derive_seed2(encrypted_config, MODULE.parse_config(CONFIG_TEXT))
    region_start = TEXT_OFFSET + ENTRY_OFFSET + payload_skip
    region_end = TEXT_OFFSET + len(x86_code(64))
    child = bytearray(plain_child)
    child[region_start:region_end] = encrypt_with_stream(plain_child[region_start:region_end], seed2)
    child_payload = wrapper_root / "game.RWG"
    child_payload.write_bytes(child)

    strategy = Strategy(
        kind="static",
        reason="test",
        wrapper_binary=wrapper_binary,
        output_executable_name="game.exe",
        child_payload=child_payload,
        config_path=config_path,
    )
    return wrapper_root, strategy, plain_child


def test_native_region_starts_at_entrypoint_without_skip() -> None:
    pe = FakePE(
        0x1100,
        [FakeSection(virtual_address=0x1000, virtual_size=0x2000, raw_size=0x1000, raw_offset=0x400)],
    )

    assert MODULE.native_encrypted_region(pe, False, 0) == (0x500, 0xF00)


def test_native_region_skips_wrapper_stub_bytes() -> None:
    pe = FakePE(
        0x1100,
        [FakeSection(virtual_address=0x1000, virtual_size=0x2000, raw_size=0x1000, raw_offset=0x400)],
    )

    assert MODULE.native_encrypted_region(pe, False, MODULE.NATIVE_ENTRY_SKIP) == (0x505, 0xEFB)

def test_short_fixed_region_clamps_then_skips_stub() -> None:
    pe = FakePE(
        0x1100,
        [FakeSection(virtual_address=0x1000, virtual_size=0x2000, raw_size=0x1000, raw_offset=0x400)],
    )

    assert MODULE.native_encrypted_region(pe, True, MODULE.NATIVE_ENTRY_SKIP) == (0x505, 0x7B)

def test_native_region_requires_payload_after_entry_stub() -> None:
    pe = FakePE(
        0x100B,
        [FakeSection(virtual_address=0x1000, virtual_size=0x10, raw_size=0x10, raw_offset=0x400)],
    )

    with pytest.raises(RuntimeError, match="too short"):
        MODULE.native_encrypted_region(pe, False, MODULE.NATIVE_ENTRY_SKIP)

def test_parse_args_requires_extracted_root() -> None:
    with pytest.raises(SystemExit):
        MODULE.parse_args([])

def test_parse_args_accepts_explicit_extracted_root() -> None:
    args = MODULE.parse_args(["--extracted-root", "artifacts/extracted/rutracker", "--force"])

    assert args.extracted_root == Path("artifacts/extracted/rutracker")
    assert args.force is True

def test_default_output_root_requires_source_scoped_root() -> None:
    with pytest.raises(RuntimeError, match="unable to infer source id"):
        MODULE.default_output_root(Path("/tmp/reflexive-extracted"))


def test_materialize_record_can_skip_existing_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    extracted_root = tmp_path / "extracted"
    wrapper_root = extracted_root / "Game"
    wrapper_root.mkdir(parents=True)
    destination_root = tmp_path / "unwrapped" / "Game"
    destination_root.mkdir(parents=True)
    direct_exe = wrapper_root / "game.exe"
    direct_exe.write_bytes(b"MZ")

    monkeypatch.setattr(
        MODULE,
        "choose_strategy",
        lambda record, wrapper_root: Strategy(
            kind="direct",
            reason="test",
            direct_executable=direct_exe,
            output_executable_name=direct_exe.name,
        ),
    )
    monkeypatch.setattr(MODULE, "copy_support_tree", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("should not copy")))

    record = {
        "root": "Game",
        "binary_candidates": [],
    }

    summary = MODULE.materialize_record(
        record,
        extracted_root,
        tmp_path / "unwrapped",
        False,
        skip_existing=True,
    )

    assert summary["status"] == "skipped_existing"


def test_pre_skip_wrapper_decrypts_from_entrypoint(tmp_path: Path) -> None:
    # Wrappers built before the 2010 entry-skip feature (e.g. Crimsonland 2008-08 .. 2009-01) encrypt from the
    # entrypoint itself; skipping five bytes there used to shift the keystream and leave the span scrambled.
    wrapper_root, strategy, plain_child = write_wrapped_game(tmp_path, wrapper_skips_entry=False, payload_skip=0)

    child, summary = MODULE.decrypt_static_child(wrapper_root, strategy)

    assert child == plain_child
    assert summary["entry_skip"] == 0
    assert summary["region_start"] == TEXT_OFFSET + ENTRY_OFFSET
    assert summary["code_check_ratio"] == 0


def test_entry_skip_wrapper_leaves_entry_stub_plaintext(tmp_path: Path) -> None:
    wrapper_root, strategy, plain_child = write_wrapped_game(
        tmp_path, wrapper_skips_entry=True, payload_skip=MODULE.NATIVE_ENTRY_SKIP
    )

    child, summary = MODULE.decrypt_static_child(wrapper_root, strategy)

    assert child == plain_child
    assert summary["entry_skip"] == MODULE.NATIVE_ENTRY_SKIP


def test_mismatched_entry_skip_fails_instead_of_emitting_garbage(tmp_path: Path) -> None:
    wrapper_root, strategy, _ = write_wrapped_game(tmp_path, wrapper_skips_entry=True, payload_skip=0)

    with pytest.raises(RuntimeError, match="not plausible x86"):
        MODULE.decrypt_static_child(wrapper_root, strategy)


def test_failed_static_unwrap_does_not_create_destination(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    wrapper_root, strategy, _ = write_wrapped_game(tmp_path, wrapper_skips_entry=True, payload_skip=0)
    monkeypatch.setattr(MODULE, "choose_strategy", lambda record, wrapper_root: strategy)
    record = {"root": wrapper_root.name, "binary_candidates": []}
    output_root = tmp_path / "unwrapped"

    with pytest.raises(RuntimeError, match="not plausible x86"):
        MODULE.materialize_record(record, tmp_path, output_root, False)

    assert not (output_root / wrapper_root.name).exists()


def image_with_import_thunk(code: bytearray, dll: bytes, symbol: bytes | int) -> bytearray:
    struct.pack_into("<2sI", code, 0, b"\xff\x25", IMAGE_BASE + TEXT_RVA + 0x2a0)
    code[0x240:0x2b0] = bytes(0x70)
    struct.pack_into("<IIIII", code, 0x240, TEXT_RVA + 0x280, 0, 0, TEXT_RVA + 0x270, TEXT_RVA + 0x2a0)
    code[0x270:0x270 + len(dll) + 1] = dll + b"\0"
    if isinstance(symbol, int):
        lookup = 0x80000000 | symbol
    else:
        lookup = TEXT_RVA + 0x2c0
        code[0x2c0:0x2c3 + len(symbol)] = bytes(2) + symbol + b"\0"
    for offset in (0x280, 0x2a0):
        struct.pack_into("<I", code, offset, lookup)
    image = bytearray(build_pe(code, ENTRY_OFFSET))
    # PE32 import directory (second data directory after the PE optional header fields).
    struct.pack_into("<II", image, 0x40 + 24 + 96 + 8, TEXT_RVA + 0x240, 40)
    return image


def test_vb6_entry_with_inline_data_verifies_header_and_runtime_import() -> None:
    text_address = IMAGE_BASE + TEXT_RVA
    code = bytearray(b"\xfa" * 0x1000)
    # push <VB header>; call <jmp dword ptr [ThunRTMain IAT slot]>
    struct.pack_into("<BIBi", code, ENTRY_OFFSET, 0x68, text_address + 0x200, 0xE8, -(ENTRY_OFFSET + 10))
    code[0x200:0x204] = b"VB5!"
    image = image_with_import_thunk(code, b"MSVBVM60.DLL", 100)
    start = TEXT_OFFSET + ENTRY_OFFSET
    length = len(code) - ENTRY_OFFSET
    assert MODULE.verify_native_entry_code(bytes(image), start, length) > MODULE.MAX_IMPLAUSIBLE_INSTRUCTION_RATIO
    for offset in (0x200, 0x270, 0x280, ENTRY_OFFSET + 6):
        wrong = image.copy()
        wrong[TEXT_OFFSET + offset] ^= 1
        with pytest.raises(RuntimeError, match="not plausible x86"):
            MODULE.verify_native_entry_code(bytes(wrong), start, length)


def test_msvc_seh_entry_requires_scope_callbacks_and_imported_exception_handler() -> None:
    address = IMAGE_BASE + TEXT_RVA
    code = bytearray(b"\xfa" * 0x1000)
    header = bytes.fromhex("558bec6aff68") + struct.pack("<I", address + 0x200)
    header += b"\x68" + struct.pack("<I", address) + bytes.fromhex("64a1000000005064892500000000")
    code[ENTRY_OFFSET:ENTRY_OFFSET + len(header)] = header
    struct.pack_into("<III", code, 0x200, 0xffffffff, address + 16, address + 24)
    image = image_with_import_thunk(code, b"MSVCRT.dll", b"_except_handler3")
    start = TEXT_OFFSET + ENTRY_OFFSET
    _, method = MODULE.native_entry_evidence(bytes(image), start, 512)
    assert method == "msvc_seh_entry"
    for offset in (ENTRY_OFFSET + 15, 0x200, 0x207, 0x20b, 0x270, 0x2c2):
        wrong = image.copy()
        wrong[TEXT_OFFSET + offset] ^= 0xff
        with pytest.raises(RuntimeError, match="not plausible x86"):
            MODULE.verify_native_entry_code(bytes(wrong), start, 512)


def test_startup_calls_before_inline_data_must_resolve_to_separate_functions() -> None:
    # A startup function can call a nonreturning runtime routine, then store strings in .text.
    # Four independently encoded call targets corroborate the startup path even if the suffix is data.
    text_address = IMAGE_BASE + TEXT_RVA
    entry = b"\x55\x8b\xec" + b"\x50\x58" * 6
    targets = [0, 8, 16, 24]
    def make_image(targets: list[int]) -> bytes:
        body = bytearray(entry)
        for target in targets:
            next_offset = ENTRY_OFFSET + len(body) + 5
            body.extend(b"\xe8" + struct.pack("<i", target - next_offset))
        prefix = b"\xc3" * ENTRY_OFFSET
        return build_pe(prefix + body + b"\xfa" * 1024, ENTRY_OFFSET)

    start = TEXT_OFFSET + ENTRY_OFFSET
    assert MODULE.verify_native_entry_code(make_image(targets), start, 1024) > MODULE.MAX_IMPLAUSIBLE_INSTRUCTION_RATIO
    for invalid in ([0, 0, 0, 0], [0, 8, 16, -text_address]):
        with pytest.raises(RuntimeError, match="not plausible x86"):
            MODULE.verify_native_entry_code(make_image(invalid), start, 1024)


@pytest.mark.parametrize("kind", ["aspack", "boot-code", "thinstall"])
def test_packed_startup_validates_control_transfers_and_target(kind: str) -> None:
    code = bytearray(b"\xfa" * 1024)
    if kind == "aspack":
        code[ENTRY_OFFSET:ENTRY_OFFSET + 12] = (
            b"\x68" + struct.pack("<I", IMAGE_BASE + TEXT_RVA) + bytes.fromhex("e801000000c3c3")
        )
        code[:14] = bytes.fromhex("60e803000000e9eb045d4555c3e8")
        mutations = [0, ENTRY_OFFSET + 5, ENTRY_OFFSET + 11]
    elif kind == "boot-code":
        code[ENTRY_OFFSET:ENTRY_OFFSET + 11] = bytes.fromhex("e80000000060e84f000000")
        code[ENTRY_OFFSET + 90:ENTRY_OFFSET + 95] = b"\xe8" + struct.pack("<i", -(ENTRY_OFFSET + 95))
        code[20:34] = b"HEREISBOOTCODE"
        mutations = [20, ENTRY_OFFSET + 6, ENTRY_OFFSET + 90, ENTRY_OFFSET + 94]
    else:
        entry_rva = TEXT_RVA + ENTRY_OFFSET
        code[ENTRY_OFFSET:ENTRY_OFFSET + 21] = bytes.fromhex("558becb8fe779f11bbbaed6fab50e800000000582d")
        struct.pack_into("<I", code, ENTRY_OFFSET + 21, entry_rva + 19)
        struct.pack_into("<BI", code, ENTRY_OFFSET + 45, 0xBD, entry_rva + 88)
        code[ENTRY_OFFSET + 50:ENTRY_OFFSET + 55] = bytes.fromhex("03e8817500")
        mutations = [ENTRY_OFFSET + index for index in (14, 21, 46, 54)]
    start = TEXT_OFFSET + ENTRY_OFFSET
    ratio, evidence = MODULE.native_entry_evidence(build_pe(code, ENTRY_OFFSET), start, 512)
    assert evidence == "packed_entry" and ratio > MODULE.MAX_IMPLAUSIBLE_INSTRUCTION_RATIO
    for offset in mutations:
        wrong = code.copy()
        wrong[offset] ^= 1
        with pytest.raises(RuntimeError, match="not plausible x86"):
            MODULE.verify_native_entry_code(build_pe(wrong, ENTRY_OFFSET), start, 512)


def test_reference_requires_exact_entire_image_after_entry_checks_fail() -> None:

    image = build_pe(b"\xfa" * 1024, ENTRY_OFFSET)
    start = TEXT_OFFSET + ENTRY_OFFSET
    reference = hashlib.sha256(image).hexdigest()
    ratio, method = MODULE.native_entry_evidence(image, start, 128, reference_sha256=reference)
    assert method == "reference_sha256" and ratio > MODULE.MAX_IMPLAUSIBLE_INSTRUCTION_RATIO
    # An altered byte outside the scored entry window still invalidates the checksum.
    with pytest.raises(RuntimeError, match="not plausible x86"):
        MODULE.native_entry_evidence(image[:-1] + b"\0", start, 128, reference_sha256=reference)
    with pytest.raises(RuntimeError, match="not plausible x86"):
        MODULE.verify_native_entry_code(image, start, 128)


def test_mixed_case_launcher_recovers_rwg(tmp_path: Path) -> None:
    root, strategy, plain = write_wrapped_game(tmp_path, wrapper_skips_entry=False, payload_skip=0)
    launcher = root / "game.Exe"
    strategy.wrapper_binary.rename(launcher)
    launcher.write_bytes(build_pe(x86_code(4), 0) + b"radll_Initialize\0")
    (root / "Unins000.EXE").write_bytes(b"ignored")
    (root / "FAKECD.EXE").write_bytes(b"MZ" + bytes(128))
    (root / "Data.exe").mkdir()

    [record] = MODULE.build_scan(tmp_path)["roots"]
    assert record["primary_wrapper_binary"]["name"] == "game.Exe"
    assert "non_pe_executable=FAKECD.EXE" in record["notes"]
    output = tmp_path / "output"
    result = MODULE.materialize_record(record, tmp_path, output, force=False)
    assert result["strategy"] == "static"
    assert (output / "Game/game.Exe").read_bytes() == plain
    assert (output / "Game/FAKECD.EXE").read_bytes() == (root / "FAKECD.EXE").read_bytes()
    assert not (output / "Game/game.RWG").exists()
    assert launcher.read_bytes() != plain


def test_known_missing_config_payload_requires_both_hashes_and_expected_output(tmp_path, monkeypatch):
    from dataclasses import replace

    root, strategy, plain = write_wrapped_game(tmp_path, wrapper_skips_entry=False, payload_skip=0)
    seed = MODULE.derive_seed2(strategy.config_path.read_bytes(), MODULE.parse_config(CONFIG_TEXT))
    strategy.config_path.unlink()
    strategy = replace(strategy, config_path=None)
    wrapper = hashlib.sha256(strategy.wrapper_binary.read_bytes()).hexdigest()
    child = hashlib.sha256(strategy.child_payload.read_bytes()).hexdigest()
    monkeypatch.setattr(MODULE, "CASH_COW_WRAPPER", wrapper)
    monkeypatch.setattr(MODULE, "CASH_COW_PAYLOAD", child)
    monkeypatch.setattr(MODULE, "CASH_COW_SEED", seed)
    with pytest.raises(RuntimeError, match="independent launcher"):
        MODULE.decrypt_static_child(root, strategy)
    monkeypatch.setattr(MODULE, "CASH_COW_OUTPUT", hashlib.sha256(plain).hexdigest())
    game, summary = MODULE.decrypt_static_child(root, strategy)
    assert game == plain
    assert summary["config_path"] is None and summary["config_fallback"] == "cash_cow_repack"
    with pytest.warns(UserWarning, match="CashCow.jar"):
        MODULE.prepare_executables(root, strategy)
    for path in (strategy.wrapper_binary, strategy.child_payload):
        original = path.read_bytes()
        path.write_bytes(original + b"!")
        with pytest.raises(RuntimeError, match="unexpected Cash Cow"):
            MODULE.decrypt_static_child(root, strategy)
        path.write_bytes(original)


def fixture_sdk_game(tmp_path, monkeypatch, *, backup=False):
    from reflexive import integrated

    root = tmp_path / "raw/Game"
    support = root / "ReflexiveArcade"
    support.mkdir(parents=True)
    (support / "ReflexiveArcade.dll").write_bytes(build_pe(b"\xc3", 0))
    for name in ("Application.dat", "Arcade.dat"):
        (support / name).touch()
    (root / "Report.exe").write_bytes(build_pe(b"\xc3", 0))
    # A synthetic RWX section contains the loader, names and empty SDK globals.
    base = IMAGE_BASE + TEXT_RVA
    code = bytearray(b"\xc6\x05" + struct.pack("<I", base + 0xC00) + b"\x01")
    strings = bytearray()
    for index, name in enumerate(integrated.CALLBACKS):
        code.extend(b"\x68" + struct.pack("<I", base + 0x800 + len(strings)))
        code.extend(b"\x50\xff\xd6\x85\xc0\xa3" + struct.pack("<I", base + 0xC04 + 4 * index) + b"\x75\x00")
        strings.extend(f"radll_{name}\0".encode())
    code = (code.ljust(0x800, b"\xcc") + strings).ljust(0x1000, b"\0")
    image = bytearray(build_pe(code, 0))
    struct.pack_into("<I", image, image.index(b".text\0") + 36, 0xE0000020)
    exe = root / ("Game.exe.BAK" if backup else "Game.exe")
    exe.write_bytes(image)
    if backup:
        (root / "Game.exe").write_bytes(build_pe(b"\x90\xc3", 0))
    monkeypatch.setattr(integrated, "LOADERS", {hashlib.sha256(image).hexdigest(): TEXT_RVA})
    return exe


def test_rwg_with_embedded_sdk_requires_a_known_decrypted_image(tmp_path, monkeypatch):
    from reflexive import integrated

    sdk = fixture_sdk_game(tmp_path, monkeypatch).read_bytes()[TEXT_OFFSET:]
    plain = bytearray(build_pe(sdk + x86_code(64), len(sdk)))
    struct.pack_into("<I", plain, plain.index(b".text\0") + 36, 0xE0000020)
    digest = hashlib.sha256(plain).hexdigest()
    monkeypatch.setattr(integrated, "LOADERS", {digest: TEXT_RVA})

    source = tmp_path / "wrapped"
    root, strategy, _ = write_wrapped_game(source, wrapper_skips_entry=False, payload_skip=0)
    strategy.wrapper_binary.write_bytes(build_pe(x86_code(4), 0) + b"radll_Initialize\0")
    config = encrypt_with_stream(CONFIG_TEXT, len(plain))
    strategy.config_path.write_bytes(config)
    seed = MODULE.derive_seed2(config, MODULE.parse_config(CONFIG_TEXT))
    entry = TEXT_OFFSET + len(sdk)
    encrypted = plain[:entry] + encrypt_with_stream(plain[entry:], seed)
    strategy.child_payload.write_bytes(encrypted)
    assert MODULE.decrypt_static_child(root, strategy)[0] == plain

    [record] = MODULE.build_scan(source)["roots"]
    target = tmp_path / "out"
    result = MODULE.materialize_record(record, source, target, force=False)
    assert result["strategy"] == "static"
    assert result["child_code_check_method"] == "linear_x86"
    assert result["code_check_method"] == "integrated_sdk_sha256"
    assert result["input_sha256"] == digest
    assert strategy.child_payload.read_bytes() == encrypted
    output = target / "Game/game.exe"
    prepared = output.read_bytes()
    assert prepared[TEXT_OFFSET] == 0xE8 and prepared[entry:] == plain[entry:]

    encrypted[TEXT_OFFSET + 0x700] ^= 1
    strategy.child_payload.write_bytes(encrypted)
    with pytest.raises(ValueError, match="unrecognized integrated"):
        MODULE.materialize_record(record, source, target, force=True)
    assert output.read_bytes() == prepared


@pytest.mark.parametrize("backup", [False, True])
def test_integrated_recovery_keeps_source_and_utility_and_drops_support(tmp_path, monkeypatch, backup):
    from reflexive import unwrapper_sweep

    exe = fixture_sdk_game(tmp_path, monkeypatch, backup=backup)
    source, dest = tmp_path / "raw", tmp_path / "out"
    before = {p: p.read_bytes() for p in source.rglob("*") if p.is_file()}
    probe = unwrapper_sweep.build_report(source, dest, force=False, probe_only=True)
    assert not dest.exists()
    assert probe["ok_roots"] == [{"root": "Game", "strategy": "integrated", "output_executable": "Game.exe"}]
    actual = unwrapper_sweep.build_report(source, dest, force=False, probe_only=False)
    assert actual["summary"] == probe["summary"]
    assert sorted(p.name for p in (dest / "Game").iterdir()) == ["Game.exe", "Report.exe"]
    output = (dest / "Game/Game.exe").read_bytes()
    assert len(output) == len(before[exe])
    assert output[TEXT_OFFSET] == 0xE8
    assert output[TEXT_OFFSET + 512 :] == before[exe][TEXT_OFFSET + 512 :]
    assert all(path.read_bytes() == original for path, original in before.items())


def test_changed_sdk_game_is_not_mistaken_for_utility_or_published(tmp_path, monkeypatch):
    exe = fixture_sdk_game(tmp_path, monkeypatch)
    source, dest = tmp_path / "raw", tmp_path / "out"
    [record] = MODULE.build_scan(source)["roots"]
    (dest / "Game").mkdir(parents=True)
    previous = dest / "Game/Game.exe"
    previous.write_bytes(b"previous")
    exe.write_bytes(exe.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="unrecognized integrated"):
        MODULE.materialize_record(record, source, dest, force=True)
    [rescanned] = MODULE.build_scan(source)["roots"]
    assert MODULE.materialize_record(rescanned, source, dest, force=True)["status"] == "unsupported"
    assert previous.read_bytes() == b"previous"


def test_packaged_archive_hashes_require_exact_match_and_respect_explicit_reference(monkeypatch):

    image = build_pe(b"\xfa" * 1024, ENTRY_OFFSET)
    monkeypatch.setattr(MODULE, "ARCHIVE_EXECUTABLE_HASHES", {hashlib.sha256(image).hexdigest()})
    start = TEXT_OFFSET + ENTRY_OFFSET
    assert MODULE.native_entry_evidence(image, start, 128)[1] == "archive_sha256"
    with pytest.raises(RuntimeError, match="not plausible x86"):
        MODULE.native_entry_evidence(image + b"!", start, 128)
    with pytest.raises(RuntimeError, match="not plausible x86"):
        MODULE.native_entry_evidence(image, start, 128, reference_sha256="0" * 64)


def test_integrated_game_takes_priority_over_support_and_configuration_tools(tmp_path, monkeypatch):
    from reflexive import integrated_wrappers

    game = fixture_sdk_game(tmp_path, monkeypatch)
    helper = game.parent / "ReflexiveArcade.exe"
    helper.write_bytes(build_pe(b"\xc3", 0) + b"radll_Initialize\0")
    source = tmp_path / "raw"
    [record] = MODULE.build_scan(source)["roots"]
    assert record["primary_wrapper_binary"]["role"] == "support_exe"
    assert integrated_wrappers.structural_candidate(record, game.parent) == (True, [])
    summary = MODULE.materialize_record(record, source, tmp_path / "out", False)
    assert summary["strategy"] == "integrated"
    assert Path(summary["output_executable"]).name == "Game.exe"
    assert not (tmp_path / "out/Game/ReflexiveArcade.exe").exists()
    game.write_bytes(game.read_bytes() + b"changed")
    [record] = MODULE.build_scan(source)["roots"]
    assert MODULE.choose_strategy(record, game.parent).kind == "unsupported"


def test_two_game_chooser_requires_and_prepares_both_variants(tmp_path, monkeypatch):
    from reflexive import integrated

    game = fixture_sdk_game(tmp_path, monkeypatch)
    chooser = game.parent / "Chooser.exe"
    chooser.write_bytes(build_pe(b"\xc3", 0) + b"ixsr1.exe\0ixsr2.exe\0")
    first = game.rename(game.parent / "ixsr1.exe")
    second = game.parent / "ixsr2.exe"
    second.write_bytes(first.read_bytes() + b"variant")
    hashes = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in (first, second)}
    monkeypatch.setattr(integrated, "RECHARGE_LAUNCHER", hashlib.sha256(chooser.read_bytes()).hexdigest())
    monkeypatch.setattr(integrated, "RECHARGE_GAMES", hashes)
    monkeypatch.setattr(integrated, "LOADERS", {digest: TEXT_RVA for digest in hashes.values()})
    source, dest = tmp_path / "raw", tmp_path / "out"
    [record] = MODULE.build_scan(source)["roots"]
    summary = MODULE.materialize_record(record, source, dest, False)
    assert summary["strategy"] == "integrated"
    assert Path(summary["output_executable"]).read_bytes() == chooser.read_bytes()
    assert summary["game_binaries"] == [first.name, second.name]
    for path in (first, second):
        assert (dest / "Game" / path.name).read_bytes()[TEXT_OFFSET] == 0xE8
        assert hashlib.sha256(path.read_bytes()).hexdigest() == hashes[path.name]
    second.write_bytes(second.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="unrecognized integrated"):
        MODULE.materialize_record(record, source, dest, force=True)
    assert (dest / "Game" / second.name).read_bytes()[TEXT_OFFSET] == 0xE8
    second.unlink()
    [record] = MODULE.build_scan(source)["roots"]
    assert MODULE.choose_strategy(record, first.parent).kind == "unsupported"
    first.unlink()
    [record] = MODULE.build_scan(source)["roots"]
    assert MODULE.choose_strategy(record, first.parent).kind == "unsupported"


def test_invalid_sdk_slot_prevents_publication(tmp_path, monkeypatch):
    from reflexive import integrated

    game = fixture_sdk_game(tmp_path, monkeypatch)
    data = bytearray(game.read_bytes())
    struct.pack_into("<I", data, TEXT_OFFSET + 2, IMAGE_BASE + 0x900000)
    game.write_bytes(data)
    monkeypatch.setattr(integrated, "LOADERS", {hashlib.sha256(data).hexdigest(): TEXT_RVA})
    with pytest.raises(ValueError, match="outside writable data"):
        integrated.prepare(game)


def test_sweep_single_root_refuses_overlapping_output(tmp_path, monkeypatch):
    from reflexive import unwrapper_sweep

    game = fixture_sdk_game(tmp_path, monkeypatch)
    original = game.read_bytes()
    with pytest.raises(ValueError, match="separate"):
        unwrapper_sweep.build_report(game.parent, game.parent, force=True, probe_only=False)
    assert game.read_bytes() == original
    report = unwrapper_sweep.build_report(game.parent, tmp_path / "out", force=False, probe_only=False)
    assert report["summary"]["ok_count"] == 1
    assert (tmp_path / "out/Game.exe").is_file()


def test_selected_parent_recovers_nested_root_and_sibling_assets_only(tmp_path):
    source = tmp_path / "source"
    game = source / "Game"
    root, strategy, plain = write_wrapped_game(game, wrapper_skips_entry=False, payload_skip=0)
    strategy.wrapper_binary.write_bytes(build_pe(x86_code(4), 0) + b"radll_Initialize\0")
    root.rename(game / "bin")
    (game / "data").mkdir()
    (game / "data/level").write_bytes(b"level")
    (source / "Unrelated").mkdir()
    (source / "Unrelated/file").write_bytes(b"other")
    out = tmp_path / "out"
    assert MODULE.main(["--extracted-root", str(source), "--output-root", str(out), "Game"]) == 0
    assert (out / "Game/bin/game.exe").read_bytes() == plain
    assert (out / "Game/data/level").read_bytes() == b"level"
    assert not (out / "Unrelated").exists()
    assert not (out / "Game/bin/ReflexiveArcade").exists()


def test_forced_nested_selection_preserves_the_recovered_outer_game(tmp_path):
    source = tmp_path / "source"
    outer, outer_strategy, plain = write_wrapped_game(source, wrapper_skips_entry=False, payload_skip=0)
    inner, inner_strategy, _ = write_wrapped_game(outer / "Data", wrapper_skips_entry=False, payload_skip=0)
    for strategy in (outer_strategy, inner_strategy):
        strategy.wrapper_binary.write_bytes(build_pe(x86_code(4), 0) + b"radll_Initialize\0")
    out = tmp_path / "out"
    args = ["--extracted-root", str(source), "--output-root", str(out)]
    assert MODULE.main([*args, "Game"]) == 0
    (out / "Game/save.dat").write_bytes(b"saved")
    (out / "Game/Data/Game/game.exe").unlink()
    assert MODULE.main([*args, "--force", str(inner)]) == 0
    assert (out / "Game/Data/Game/game.exe").read_bytes() == plain
    assert (out / "Game/game.exe").read_bytes() == plain
    assert (out / "Game/save.dat").read_bytes() == b"saved"
    assert not (out / "Game/game.RWG").exists()


@pytest.mark.parametrize("name", ["RAW_001.exe", "RAW_001.dat", "game.RWG"])
def test_inspect_locates_child_and_decodes_config_without_writing(tmp_path, capsys, name):
    import json
    from reflexive.cli import main

    root, strategy, _ = write_wrapped_game(tmp_path, wrapper_skips_entry=False, payload_skip=0)
    strategy.wrapper_binary.write_bytes(build_pe(x86_code(4), 0) + b"radll_Initialize\0")
    strategy.child_payload.rename(root / name)
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert main(["inspect", str(root)]) == 0
    [report] = json.loads(capsys.readouterr().out)
    assert report["child_payload"] == str(root / name)
    assert report["config_path"] == str(strategy.config_path)
    assert report["config"] == MODULE.parse_config(CONFIG_TEXT)
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before


def test_inspect_requires_original_tree(tmp_path, capsys):
    from reflexive.cli import main

    assert main(["inspect", str(tmp_path)]) == 2
    assert "no wrapper found" in capsys.readouterr().err
