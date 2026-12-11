from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import reflexive.download as download


class DummyResponse(io.BytesIO):
    def __enter__(self) -> DummyResponse:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def getcode(self) -> int:
        return 200


def test_resolve_record_accepts_metadata_title() -> None:
    records = [
        download.InstallerRecord(
            file_name="Around3DSetup.exe",
            size_bytes=123,
            sha256="aa",
            title="Around 3D",
        )
    ]

    resolved = download.resolve_record("Around 3D", records)

    assert resolved.file_name == "Around3DSetup.exe"


def test_download_record_verifies_hash_and_size(tmp_path: Path, monkeypatch) -> None:
    payload = b"installer-bytes"
    record = download.InstallerRecord(
        file_name="AirStrike2Setup.exe",
        size_bytes=len(payload),
        sha256=hashlib.sha256(payload).hexdigest(),
        title="Air Strike 2",
    )
    output_path = tmp_path / record.file_name

    monkeypatch.setattr(download.urllib.request, "urlopen", lambda request: DummyResponse(payload))

    status = download.download_record(
        record,
        base_url="https://reflexive.banteg.xyz/",
        output_path=output_path,
        force=False,
    )

    assert status == "downloaded"
    assert output_path.read_bytes() == payload


def test_load_manifest_records_reads_titles(tmp_path: Path) -> None:
    manifest_path = tmp_path / "download_manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "records": [
                    {
                        "file_name": "Around3DSetup.exe",
                        "title": "Around 3D",
                        "size_bytes": 123,
                        "sha256": "aa",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    records = download.load_manifest_records(manifest_path)

    assert records[0].title == "Around 3D"


def test_download_output_works_from_another_directory(tmp_path, monkeypatch, capsys):
    from reflexive import cli, extract_rutracker_installer, source_layout

    install = tmp_path / "tool install"
    monkeypatch.setattr(source_layout, "repo_root", lambda: install)
    monkeypatch.chdir(tmp_path)
    payload = b"installer"
    record = download.InstallerRecord("SampleSetup.exe", len(payload), hashlib.sha256(payload).hexdigest(), "Sample")
    monkeypatch.setattr(download, "load_manifest_records", lambda path: [record])
    monkeypatch.setattr(download.urllib.request, "urlopen", lambda request: DummyResponse(payload))
    assert cli.main(["download", "Sample"]) == 0
    fields = dict(line.split("=", 1) for line in capsys.readouterr().out.splitlines())
    output = Path(fields["output"])
    assert output.is_absolute()
    assert output.read_bytes() == payload

    seen = []
    monkeypatch.setattr(extract_rutracker_installer, "extract_installer", lambda path, *a, **kw: seen.append(path))
    for name in (fields["output"], record.file_name, str(output.relative_to(install))):
        assert cli.main(["extract", name]) == 0
        assert seen.pop() == output

    local = tmp_path / record.file_name
    local.write_bytes(b"other build")
    assert cli.main(["extract", record.file_name]) == 0
    assert seen.pop() == local
    missing = Path("other") / record.file_name
    assert cli.main(["extract", str(missing)]) == 0
    assert seen.pop() == tmp_path / missing
