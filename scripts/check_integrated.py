"""Exercise installed SDK loaders and callbacks, without running game entry points.

uv run --with unicorn python scripts/check_integrated.py --pair EXTRACTED_ROOT OUTPUT_ROOT
Repeat --pair for multiple collections. Pass --expect N to verify a known subset.
"""

import argparse
import hashlib
import re
import struct
from pathlib import Path

import pefile
from unicorn import UC_ARCH_X86, UC_MODE_32, Uc
from unicorn.x86_const import (
    UC_X86_REG_EAX,
    UC_X86_REG_EBP,
    UC_X86_REG_EBX,
    UC_X86_REG_EDI,
    UC_X86_REG_EIP,
    UC_X86_REG_ESI,
    UC_X86_REG_ESP,
)

from reflexive import integrated, unwrap, wrapper_versions

STACK = 0x70000000
RETURN = STACK + 0x1000
BUFFER = STACK + 0x2000
SAVED = (UC_X86_REG_EBX, UC_X86_REG_EBP, UC_X86_REG_EDI, UC_X86_REG_ESI)


def call(cpu, addr, *args):
    sp = STACK + 0x800
    cpu.mem_write(sp, struct.pack(f"<{1 + len(args)}I", RETURN, *args))
    cpu.reg_write(UC_X86_REG_ESP, sp)
    for index, reg in enumerate(SAVED):
        cpu.reg_write(reg, 0x12340000 + index)
    cpu.emu_start(addr, RETURN, count=200)
    assert cpu.reg_read(UC_X86_REG_EIP) == RETURN
    assert cpu.reg_read(UC_X86_REG_ESP) == sp + 4
    for index, reg in enumerate(SAVED):
        assert cpu.reg_read(reg) == 0x12340000 + index
    return cpu.reg_read(UC_X86_REG_EAX)


def purchase_entry(image, base, flag, slot):
    """Find the game's original SDK query, including its initialization check."""
    address = struct.pack("<I", base + slot)
    # Unoptimized MSVC builds call the slot and run a checked epilogue.
    if b"\xff\x15" + address in image:
        branch = image.index(b"\xff\x15" + address)
        start = image.rfind(b"\x55\x8b\xec", branch - 100, branch)
        assert start >= 0
        return start
    # Optimized builds tail-call the slot after an inlined or shared guard.
    branch = image.index(b"\xff\x25" + address)
    guard = b"\xa0" + struct.pack("<I", base + flag) + b"\x84\xc0\x75"
    start = image.rfind(guard, branch - 80, branch)
    if start >= 0:
        return start
    match = re.search(
        rb"\xe8....(?:\xa0....\x84\xc0|\x80\x3d....\x00)\x74\x03\x32\xc0\xc3",
        image[branch - 80 : branch],
        re.DOTALL,
    )
    assert match is not None
    return branch - 80 + match.start()


def exercise(image, base, loader, flag, slots):
    cpu = Uc(UC_ARCH_X86, UC_MODE_32)
    cpu.mem_map(base, (len(image) + 4095) & ~4095)
    cpu.mem_write(base, image)
    cpu.mem_map(STACK, 0x3000)
    cpu.mem_write(base + flag, b"\0")
    for slot in slots.values():
        cpu.mem_write(base + slot, b"\xcc" * 4)
    assert call(cpu, base + loader, 0, 0, 0, 0, 0) == 0
    assert cpu.mem_read(base + flag, 1) == b"\x01"
    query = purchase_entry(image, base, flag, slots["HasTheProductBeenPurchased"])
    assert call(cpu, base + query) & 0xFF == 1
    for name, slot in slots.items():
        target = int.from_bytes(cpu.mem_read(base + slot, 4), "little")
        assert base + loader <= target < base + loader + 512
        cpu.mem_write(BUFFER, b"\xff" * 16)
        result = call(cpu, target, BUFFER, 0x40480000, 0, 0, 0, 0)
        if name in {"HasTheProductBeenPurchased", "IsTheMenuSessionComplete"}:
            assert result == 1
        elif name == "GetUpdateRect":
            assert result == BUFFER and cpu.mem_read(BUFFER, 16) == bytes(16)
        elif name in {"GetValueAsString", "GetValueAsInt"}:
            assert result == 0x40480000
        elif name == "GetValueAsFloat":
            # fstp dword ptr [BUFFER] checks the ABI's x87 return register.
            cpu.mem_write(RETURN, b"\xd9\x1d" + struct.pack("<I", BUFFER))
            cpu.emu_start(RETURN, RETURN + 6, count=1)
            assert struct.unpack("<f", cpu.mem_read(BUFFER, 4)) == (3.125,)
        elif name == "GetDLLVersionAsInt":
            assert result == 5
        elif name == "GetDLLVersionAsString":
            assert cpu.mem_read(result, 2) == b"5\0"
        elif name == "GetLastErrorInformation":
            assert cpu.mem_read(result, 1) == b"\0"
        else:
            assert result == 0


def check(source: Path, output: Path):
    seen = set()
    for path in sorted(source.rglob("*")):
        if not path.name.casefold().endswith((".exe", ".exe.bak", ".rwg")) or not path.is_file():
            continue
        data = path.read_bytes()
        if path.suffix.casefold() == ".rwg":
            # The two SDK-bearing RWGs keep their binding names in plaintext.
            if not integrated.has_sdk_imports(data):
                continue
            record = wrapper_versions.build_record(path.parent, source)
            strategy = unwrap.choose_strategy(record, path.parent)
            assert strategy.kind == "static" and strategy.child_payload == path
            data, _ = unwrap.decrypt_static_child(path.parent, strategy)
            assert hashlib.sha256(data).hexdigest() in integrated.WRAPPED_LOADERS
            dest = output / path.parent.relative_to(source) / strategy.output_executable_name
        else:
            dest = output / path.relative_to(source).with_name(unwrap.static_output_name(path))
        digest = hashlib.sha256(data).hexdigest()
        if digest not in integrated.LOADERS:
            continue
        loader = integrated.LOADERS[digest]
        assert not (dest.parent / "ReflexiveArcade").exists()
        with pefile.PE(data=data, fast_load=True) as original:
            flag, slots = integrated.bindings(original, data, loader)
            base = original.OPTIONAL_HEADER.ImageBase
            start = original.get_offset_from_rva(loader)
            end = start + len(integrated.offline_loader(loader, flag, slots))
            relocs = original.OPTIONAL_HEADER.DATA_DIRECTORY[5]
            prepared = dest.read_bytes()
            assert len(data) == len(prepared) and data[:start] == prepared[:start]
            if relocs.Size:
                rstart = original.get_offset_from_rva(relocs.VirtualAddress)
                assert data[end:rstart] == prepared[end:rstart]
                assert data[rstart + relocs.Size :] == prepared[rstart + relocs.Size :]
            else:
                assert data[end:] == prepared[end:]
        with pefile.PE(str(dest), fast_load=True) as game:
            size = game.OPTIONAL_HEADER.SizeOfImage
            exercise(game.get_memory_mapped_image().ljust(size, b"\0"), base, loader, flag, slots)
            if game.OPTIONAL_HEADER.DATA_DIRECTORY[5].Size:
                game.parse_data_directories(directories=[5])
                moved = base + 0x10000000
                image = game.get_memory_mapped_image(ImageBase=moved)
                exercise(image.ljust(size, b"\0"), moved, loader, flag, slots)
        print(f"OK {dest.name} ({len(slots)} bindings)")
        seen.add(digest)
    return seen


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("checks require Python assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair", type=Path, nargs=2, action="append", required=True, metavar=("SOURCE", "OUTPUT"))
    parser.add_argument(
        "--expect", type=int, default=len(integrated.LOADERS), help="expected number of distinct integrated builds"
    )
    args = parser.parse_args()
    seen = set()
    for source, output in args.pair:
        verified = check(source.resolve(), output.resolve())
        print(f"Checked {len(verified)} distinct builds from {source}")
        seen.update(verified)
    if len(seen) != args.expect:
        raise SystemExit(f"Expected {args.expect} distinct integrated builds, verified {len(seen)}")
    print(f"Verified {len(seen)} distinct integrated builds")
