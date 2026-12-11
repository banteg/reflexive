# reflexive

Game preservation toolkit for [Reflexive Arcade](https://en.wikipedia.org/wiki/Reflexive_Entertainment) titles. Reflexive Entertainment was a prominent casual-games publisher and download portal in the 2000s, distributing both its own releases and a large catalog of third-party Windows games through a branded installer and registration stack. That service is long defunct, but the wrapped executables and setup installers survive in archived collections.

This project provides tools to make those games playable again:

- Recovered RSA key material for 1,653 Reflexive titles
- An unwrapper that recovers game executables and supports games with an embedded Reflexive SDK
- An exe patcher that bypasses the registration shell in-place
- A keygen that generates valid registration and unlock codes

## Installation

Install [`uv`](https://docs.astral.sh/uv/getting-started/installation/) first.

Install as a tool:

```
uv tool install git+https://github.com/banteg/reflexive
```

Or clone and run directly:

```
git clone https://github.com/banteg/reflexive
cd reflexive
uv run reflexive --help
```

## Usage

### Extract installers

Installer extraction requires [`innoextract`](https://constexpr.org/innoextract/) to unpack the recovered inner Inno Setup payload.

Download a single original Reflexive installer from the mirror:

```
reflexive download "Air Strike 2"
```

The `output=` line gives the absolute installer path. You can copy that path into `reflexive extract` in quotes. For a bare filename, extraction checks the current directory first, then the default download directory.

A torrent is also available if you want the full installer corpus in one go.

Extract a single installer into an installed game tree:

```
reflexive extract AirStrike2Setup.exe
```

Extract and unwrap in one step:

```
reflexive extract AirStrike2Setup.exe --unwrap
```

Extract the entire corpus:

```
reflexive extract --all path/to/installers
reflexive extract --all path/to/installers --unwrap
```

Resume an interrupted batch run without redoing completed work:

```
reflexive extract --all path/to/installers --unwrap --keep-extracted --skip-existing
```

### Find RAW_001 and read RAW_002

Run `inspect` on a complete extracted game directory. Keep the launcher, artwork and `ReflexiveArcade` folder together. The tool uses those files to decode the configuration.

```sh
reflexive download AddEmUpSetup.exe
reflexive extract AddEmUpSetup.exe raw
reflexive inspect raw
```

The JSON lists one entry per game root. In Add 'Em Up, `child_payload` points to `RAW_001.exe` and `config_path` points to `ReflexiveArcade/RAW_002.wdt`. Other games use `RAW_001.dat` or a `.RWG` file for the payload. The `config` field contains the decoded settings, `{}` for an empty file or `null` when no configuration could be read. Inspection leaves the game files untouched. Use `extract --unwrap` for a separate recovered game tree.

### Generate registration codes

In the Reflexive launcher, click "Already Paid", then choose "I'm not connected to the internet", copy the product code, then run:

```
reflexive keygen EAYO-6RIG-MYJ1-1
```

Then paste the unlock code and press "Submit"

Generate keys for every known game at once and export a `.reg` file.
Knowing a single product is sufficient to derive unlock codes for the entire collection.

```
reflexive keygen EAYO-6RIG-MYJ1-1 --all --reg-out keys.reg
```

### Legacy product IDs

For a product ID starting with `3` or `A`, use `--identify` to check its checksum and read the game and channel IDs.

```sh
reflexive keygen --identify 3186-1100-5068-2039-9784-1
reflexive keygen --identify A132-0063-4366-1720-0805-9
```

These examples identify Varmintz Deluxe (game 175, channel 0) and Super Collapse 3 (game 568, channel 21795). Only E-type IDs support registration-code generation. If you have the original installer you can recover a separate game tree without an unlock code.

```sh
reflexive extract VarmintzSetup.exe --unwrap --unwrapped-root games
reflexive extract SuperCollapse3Setup.exe --unwrap --unwrapped-root games
```

Use the installer path for your release. See the [build and hash comparisons](docs/notes/listkg_keygen.md#recovery-checks) for the tested versions.

### Unwrap a game executable

Use a separate output directory for recovered games. You can name a title or omit the last argument to process the entire extracted collection.

```sh
reflexive unwrap --extracted-root path/to/extracted --output-root path/to/games "Game Name"
```

The unwrapper decrypts a child payload when one exists and keeps an existing standalone game when possible. For known builds with the SDK inside the game, it replaces the SDK loader in the output copy with local callbacks. Unrecognized integrated builds remain unsupported. Keep the original installers for preservation.

### Patch a wrapper exe

Patch a Reflexive wrapper executable in-place to bypass registration. Use this when unwrapping isn't possible:

```
reflexive patch path/to/game.exe
```

## Coverage

The December 2026 rebuild recovered executables for **1,697 of 1,697 effective roots** in all 1,696 pinned RuTracker installers. Gekko Mahjong contains two roots.

| Recovery method | Roots |
| --- | ---: |
| Decrypted child payload | 1,615 |
| Standalone executable | 47 |
| Embedded SDK without a separate payload | 35 |

Two of the decrypted payloads, Betty’s Beer Bar and Plummit, also need local SDK callbacks. The [per-root manifest](docs/generated/rutracker/executable_recovery.csv) includes the launch target and SHA-256 for each game.

These counts measure executable recovery. Gameplay, game-specific dependencies and registration-code coverage are separate. The keygen catalog contains 1,653 branded rows.

See [verification and limitations](docs/notes/executable_recovery.md) and the [changed builds and SHA-256 hashes](docs/generated/comparisons/recovery_changes.csv) for both collections.

## Technical notes

- [Embedded key reconstruction](docs/notes/embedded_key_reconstruction.md) — how branded RSA keys are recovered from shipped DLLs
- [Keygen internals](docs/notes/listkg_keygen.md) — how the registration and unlock code generation works
- [Historical integrated wrappers report](docs/generated/rutracker/integrated_wrappers.md) — titles where the Reflexive binding layer appears to be fused into the main exe
- [Generated reports](docs/generated/index.md) — machine-generated analysis of the wrapped game corpora
- [Provenance](docs/provenance/index.md) — source records and historical context
