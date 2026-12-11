# Executable recovery

December 11, 2026

All **1,696 pinned RuTracker installers** produced a game tree. Gekko Mahjong has a second game root under `Data/System`, bringing the count to **1,697 effective roots**. The [per-root manifest](../generated/rutracker/executable_recovery.csv) records each launcher, its SHA-256, the source SHA-256 and a digest of the complete title tree. ReCharge needs two game executables behind its chooser. Both Gekko Mahjong rows describe the same tree.

| Collection and check | Static | Direct | Integrated | Unsupported | Roots |
| --- | ---: | ---: | ---: | ---: | ---: |
| RuTracker, November rebuild journal | 1,612 | 49 | 0 | 36 | 1,697 |
| RuTracker, December rebuild | 1,615 | 47 | 35 | 0 | 1,697 |
| Archive.org, historical sweep | 1,011 | 46 | 0 | 26 | 1,083 |
| Archive.org, December retest of affected roots only | 3 | 0 | 31 | 0 | 34 |

The method columns count the first recovery step. Two static recoveries in each collection also need SDK callbacks. The collections overlap.

The Archive.org retest covers all 26 previously unsupported roots, six incorrect direct results and two decrypted games with a second SDK layer. For the other 1,049 roots, a replay using filename tables from all 26 bundles and the archived executable inventory selected the same 1,009 static and 40 direct launch targets. Those 1,049 payloads were not rebuilt. The older sweeps remain available for [RuTracker](../generated/rutracker/unwrapper_sweep.json) and [Archive.org](../generated/archive/unwrapper_sweep.json).

The [changed builds CSV](../generated/comparisons/recovery_changes.csv) records the previous selection, launch target, input file, prepared file and SHA-256 hashes. There are 75 prepared files across 74 affected roots because both ReCharge variants appear. The SDK image hash identifies the input to the local SDK preparer. For a game with two layers this is the plaintext after decryption. The window fields describe a smoke test of the prepared executable hash. Identical binaries in both collections share an observation. Live Billiards has an untitled window.

## What changed

- **Arkout 3D, BlockOut and Collapser 3D** use `.Exe` launchers. Case-insensitive enumeration finds them on case-sensitive filesystems. Risk II's DOS `FAKECD.EXE` stays in the tree as an asset.
- **33 previously unsupported RuTracker roots** contain the SDK in the game itself. They have no separate encrypted game to recover. The new `integrated` strategy prepares output copies of explicitly identified builds.
- **ReCharge and Void War** previously retained front ends without their games. ReCharge keeps its chooser and prepares both `ixsr1.exe` and `ixsr2.exe`. Void War now launches `voidwar.exe`. The Archive.org retest also corrected selections of utilities or launchers for Alien Sky, Atomaders, Bugatron, Global Defense Network, Triptych and Void War.
- **Betty’s Beer Bar and Plummit** still call the SDK from inside their decrypted RWGs. A second check now prepares those exact game images after decryption. The outer RWGs differ between releases, but each pair produces identical plaintext. Under the same Wine settings the earlier games exited during startup. Both prepared games stayed open through the test.
- **Cash Cow in the Archive.org C bundle** has a child payload without `RAW_002`. Only the pinned wrapper and payload pair can use the recovered stream seed. The entire resulting launcher must match the independently extracted RuTracker launcher. The repack omits 25 of the original 93 files, including `data/CashCow.jar` and the Java runtime’s `rt.jar`. Use the original `CashCowSetup.exe` for a complete installation.
- **Nested games** keep assets outside the wrapper directory. For example, Alpha Ball needs the levels beside `bin/`. Gekko Mahjong's nested game is recovered separately from its parent. Batch extraction keeps distinct builds of Drop! 2, Ricochet Lost Worlds, Super Text Twist and Zuma in separate folders. Directory names avoid Windows path separators and reserved punctuation. Display titles remain unchanged.
- **Four unusual native entry points** in Charlotte's Web Word Rescue, Etch A Sketch, Reaxxion and Risk II can be validated with exact, whole-image SHA-256 matches from the [independent Archive.org comparison](../generated/comparisons/unwrapped_corpus_versions.json). This also works in an installed wheel without the comparison file. Other builds must pass the existing entry point checks or an explicit reference check.

## How the integrated strategy works

[The build table](../../src/reflexive/integrated.py) maps 45 original executable hashes to the location of the SDK's DLL loader. It covers 38 distinct builds in the main collection and seven additional repack builds. An original `.exe.BAK` takes precedence over the repack's edited EXE. A matching title, SDK string or support DLL alone cannot authorize a change.

The preparer resolves the original initialization byte and 17 SDK function slots from the loader, or 18 for GDI Test App. It checks that the destinations are distinct and writable. The replacement loader installs local callbacks in those slots. The SDK reports successful initialization and purchase, finishes the menu immediately and returns caller-provided configuration defaults. The game keeps its original SDK front end. The replacement uses relative addressing and retires only the relocation entries for overwritten instructions.

The recovered EXE of an integrated game is a modified preservation copy. Keep the installer and original files. Recovery does not generate registration codes, alter the key catalog or address unrelated game-specific online services.

## Verification

The rebuild checked every source SHA-256 against the [pinned manifest](../generated/rutracker/installer_snapshot.json), extracted each installer into private staging, read back the output executables and hashed each complete tree. The 1,696 trees contain 801,178 files totaling 88,660,604,902 bytes. The tree hashes for 1,656 previously published titles are unchanged. Two existing trees gained the missing game binaries and two received the second SDK step. Together with the 36 new recoveries, this changes 40 titles.

An independent pass through the single-step `extract --unwrap` path matched every tree digest. The installed wheel also matched all 60 selected titles (40 changed and 20 controls) through batch extraction, standalone `unwrap` and `unwrapper-sweep --materialize`. Repeating batch extraction with `--skip-existing` skipped all 60. The sample includes the same-title variants, nested games and unusual entry points.

A separate scan read all 1,697 launch targets and the two ReCharge games back from disk. All matched the expected SHA-256. The only files with the scanner’s SDK markers were the 38 prepared SDK images. All 44 roots using legacy numeric product IDs yielded an executable through static recovery (41) or direct selection (3).

The Archive.org check used the affected game directories from the repack installers. All 81 original executable and support DLL hashes matched the [historical inventory](../generated/archive/wrapper_versions.json) before and after recovery. The two collections produced identical prepared bytes wherever the original SDK build was identical. The only additional top-level executables found by case-insensitive matching across all 26 filename tables were Barnyard Invasion’s `ShFolder.Exe` and Risk II’s `FAKECD.EXE`. Both are utilities.

The [optional x86 checker](../../scripts/check_integrated.py) executes the installed loader, the game's original purchase query and every callback. It checks stack cleanup, preserved registers, return values, output buffers and floating-point returns. It repeats the checks after rebasing images with relocations.

Under Wine on Apple Silicon, all 45 distinct integrated builds reached SDK initialization and opened game windows. The three mixed-case RWG games also opened game windows. Tests used disposable copies, an 800×600 virtual desktop and bounded runs. Some needed separate graphics adapters, a working audio device routed to a silent virtual output, or a runtime dependency. Bugatron and Plummit used the Direct3D 7 adapter. Docker Sokoban needed `MFC42.dll`. Alien Sky and Atomaders reached their game windows after declining account creation.

Alien Sky's window reads `Alien Sky Demo`. During startup, the original call at VA `0x4272f9` returned true. While the window was visible, the game's saved result at `0x476cf0` was 1 and the bytes at `0x4722ba` and `0x476c76` were 0 and 1, matching the positive branch. This verifies the observed startup path. The checks do not establish later-level access, absence of every game-specific restriction, or full gameplay.

## Reproduction

For a fresh run, supply separate extracted and recovered directories. The direct extraction workflow requires `innoextract`.

```sh
uv run reflexive extract --all /path/to/installers /path/to/raw --unwrap --keep-extracted --unwrapped-root /path/to/games
uv run reflexive unwrapper-sweep --extracted-root /path/to/raw --output-root /path/to/games --probe-only --json-out /path/to/probe.json --markdown-out /path/to/probe.md
uv run --with unicorn==2.1.4 python scripts/check_integrated.py --pair /path/to/raw /path/to/games --expect 38
```

For a full check of all 45 builds, add another `--pair` for the extracted and recovered repack trees and omit `--expect 38`. The checker requires matching relative paths within each pair.

On macOS, the [journaled rebuild](../../src/reflexive/rebuild_corpus.py) can revisit an existing completed November run. Back up any saves. Use the original journal with its original destination. The command below retries the 36 unsupported installers, two launcher-only results and two decrypted games that still needed the SDK. It refuses to overwrite trees that differ from their prior receipts. It retains the separate original-installation and quarantine records. A second successful run has nothing to retry.

```sh
uv run python -m reflexive.rebuild_corpus /path/to/installers /path/to/games --journal /path/to/results.jsonl --retry-incomplete
uv run python -m reflexive.rebuild_corpus /path/to/installers /path/to/games --journal /path/to/results.jsonl --verify
```
