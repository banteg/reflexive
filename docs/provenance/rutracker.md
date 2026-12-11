# RuTracker

The [December 2026 rebuild](../notes/executable_recovery.md) recovered all 1,697 effective roots from
1,696 pinned installers. It covers the 36 former exceptions, two launcher-only trees and two
decrypted games with a second SDK layer. The earlier snapshots document the original reconstruction.

## Source Record

- Source id: `rutracker`
- Repo-local path: `artifacts/sources/rutracker`
- Original download path: (local, no longer relevant)
- Repo-local torrent: `artifacts/rutracker-3687027.torrent`
- Source type: torrent-backed installer corpus
- Status: extracted
- Extracted root: `artifacts/extracted/rutracker`
- Unwrapped root: `artifacts/unwrapped/rutracker`
- Game list: `docs/generated/rutracker/game_list.md`
- Game engine report: `docs/generated/rutracker/game_engines.md`
- Native registration scan: `docs/generated/rutracker/native_registration_scan.md`
- Publisher attribution report: `docs/generated/rutracker/publisher_attribution.md`
- Probe report: `docs/generated/rutracker/probe.md`
- Unwrapper sweep: `docs/generated/rutracker/unwrapper_sweep.md`
- Native registration signal scan: `docs/generated/rutracker/native_registration_scan.md`
- Historical forum context: `docs/provenance/ruboard.md`

## Initial Analysis

This source is promising because it is separate from the known 2008 Florian/TopBancuri repack and
appears to be tied to a much larger RuTracker anthology that may preserve original Reflexive-
distributed installers.

What is confirmed so far:

- `artifacts/sources/rutracker` is now a readable repo-local directory with `1698` hardlinked files.
- The repo-local torrent copy at `artifacts/rutracker-3687027.torrent` is readable and parses cleanly.
- The live source contents match the torrent-level shape: `1696` `.exe` installers plus
  `_Crack.7z` and `_Recovery.par2`.
- All `1696` installer stubs are PE executables carrying `Inno Setup Setup Data (5.2.3)`,
  `Inno Setup Messages (5.1.11)`, and `CHANNEL_NAME=Reflexive`.
- A custom outer-installer extractor now exists in `src/reflexive/extract_rutracker_installer.py` (CLI: `reflexive extract`).
- The full installer corpus has been extracted under `artifacts/extracted/rutracker`.

## Extraction

- Single installer: `uv run reflexive extract artifacts/sources/rutracker/10DaysUnderTheSeaSetup.exe`
- Full source: `uv run reflexive extract --all`
- Single installer direct to unwrapped: `uv run reflexive extract --unwrap artifacts/sources/rutracker/10DaysUnderTheSeaSetup.exe`
- Full source direct to unwrapped: `uv run reflexive extract --all --unwrap`
- Keep the extracted tree while unwrapping: add `--keep-extracted`
- The custom extractor strips the Reflexive `ZipLite` wrapper, recovers the embedded Inno Setup
  installer, and then delegates to `innoextract` for the inner payload.

## Unwrapping

- Single root: `uv run reflexive unwrap --extracted-root artifacts/extracted/rutracker --force "10 Days Under The Sea"`
- Full source sweep: `uv run reflexive unwrapper-sweep --extracted-root artifacts/extracted/rutracker --output-root artifacts/unwrapped/rutracker --markdown-out docs/generated/rutracker/unwrapper_sweep.md --json-out docs/generated/rutracker/unwrapper_sweep.json`
- Historical sweep summary:
  - `1697` effective wrapper roots scanned
  - `1661` successful roots
  - `1612` successful `static` roots
  - `49` successful `direct` roots
  - `36` unsupported roots
  - `0` remaining execution errors
- Native registration scan summary:
  - `59` high-signal roots whose unwrapped executables still contain explicit registration-code or unlock-style strings
  - `69` medium-signal roots with trial/demo/full-version wording but less explicit code-entry language
  - `420` low-signal roots with softer upsell/demo residue
- The original installer family is now statically handled by two CRC32 seed modes:
  - wrapper EXE PE sections + `RAW_003` PE sections + the four wrapper asset sizes
  - wrapper EXE full bytes + `Background.jpg` + `button_*.jpg` + `RAW_003` full bytes
- The older archive/repack family still uses the existing additive-size seed path.

## Attribution

The working attribution for this source is the RuTracker thread:

- <https://rutracker.org/forum/viewtopic.php?t=3687027>

The thread title resolves to:

- `[DL] [Антология] Игры от Reflexive Entertainment [L] [ENG / ENG] (2010, Arcade)`

The visible release metadata on that page states:

- year range: `200?—2010`
- genre: `Arcade`
- source: `Digital`
- edition type: `Лицензия`
- release: `Reflexive`
- interface language: `английский`
- voice language: `английский`
- crack: `отсутствует`
- claimed collection size: `1696` games and about `60` cracks
- reported torrent size: `59.85 GB`
- magnet info hash: `5DDC17FA07475962A3BCA35E3F145E14ADABD644`

There is also a local `.torrent` file whose name matches that thread id:

- `artifacts/rutracker-3687027.torrent`

Confirmed from the local torrent metadata:

- torrent `name`: `Reflexive`
- comment: `https://rutracker.org/forum/viewtopic.php?t=3687027`
- announce URL: `http://bt2.t-ru.org/ann`
- announce list includes `http://bt2.t-ru.org/ann` and `http://retracker.local/announce`
- info hash: `5DDC17FA07475962A3BCA35E3F145E14ADABD644`
- created by: `qBittorrent v5.1.4`
- torrent creation date: `2026-02-12T20:32:41Z`
- file count: `1698`
- total size: `64259348595` bytes
- payload makeup: `1696` `.exe` files, `1` `.7z`, `1` `.par2`
- file layout is flat rather than nested under subdirectories
- installer naming is consistent with titles like `10DaysUnderTheSeaSetup.exe`, `4ElementsSetup.exe`,
  `AbraAcademySetup.exe`, and `20000LeaguesUndertheSeaSetup.exe`

Games in the `dll_only_with_application_dat` and `other` layouts can have different recovery
paths. The [per-root manifest](../generated/rutracker/executable_recovery.csv) records the
strategy and executable hash for each build.

## Quick Triage

The torrent manifest confirms that this source is broader than the name `Игры от Reflexive
Entertainment` suggests.

Compared against the current `archive` extracted corpus:

- the torrent contains `1696` setup executables
- the `archive` source currently materializes `1086` extracted top-level game directories
- a quick normalized-name comparison matches `1058` archive titles directly to rutracker setup
  installers
- the rutracker manifest still has `638` additional setup installers beyond that overlap
- the residual `28` archive-side misses are a small tail dominated by naming variance, split/mixed
  layouts, and a few non-game or helper entries

The extra catalog is clearly not limited to Reflexive-developed titles. The manifest includes
well-known series associated with several other casual-game publishers and portals, for example:

- PopCap-style catalog: `Bejeweled2Setup.exe`, `BejeweledTwistSetup.exe`,
  `BookwormAdventuresDeluxeSetup.exe`, `PeggleDeluxeSetup.exe`, `ZumaDeluxeSetup.exe`
- GameHouse / PlayFirst / Slingo-style catalog: `DinerDashSetup.exe`, `CollapseSetup.exe`,
  `5CardSlingoSetup.exe`, `JewelQuestSetup.exe`
- Big Fish-style catalog: `MysteryCaseFilesHuntsvilleSetup.exe`, `MysteryCaseFilesRavenhearstSetup.exe`,
  `HiddenExpeditionEverestSetup.exe`, `AzadaSetup.exe`
- MumboJumbo-style catalog: `LuxorSetup.exe`, `Luxor3Setup.exe`, `RicochetSetup.exe`,
  `7WondersTreasuresOfSevenSetup.exe`
- iWin-style catalog: `FamilyFeudSetup.exe`, `FamilyFeudHollywoodSetup.exe`,
  `JojosFashionShowSetup.exe`

So the current best framing is:

- `archive` = a narrower unofficial repack snapshot centered on what looks like a Reflexive portal
  collection
- `rutracker` = a much larger flat installer anthology that spans Reflexive plus many third-party
  casual-game lines distributed through the same broader ecosystem

## Working Implications

This source is no longer just a placeholder. The torrent manifest confirms a much larger flat
installer corpus than the `archive` repack source and strongly suggests mostly original
`*Setup.exe` installers rather than bundled repack volumes.

The initial overlap analysis used the historical Archive.org sweep.

- `1058` rutracker setup names match titles in the current archive corpus
- `1057` of those map cleanly onto effective archive unwrap roots
- `1037` of those effective overlap roots were handled by the initial unwrapper
- the initial probe flagged `20` integrated-wrapper titles,
  listed in `docs/generated/rutracker/probe.md`

The Ru.Board dump now sharpens that picture further:

- `RWG` was historically treated as the real game executable, with the outer Reflexive `.exe`
  acting as a thin loader and registration shell
- after the December 2007 protection shift, per-game RSA material in the wrapper/DLL became the
  reason a universal keygen stopped being sufficient
- the `listkg_*` family used a shared `name|id|N|D|` database, which matches the recovered local
  `listkg` artifacts and explains why certain non-unwrapped titles are better modeled as keygen
  fallbacks than as pure unwrap targets

The original extraction investigation found two limitations.

- standard `innoextract` rejects representative overlap and non-overlap installers as `Not a
  supported Inno Setup installer!`
- `7z` also fails on most samples
- where `7z` does return success, it only exposes a trailing branding ZIP rather than the actual
  installer payload

Once the outer installer was handled, 36 roots still lacked a recovery strategy.
The [cross-collection comparison](../generated/comparisons/recovery_changes.csv)
records how each of those builds is handled now.

## November 2026 reconstruction

The March snapshot was created before commit `615d946` corrected the position of the encrypted entry region. An EXE could match its March inventory hash and still fault on its first instructions. Fresh extraction of Bricks of Egypt, Bejeweled 2 Deluxe and Snail Mail produced exact matches to their independently catalogued Archive executables. This also exposed missing assets in games whose wrapper resides in a subdirectory.

The rebuild processed all **1,696** installers from the pinned installer snapshot. Each pre-existing title directory was replaced by a complete validated tree using an atomic swap on the same volume. The result was **1,660 title directories**, **1,661 game executables** and **796,949 files** in the unwrapped library. Alpha Ball, Blowfish and Gekko Mahjong retain the original installer's siblings and nested data. Code validation now recognizes multiple real startup sequences, including VB6 and MSVC exception registration. Seven recovered outputs that did not pass a structural check were independently validated by an exact whole-executable Archive hash.

The 36 titles with unsupported wrappers have complete normal installations under `artifacts/extracted/rutracker`. Puzzle Solitaire also has its normal installation there because its executable was recovered on a later retry. Final readback verified the original 64,177,389,058 installer bytes and every path and file digest in the 1,660 unwrapped and 37 retained normal installations. The March corpus and engine comparison reports describe the historical snapshot.

The rebuild command takes the installer directory, the existing unwrapped destination and an external journal path. Reusing a journal with `--resume` verifies prior published trees before skipping them. After the run, `--retain-exceptions` preserves normal installations outside the unwrapped tree, and `--verify` checks the pinned source hashes and contents again.

```sh
uv run python -m reflexive.rebuild_corpus artifacts/sources/rutracker artifacts/unwrapped/rutracker \
  --journal artifacts/corpus-rebuild/results.jsonl --workers 6
```
