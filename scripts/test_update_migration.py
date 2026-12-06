"""Offline regression tests for the final compatibility release policy."""

import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import migration_assets as assets
import publish_update_migration as publisher


def digest(data):
    return hashlib.sha256(data).hexdigest()


def asset(name, payload):
    return {"name": name, "state": "uploaded", "size": len(payload),
            "digest": "sha256:" + digest(payload)}


class MigrationTests(unittest.TestCase):
    def test_exact_manifest_and_downloaded_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            data = b"fixture package"
            filename = "package.apk"
            path = directory / filename
            path.write_bytes(data)
            manifest = directory / assets.SUMS
            manifest.write_text(f"{digest(data)}  {filename}\n")
            checksums = assets.read_manifest(manifest, {filename})
            index = assets.asset_index({"assets": [asset(filename, data)]}, {filename})
            assets.verify_manifest_assets(checksums, index)
            assets.verify_file(path, index[filename])
            path.write_bytes(b"fixture tamper!")
            with self.assertRaises(ValueError):
                assets.verify_file(path, index[filename])

    def test_manifest_rejects_extra_duplicate_missing_and_unsafe_names(self):
        line = f"{digest(b'x')}  package.apk\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / assets.SUMS
            for body in ("", line + line, line + f"{digest(b'x')}  extra.apk\n",
                         f"{digest(b'x')}  ../package.apk\n",
                         f"{digest(b'x')} package.apk\n"):
                with self.subTest(body=body):
                    path.write_text(body)
                    with self.assertRaises(ValueError):
                        assets.read_manifest(path, {"package.apk"})

    def test_missing_and_changed_metadata_fails_closed(self):
        good = asset("package.apk", b"x")
        for entries in ([], [good, good], [{**good, "digest": None}],
                        [{**good, "size": 0}], [{**good, "state": "new"}],
                        [good, asset("unrelated.exe", b"x")]):
            with self.subTest(entries=entries):
                with self.assertRaises(ValueError):
                    assets.asset_index({"assets": entries}, {"package.apk"})

    def test_source_release_requires_published_correct_channel_and_commit(self):
        good = {"tag_name": assets.TAG, "published_at": "2026-12-06T00:00:00Z",
                "draft": False, "prerelease": False, "assets": [asset("a", b"x")]}
        for release in ({**good, "draft": True}, {**good, "prerelease": True},
                        {**good, "published_at": None}, {**good, "tag_name": "v1.0.0"}):
            with patch.object(assets, "api", return_value=release):
                with self.assertRaises(ValueError):
                    assets.source_release(assets.MOBILE, assets.TAG, "a" * 40, {"a"})
        with patch.object(assets, "api", return_value=good), \
                patch.object(assets, "tag_commit", return_value="b" * 40):
            with self.assertRaises(ValueError):
                assets.source_release(assets.MOBILE, assets.TAG, "a" * 40, {"a"})

    def test_tv_preview_copies_only_compatible_assets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payloads = {name: name.encode() for name in assets.TV_SOURCE_FILES}
            payloads[assets.SUMS] = "".join(
                f"{digest(data)}  {name}\n" for name, data in sorted(payloads.items())
            ).encode()
            for name, checksum in assets.TV_FILES.items():
                payloads[checksum] = f"{digest(payloads[name])}  {name}\n".encode()
            index = {name: asset(name, data) for name, data in payloads.items()}
            release = {"html_url": "https://github.com/" + assets.TV + "/releases/tag/" + assets.PREVIEW}

            def download(repo, tag, metadata, destination, names):
                destination.mkdir()
                for name in names:
                    (destination / name).write_bytes(payloads[name])

            with patch.object(assets, "source_release", return_value=(release, index)), \
                    patch.object(assets, "download", side_effect=download):
                provenance = assets.stage_source(assets.TV, assets.PREVIEW, assets.TV_SOURCE,
                                                 assets.TV_SOURCE_FILES, root / "preview", True)
            expected = set(assets.TV_FILES) | set(assets.TV_FILES.values())
            self.assertEqual(set(provenance["assets"]), expected)
            self.assertEqual({p.name for p in (root / "preview").iterdir()}, expected | {assets.SUMS})
            self.assertFalse(any(p.suffix == ".exe" for p in (root / "preview").iterdir()))

    def test_drafts_resume_only_matching_missing_assets(self):
        expected = {"a": {"digest": "sha256:" + digest(b"x"), "size": 1},
                    "b": {"digest": "sha256:" + digest(b"y"), "size": 1}}
        release = {"assets": [asset("a", b"x")]}
        self.assertEqual(publisher.verify_assets(release, expected, False), {"b"})
        with self.assertRaises(ValueError):
            publisher.verify_assets(release, expected, True)
        with self.assertRaises(ValueError):
            publisher.verify_assets({"assets": [asset("a", b"z")]}, expected, False)

    def test_mobile_tree_mismatch_prevents_download(self):
        with patch.object(assets, "api", return_value={"tree": {"sha": "wrong"}}), \
                patch.object(assets, "download") as download:
            with self.assertRaises(ValueError):
                assets.stage_all(Path("."), "a" * 40)
            download.assert_not_called()


if __name__ == "__main__":
    unittest.main()
