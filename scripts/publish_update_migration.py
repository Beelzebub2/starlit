"""Publish the final legacy 2.0.0 compatibility releases without rebuilding."""

import argparse
import json
import os
from pathlib import Path
import re
import tempfile

from migration_assets import (
    DESKTOP, LEGACY, MOBILE, PREVIEW, PROVENANCE, SUMS, TAG, TV,
    api, command, require, sha256, stage_all, tag_commit, verify_android_signatures,
)


def releases(tag):
    pages = json.loads(command("gh", "api", f"repos/{LEGACY}/releases?per_page=100",
                               "--paginate", "--slurp"))
    matches = [release for page in pages for release in page if release["tag_name"] == tag]
    require(len(matches) <= 1, f"Duplicate legacy release: {tag}")
    return matches[0] if matches else None


def verify_dev(expected):
    require(re.fullmatch(r"[0-9a-f]{40}", expected), "Expected full legacy Dev SHA")
    require(os.environ.get("GITHUB_REPOSITORY") == LEGACY
            and os.environ.get("GITHUB_REF") == "refs/heads/Dev",
            "Migration must run in the legacy repository on Dev")
    require(command("git", "rev-parse", "HEAD") == expected
            and api(f"repos/{LEGACY}/branches/Dev")["commit"]["sha"] == expected,
            "Legacy Dev moved; review the new commit")


def ensure_tag(tag, commit):
    refs = command("git", "ls-remote", "--tags", "origin", f"refs/tags/{tag}")
    if not refs:
        command("git", "tag", "-a", tag, commit, "-m",
                f"Standalone {tag} migration artifact mirror; see SOURCE-PROVENANCE.json")
        # This workflow uses GITHUB_TOKEN. Its tag push does not dispatch the
        # old monolithic push-triggered release builder.
        command("git", "push", "origin", f"refs/tags/{tag}")
    require(tag_commit(LEGACY, tag) == commit, f"Existing migration tag differs: {tag}")


def local_assets(directory):
    return {path.name: {"digest": "sha256:" + sha256(path), "size": path.stat().st_size}
            for path in directory.iterdir() if path.is_file() and not path.is_symlink()}


def verify_assets(release, expected, complete):
    seen = set()
    for asset in release["assets"]:
        name = asset["name"]
        require(name in expected and name not in seen and asset["state"] == "uploaded",
                f"Unexpected legacy asset: {name}")
        require(all(asset[key] == expected[name][key] for key in ("size", "digest")),
                f"Legacy asset digest mismatch: {name}")
        seen.add(name)
    if complete:
        require(seen == set(expected), "Incomplete migration release")
    return set(expected) - seen


def prepare_draft(tag, title, notes, directory, prerelease, commit):
    ensure_tag(tag, commit)
    expected = local_assets(directory)
    existing = releases(tag)
    if existing is None:
        args = ["gh", "release", "create", tag, "-R", LEGACY, "--verify-tag",
                "--title", title, "--notes-file", str(notes), "--draft", "--latest=false"]
        if prerelease:
            args.append("--prerelease")
        command(*args)
        existing = releases(tag)
    require(existing and existing["prerelease"] == prerelease
            and existing["name"] == title, "Unexpected legacy release metadata")
    missing = verify_assets(existing, expected, complete=not existing["draft"])
    if missing:
        require(existing["draft"], "Never alter published migration assets")
        command("gh", "release", "upload", tag, "-R", LEGACY,
                *(str(directory / name) for name in sorted(missing)))
    verify_assets(releases(tag), expected, complete=True)
    return expected


def publish(tag, prerelease, expected):
    release = releases(tag)
    verify_assets(release, expected, complete=True)
    if release["draft"]:
        command("gh", "release", "edit", tag, "-R", LEGACY,
                "--draft=false", "--prerelease=" + str(prerelease).lower(),
                "--latest=" + str(not prerelease).lower())
    live = releases(tag)
    require(not live["draft"] and live["prerelease"] == prerelease
            and live["published_at"], "Migration release not published")
    verify_assets(live, expected, complete=True)
    print(f"Published {live['html_url']}")


def run(args):
    verify_dev(args.expected_dev_sha)
    with tempfile.TemporaryDirectory(prefix="starlit-migration-", dir=args.scratch_root) as tmp:
        root = Path(tmp)
        stable, preview = stage_all(root, args.mobile_source_sha)
        verify_android_signatures(stable, root, args.build_tools)
        verify_dev(args.expected_dev_sha)
        notes = root / "stable-notes.md"
        notes.write_text(
            "# Final legacy update: Starlit 2.0.0\n\n"
            "Install the update normally from the existing app. These are byte-for-byte copies "
            "of the official standalone desktop and Android 2.0.0 packages. They keep the "
            "existing installation identities and Android signing certificate. Future updates "
            "are discovered from the new platform repositories. No intermediate build is required.\n\n"
            f"- [Desktop release and changelog](https://github.com/{DESKTOP}/releases/tag/{TAG})\n"
            f"- [Mobile release and changelog](https://github.com/{MOBILE}/releases/tag/{TAG})\n"
            f"- [TV developer preview and installer](https://github.com/{TV}/releases/tag/{PREVIEW})\n\n"
            "Samsung and LG previews remain subject to developer-mode pairing/signing and "
            "device acceptance; this release is not a stable TV promotion. Android TV, iOS "
            "and store-managed installations do not use this in-app update bridge. "
            "Flatpak installations keep their existing manual update procedure.\n\n"
            "This legacy tag identifies the migration publisher, not the application source. "
            "The exact original source commits, release links and copied asset hashes are "
            "listed in SOURCE-PROVENANCE.json. Application source and licenses are provided "
            "by the corresponding standalone repositories.\n",
            encoding="utf-8",
        )
        preview_notes = root / "preview-notes.md"
        preview_notes.write_text(
            "# Starlit TV 2.0.0 - compatibility developer preview\n\n"
            "Verified copies of the Samsung WGT and LG IPK let existing TV installers discover "
            "the matching standalone release. Use the existing authenticated pairing and "
            "signing process without uninstalling the app. No stable-device acceptance is claimed.\n\n"
            f"[Official preview, installer downloads and source](https://github.com/{TV}/releases/tag/{PREVIEW})\n\n"
            "The legacy preview omits installer executables so legacy desktop updaters cannot "
            "mistake them for desktop updates. See SOURCE-PROVENANCE.json.\n",
            encoding="utf-8",
        )
        # Both drafts must be complete before exposing either release.
        tv_assets = prepare_draft(PREVIEW, "Starlit TV 2.0.0 - Migration Developer Preview",
                                  preview_notes, preview, True, args.expected_dev_sha)
        stable_assets = prepare_draft(TAG, "Starlit 2.0.0 - Standalone Migration",
                                      notes, stable, False, args.expected_dev_sha)
        verify_dev(args.expected_dev_sha)
        publish(PREVIEW, True, tv_assets)
        publish(TAG, False, stable_assets)
        require(api(f"repos/{LEGACY}/releases/latest")["tag_name"] == TAG,
                "Legacy stable updater does not see the migration release")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-dev-sha", required=True)
    parser.add_argument("--mobile-source-sha", required=True)
    parser.add_argument("--scratch-root", type=Path, required=True)
    parser.add_argument("--build-tools", type=Path, required=True)
    run(parser.parse_args())
