# Keygen fallback

[keygen.py](../../src/reflexive/keygen.py) is a pure-Python fallback for the unpacked `listkg` v3.22 `E`-type Reflexive keygen.

## Legacy numeric product IDs

The "Already Paid" screen reported for Varmintz Deluxe displays `3186-1100-5068-2039-9784-1`. The mirror's `VarmintzSetup.exe` contains the matching form in `ReflexiveArcade/Arcade.dat`. Its October 2004 `ReflexiveArcade.dll` has SHA-256 `839ec073f85eede6c7c54fb76cd219b059cf901762976bc8519cac1128fea669`. Turtle Bay ships the identical DLL in the archive corpus. The similarly named `VarmintzDeluxeSetup.exe` contains a later revision B DLL. [Issue #4](https://github.com/banteg/reflexive/issues/4) · [Archive wrapper versions](../generated/archive/wrapper_versions.json) · [RuTracker DLL inventory](../generated/rutracker/key_inventory.json)

In the 2004 DLL, the product-ID builder at RVA `0x161ec` starts with a literal `3`. The game and channel IDs use the digits `1` through `9` for base-nine values zero through eight. Zero separates those fields, the machine groups, and a final optional field. The launcher appends a two-digit CRC32 remainder modulo 100, then adds adjacent digits modulo ten from right to left, leaving the first and last digits intact. The display inserts a hyphen every four digits.

`reflexive keygen --identify` reverses the digit transformation and verifies the checksum before looking up the game. The example above decodes to game `175` (Varmintz Deluxe), channel `0`. Independent examples from Ru.Board posts 1091–1092 on March 23, 2007 decode to `417` (Navigatris) and `196` (Big Kahuna Reef). Numeric registration-code generation is unsupported. [Ru.Board source record](../provenance/ruboard.md)

Running `VarmintzSetup.exe`'s extracted launcher in a fresh Wine prefix provided a second check. Its “Already Paid” screen displayed `3079-4776-6401-8453-5563-00` under the title “Varmintz.” The product ID passed the checksum and decoded to game `2067`, channel `0`. The launcher independently created the `HKLM\Software\Wow6432Node\ReflexiveArcade\2067` registry key. This identifies a second catalog entry using the same numeric format. Registration acceptance remains unverified.

## Super Collapse 3 product IDs

The Super Collapse 3 installer in the download manifest contains a DLL with SHA-256 `393ec51c4a5899aeb9d8886ff3f4abd5172d0d86ba81d9610762d9931fb48647`. With game ID 568, channel 0 and a test machine group of 1234, its product-ID generator produced `EACL-T9KW-HY07`. Its decoder accepted that ID and rejected the A-type ID in issue #9. The purchase page and product-code popup both display the same `ProductIDDisplay` field. [Issue #9](https://github.com/banteg/reflexive/issues/9)

The September 2006 Maximum PC cover disc contains `/assets/data/SuperCollapse3Setup.exe` (14,841,462 bytes, SHA-256 `398eee4d6ff01ac53fe58751a540b22d4f43e525fc4d2156c876787f887db6cb`). The separately archived installer is byte-identical. Its outer `settings.txt` records `APPLICATION_ID=568`, `CHANNEL_ID=21795` and `CHANNEL_NAME=MaximumPC Sep06`. The embedded `ReflexiveArcade.dll` has SHA-256 `e36aaffcd48658d7b83d14bdcdf9f87359623e54beab1b565044279bbb084824` and reports `Reflexive Arcade DLL Version 2.0 Build 4`. [Original cover disc](https://archive.org/details/cdrom-maximum-cd-2006-09) · [Standalone installer](https://archive.org/details/SuperCollapse3Setup_exe)

In Binary Ninja, the product-ID builder initializes its output with the literal `A` at RVA `0x16b02`. Under Wine, the DLL's exported `unittest_DegenerateProductID` accepted the reported `A132-0063-4366-1720-0805-9` and returned game 568, channel 21795 and one machine group. Passing those fields back to `unittest_GenerateProductID` reproduced `A13200634366172008059`. Changing the final digit to `8` made the decoder reject it. With a synthetic machine group of 1234, the same DLL produced the independent product ID `A68755189811929774`.

The CLI identifies these A-type product IDs and verifies their checksum. The Maximum PC DLL also exports `unittest_ValidateUnlockCode` and rejected an invalid candidate. Issue #9 supplies only the displayed product ID, so acceptance of an issued unlock code remains unverified. The CLI has no A-type unlock-code generator. Five other A-prefixed product IDs in the Ru.Board archive pass the same checksum, including a Magic Match ID for game 465 on channel 4381. [Issue #9](https://github.com/banteg/reflexive/issues/9) · [Ru.Board source record](../provenance/ruboard.md)

## Recovery checks

The two Varmintz releases have different wrapper configurations. `reflexive inspect` reads application ID 2067 from `RAW_002.dat` in Varmintz and 175 from `ReflexiveArcade/RAW_002.wdt` in Varmintz Deluxe. Both installers use `Varmintz.RWG`. Running `extract --unwrap` on each produced the same `Varmintz.exe` with SHA-256 `59ce275604a01ce762de4759172de73df7f931fe7541fffc45c9dcebddc8464d`.

The Maximum PC installer above yielded `SuperCollapseIII.exe` with SHA-256 `baf19c4a9bc62caaed4aa1caea8a4a6b9178a8ba5031373ed4bc36cc4391feb9`, matching the [pinned release](../generated/rutracker/executable_recovery.csv). These checks establish executable identity only. They do not test gameplay or registration.

## E-type product codes

The E-type implementation follows the key path recovered from [listkg.unpacked.exe](../../artifacts/rutracker/_Crack/listkg_1421_by_russiankid/listkg.unpacked.exe):

- normalize typed product codes by stripping ` ,.'" - /`
- require an `E`-type prefix
- ignore the second character and the final two characters
- base32-decode the remaining payload with the Reflexive alphabet `ABCDEFGHIJKLMNOPQRSTUVWXYZ345679`
- recover the game id and registration groups from the decoded decimal string
- build the registration code with the same CRC32-based formatting used by the keygen
- generate the unlock code with the per-game modulus/exponent data from the checked-in recovered [list.txt](../generated/rutracker/list.txt)

## Historical Context

The local Ru.Board dump at [artifacts/ruboard](../../artifacts/ruboard) matches the recovered binary well:

- `listkg` belongs to the post-2007 per-game key era, not the older universal-keygen era
- the shared list format is exactly the structure the binary consumes:
  - `Game Name|GameID|RSA modulus N|private exponent D|`
- the later keygen builds added bulk `.reg` generation for all known games, which corresponds to
  the large-button behavior seen in the unpacked UI and supported by `--all`

This matters because the script is not just emulating one GUI sample. It is implementing the
community-maintained per-game keygen model described in the historical threads.

The repository now keeps two distinct list files:

- the historical crack artifact at [artifacts/rutracker/_Crack/listkg_1421_by_russiankid/list.txt](../../artifacts/rutracker/_Crack/listkg_1421_by_russiankid/list.txt)
- the recovered RuTracker default at [docs/generated/rutracker/list.txt](../generated/rutracker/list.txt)

`uv run reflexive keygen ...` now defaults to the recovered list so missing, mismatched, and corrected rows work out of the box for the RuTracker corpus.

Examples:

```bash
uv run reflexive keygen EACFPXKUCGKWHJGEEKTYAA
```

```bash
uv run reflexive keygen EACFPXKUCGKWHJGEEKTYAA --all --reg-out /tmp/reflexive.reg
```

Synthetic test code generation:

```bash
uv run reflexive keygen --synthesize --game-id 66 --groups 1,2,3,4,5
```

Synthetic `B`-revision product code generation:

```bash
uv run reflexive keygen --synthesize --game-id 53 --groups 1,2,3,4,5 --revision B
```

That synthetic mode is useful for sanity-checking the parser and generator path because the original binary ignores the second character and the final two characters of the typed `E`-type code.
