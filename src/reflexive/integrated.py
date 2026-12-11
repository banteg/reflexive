"""Bind the Reflexive SDK in known PE32 games to a local, offline implementation.

Most of these games have no inner executable. Two have an SDK inside
the encrypted child itself. Replace just the SDK's DLL loader in the
output copy. The game's own SDK front end still checks initialization
and calls through its original function pointer slots.
"""

from __future__ import annotations

import hashlib
import re
import struct
from pathlib import Path

import pefile

# ReCharge.exe is a chooser. Both game variants must be present together.
RECHARGE_LAUNCHER = "e7cc8908fccf1f76d7ac01e4bf292b2bbec0a77e8999ec36cf95685f201035cc"
VOID_WAR_LAUNCHER = "a2a82ef6554f98a6f5aaedfc4eeb8162aff0ef6d166073df84a31b1fe0eaa873"
RECHARGE_GAMES = {
    "ixsr1.exe": "5859f70ecc584c9f08cdac52d5f88c0af57d804a3bc5872bc9662717a11e7ea5",
    "ixsr2.exe": "9d8a8df5c5a53bd8052280abec8ae20a13e7ecd1bb628dadce925bf2af048c1f",
}

# These hashes refer to decrypted RWG children, before SDK preparation.
WRAPPED_LOADERS = {
    "d23788ee83489bd9c45af134d5e474afc0b3bafcce10136b70f7377651e9e644": 0x13B8C0,  # bbb.exe
    "0d58986535999c3fab21507034a3973210c0a11770a87ca512095fc5839d983e": 0xB2D08,  # Plummit.exe
}

# Whole input executable SHA-256 -> SDK loader RVA. Never select by game name,
# DLL hash, or presence of SDK strings alone. Several games include utilities.
LOADERS = {
    **WRAPPED_LOADERS,
    "cc1caa8eb3bac3006a8dea1227073b7bb50759c26dc59cd5657a0866090408d7": 0x4E960,  # AlienSky.exe
    "8307f59e14a8ffc4cdfa949ae62997b65511308de836ca0d010c8a4453564c5a": 0x4CCF0,  # around.exe
    "282755c47a4960b1b92ac420156474e89b26b931df1ca9599b0d0c936da7ee7e": 0x3E490,  # Atomaders.exe
    "74956a45747c7d2329551125c2969d4f66202e48322ec511fe1c2fc8d739af26": 0x2F630,  # Bug3D.exe
    "0c4577def22cc8b6b1c2a97daedc67c253f26898d637b401f3ec5e5e0f5be2af": 0xF7C0,  # Colony.exe
    "6ab4788b8bb14f48190ef62a37618fd107ebe8c1384a87139cc82a13b57bb2a7": 0x22A80,  # CrazyComputers.exe
    "6ed5924e1390b21285df2c94c59d2a3769720f205a565d2dc55df161294e0c7e": 0x14C20,  # docker.exe
    "2dd89f58d971035dc83c1a6397b7c0918aa95c536c23e12525a914f18baa649c": 0x92A20,  # digger.exe
    "9b171ad587263732713e725071a223ced22639915357d18935e5e445048f9775": 0x13ED0,  # FiveCardFrenzy.exe
    "d3b88fe044112c714e0e29209e928219de5676fa8ecd82e8e6d0a30fa65f660f": 0x26AD0,  # FlipWords.exe
    "c5695a5854f20104fc0ff7a5285629a246c7642e1357231d6c32b08067d2b8c0": 0x20AE,  # GDITestApp.exe
    "d7a94986b8f6e211ff185c24375ce96396f67682c3401fdb40148695685d920e": 0x119140,  # GDN_Client.exe
    "c6439a35f47e23091b3a53aba8ea787a35583ebc6aebce4b61ae35d2c6701b33": 0x37E50,  # HolidayExpress.exe
    "7bdf8eac2a0b9e7b3b913e33ee978aadb9bf965e8e37acb62923ab1d5725c7df": 0x8B50,  # ice_breaker.exe
    "b7a743cb2c0186fcf50f26ab76cc90de4826a34a44e34b35b3a2f21ccc0ea231": 0x2CB80,  # library.exe
    "2582dcea91e082785f030d26afb972a35b3c0f5b3307bec3e931d238ba905b49": 0xF9E64,  # LiveBilliards.exe
    "4d6ca6c33b4bf800ef4c6e6cba4a4c999b5809ab14f2bdf6896728ad46f702ee": 0x11F50,  # LuckyStreakPoker.exe
    "d3d6cec2c45f262fb71dbb9502b098fc3e53ac48a506ec76c696771430943548": 0x35AB0,  # manna.exe
    "ce88ece908aeb575912464ca7cecaa9b05ae2c626f54d06e859250c58c5fd00c": 0xAF530,  # maxgammon.exe
    "fece044609b306352d0c4a8b667655b5fa0f8b16f785c63981dfdab246eeb2c5": 0xD4920,  # orbz.exe
    "9b9b2e086861cd8b816c1cb8c4a14b2b86384fc9e7d1970a508fff829e850ba9": 0x1E80,  # PacQuest.exe
    "ea690218198a6c6f887a07693e02a91ba5b42b4dfa26db9b2b02c97757814206": 0x83B31,  # SeaWar.exe
    RECHARGE_GAMES["ixsr1.exe"]: 0x28790,
    RECHARGE_GAMES["ixsr2.exe"]: 0x28760,
    "7bc635817c6452899e666ad1fdab7c4bed967820562fc010bdf35c37cec6d767": 0x37EF0,  # chamber.exe
    "153a481a2b3196cd36d20357e1d432e3ad689f139cab1f6d20a8ca29f5f17764": 0xD9700,  # Snowy.exe
    "887f856e71a9cd404da19dd08611291a9e9a3c5c634306eb965edadac88e22fc": 0x85910,  # solitaire2.exe
    "aac553bd68ee13d07f30b4cc423f68b24a308a3ff05fe91d3f5da5989f068664": 0x110C20,  # Swarm.exe
    "81861a327e5b55278aa958881ea856c8e10576e6101a54e0213c633f74cd8fe2": 0x18050,  # BallGame.exe
    "1267518adb23f0162f916537ae1764d83cb05c77537190fb0287467828d1104b": 0x294C0,  # jericho.exe
    "1174a504773270b1a9c7337d196e6058e5b549fa2098314129b71d63d467c187": 0x99AB0,  # ThinkTanks.exe
    "056dc122707675b586ed4161efd91f94c40ce19db2369b15016cf429b90b21c0": 0x1BF00,  # triptych.exe
    "b943cccd7dc8cccae56aa9bf35e969fb10841ccb2e42e77feff041138015f25f": 0x2B6C0,  # TriviaMachine.exe
    "57aa018e9da8948170d60ddf3ba0fb844e7319e96fdbf9bc8318baa7618977f1": 0x4E7E0,  # TurtleBay.exe
    "56c478a3fe0ffa318321bfa88a4e96ca312b9ba8a0700f5e1a1694fc33f57b57": 0x84DD0,  # voidwar.exe
    "86ee92c130d48a6ca1eb2efaf0bcb03fa50157ef0f5dd606e0f09596ca183de0": 0x7B030,  # www.exe
    # Additional builds from the Archive.org repack.
    "32e5a353fefb16a8847a6ad1468c009cc49e60459342c4f908a385df7754572d": 0xA75E0,  # BudRedhead.exe
    "530954df24310f3e8c75d02ff3e05ff28715794771e613c7aeef1dcd8e76a477": 0x25790,  # DigbysDonuts.exe
    "b079e6c8310afb73ce82c1a9557daf5bf8104ece2ec82eadcf6f77618a53d3e2": 0x21810,  # FiveCardDeluxe.exe
    "0ed0893c690c30820ce0e2243607a95535f4373f149c3fd2823a7f08ce640348": 0x63B30,  # MagicBall.exe
    "19a60bf7bc3488bceac81e815a45d6609e9d066391a3ede5fed9eb4de82aa1a6": 0x36430,  # PuzzleExpress.exe
    "8ac892f4feb8c279c2a5d654f4c7f6716fcce25f7475eb906cd9f5b895fe4030": 0x187C70,  # Ricochet.exe
    "330b417267b4ff509f416373d4fe02e722efbb9532890ab68b42cba37e391362": 0x2B1C0,  # Sportball.exe
}

# The SDK uses cdecl. GetValueAs* takes (key, default). The menu has no
# work to do, no dirty rectangles, and no pending update or input event.
ZERO = bytes.fromhex("31 c0 c3")  # xor eax, eax / ret
ONE = bytes.fromhex("31 c0 40 c3")
DEFAULT = bytes.fromhex("8b 44 24 08 c3")  # mov eax, [esp+8] / ret
CALLBACKS = {
    "Initialize": ZERO,
    "ShutDown": ZERO,
    "HasTheProductBeenPurchased": ONE,
    "EnterMenuSession": ZERO,
    "IsTheMenuSessionComplete": ONE,
    "DrawNextFrameIntoBuffer": ZERO,
    "GetNumberOfRectsToUpdate": ZERO,
    # RECT returned through a hidden buffer pointer in the first argument.
    "GetUpdateRect": bytes.fromhex("8b 44 24 04 31 c9 89 08 89 48 04 89 48 08 89 48 0c c3"),
    "HandleWindowsMessage": ZERO,
    "SetPalette": ZERO,
    "GetValueAsString": DEFAULT,
    "GetValueAsInt": DEFAULT,
    "GetValueAsFloat": bytes.fromhex("d9 44 24 08 c3"),  # fld dword [esp+8] / ret
    "IsASystemUpdateRequired": ZERO,
    "GetLastErrorInformation": bytes.fromhex("e8 01 00 00 00 00 58 c3"),  # return ""
    "GetDLLVersionAsString": bytes.fromhex("e8 02 00 00 00 35 00 58 c3"),  # return "5"
    "GetDLLVersionAsInt": bytes.fromhex("6a 05 58 c3"),
    "EnableWindowsMouseCursor": ZERO,  # GDI Test App only
}


def bindings(pe: pefile.PE, data: bytes, loader: int) -> tuple[int, dict[str, int]]:
    """Read the original initialized flag and GetProcAddress destinations as RVAs."""
    base = pe.OPTIONAL_HEADER.ImageBase
    code = pe.get_data(loader, 0x700)
    flag = re.search(rb"\xc6\x05(....)\x01", code[:40], re.DOTALL)
    if not flag:
        raise ValueError("missing SDK initialization flag")
    initialized = int.from_bytes(flag[1], "little") - base
    slots = {}
    for match in re.finditer(rb"radll_(\w+)\0", data):
        name = match[1].decode("ascii")
        address = base + pe.get_rva_from_offset(match.start())
        # push name / ... call GetProcAddress ... / mov [slot], eax
        push = b"\x68" + struct.pack("<I", address)
        if name not in CALLBACKS or name in slots or code.count(push) != 1:
            raise ValueError(f"unexpected SDK binding for {name}")
        pos = code.index(push) + len(push)
        store = re.search(rb"\xa3(....)(?:\x75|\x83\x3d)", code[pos : pos + 34], re.DOTALL)
        if not store:
            raise ValueError(f"missing SDK destination for {name}")
        slots[name] = int.from_bytes(store[1], "little") - base
    missing = CALLBACKS.keys() - slots.keys() - {"EnableWindowsMouseCursor"}
    state_bytes = {rva + offset for rva in slots.values() for offset in range(4)}
    if missing or len(state_bytes) != len(slots) * 4 or initialized in state_bytes:
        raise ValueError("incomplete or aliased SDK bindings")
    for rva in state_bytes | {initialized}:
        section = pe.get_section_by_rva(rva)
        if not section or not section.IMAGE_SCN_MEM_WRITE:
            raise ValueError("SDK state outside writable data")
    return initialized, slots


def offline_loader(loader: int, initialized: int, slots: dict[str, int]) -> bytes:
    # Position independent, including when Windows rebases Orbz. Only EAX and
    # EDX are clobbered. CALL over the callbacks leaves their base on the stack.
    functions = bytearray()
    offsets = {}
    for name in slots:
        body = CALLBACKS[name]
        if body not in offsets:
            offsets[body] = len(functions)
            functions.extend(body)
    anchor = loader + 5
    code = bytearray(b"\xe8" + struct.pack("<i", len(functions)) + functions + b"\x5a")  # pop edx
    for name, slot in slots.items():
        code.extend(b"\x8d\x42" + struct.pack("<b", offsets[CALLBACKS[name]]))  # lea eax, [edx+offset]
        code.extend(b"\x89\x82" + struct.pack("<i", slot - anchor))  # mov [edx+slot], eax
    code.extend(b"\xc6\x82" + struct.pack("<i", initialized - anchor) + b"\x01")
    code.extend(ZERO)  # success
    return bytes(code)


def has_sdk_imports(data: bytes) -> bool:
    """Flag a possible second SDK layer for validation, never authorize a patch."""
    return b"radll_Initialize\0" in data and b"radll_HasTheProductBeenPurchased\0" in data


def prepare(executable: Path) -> tuple[bytes, dict]:
    return prepare_image(executable.read_bytes())


def prepare_image(data: bytes) -> tuple[bytes, dict]:
    digest = hashlib.sha256(data).hexdigest()
    if digest not in LOADERS:
        raise ValueError(f"unrecognized integrated game executable: {digest}")
    loader = LOADERS[digest]
    with pefile.PE(data=data, fast_load=True) as pe:
        if pe.FILE_HEADER.Machine != pefile.MACHINE_TYPE["IMAGE_FILE_MACHINE_I386"]:
            raise ValueError("expected an x86 SDK loader")
        initialized, slots = bindings(pe, data, loader)
        replacement = offline_loader(loader, initialized, slots)
        section = pe.get_section_by_rva(loader)
        if (
            not section
            or not section.IMAGE_SCN_MEM_EXECUTE
            or len(replacement) > 0x200
            or len(pe.get_data(loader, len(replacement))) != len(replacement)
        ):
            raise ValueError("unexpected SDK loader extent")
        output = bytearray(data)
        start = pe.get_offset_from_rva(loader)
        output[start : start + len(replacement)] = replacement

        # Retire only fixups for instructions we replaced. Leave the relocation
        # blocks and all other addresses intact (IMAGE_REL_BASED_ABSOLUTE = 0).
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_BASERELOC"]])
        for block in getattr(pe, "DIRECTORY_ENTRY_BASERELOC", ()):
            for entry in block.entries:
                if entry.type == 0 or not loader <= entry.rva < loader + len(replacement):
                    continue
                if entry.type != pefile.RELOCATION_TYPE["IMAGE_REL_BASED_HIGHLOW"]:
                    raise ValueError("unexpected SDK loader relocation")
                struct.pack_into("<H", output, entry.struct.get_file_offset(), 0)
    return bytes(output), {
        "code_check_method": "integrated_sdk_sha256",
        "input_sha256": digest,
        "loader_rva": loader,
        "sdk_bindings": len(slots),
    }
