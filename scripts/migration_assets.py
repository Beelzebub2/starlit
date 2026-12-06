"""Validate and stage the immutable standalone 2.0.0 migration assets."""

import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

VERSION = "2.0.0"
TAG = f"v{VERSION}"
PREVIEW = f"tv-preview-{TAG}"
LEGACY = "Beelzebub2/starlit"
DESKTOP = "starlit-tv/starlit-desktop"
MOBILE = "starlit-tv/starlit-mobile"
TV = "starlit-tv/starlit-tv"
DESKTOP_SOURCE = "02e812fa1e7491c6bab80efd7c214d876b6b8da0"
TV_SOURCE = "c8d4ff9b641e4fbed9e8f8fe9ace7c9b32b4f8af"
MOBILE_TESTED_TREE = "51e9c1a16a8b7b5a17a3f0c2dbea885bc88ad03e"
ABIS = ("arm64-v8a", "armeabi-v7a", "x86", "x86_64")
SUMS = "SHA256SUMS.txt"
PROVENANCE = "SOURCE-PROVENANCE.json"
DESKTOP_FILES = {
    f"Starlit-Windows-x64-{VERSION}.exe",
    *(f"Starlit-Linux-x86_64-{VERSION}.{ext}"
      for ext in ("AppImage", "AppImage.zsync", "deb", "flatpak", "rpm")),
}
MOBILE_FILES = {f"Starlit-Android-{abi}-{VERSION}.apk" for abi in ABIS}
TV_FILES = {
    f"Starlit-Tizen-{VERSION}.wgt": "SHA256SUMS-Tizen",
    f"Starlit-WebOS-{VERSION}.ipk": "SHA256SUMS-WebOS",
}
TV_SOURCE_FILES = {
    *TV_FILES,
    f"Starlit-TV-Installer-Setup-Windows-{VERSION}.exe",
    f"Starlit-TV-Installer-Windows-{VERSION}.exe",
    f"Starlit-TV-Installer-Unpacked-Windows-{VERSION}.zip",
    f"Starlit-TV-Installer-Linux-x86_64-{VERSION}.AppImage",
    f"Starlit-TV-Installer-Linux-x64-{VERSION}.tar.gz",
    f"Starlit-TV-Installer-macOS-x64-{VERSION}.zip",
    f"Starlit-TV-Installer-macOS-arm64-{VERSION}.zip",
    "apps2samsung-feed.json",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def command(*args):
    return subprocess.check_output(args, text=True, encoding="utf-8").strip()


def api(path):
    return json.loads(command("gh", "api", path))


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def tag_commit(repo, tag):
    obj = api(f"repos/{repo}/git/ref/tags/{tag}")["object"]
    if obj["type"] == "tag":
        obj = api(f"repos/{repo}/git/tags/{obj['sha']}")["object"]
    require(obj["type"] == "commit", "Release tag must resolve to a commit")
    return obj["sha"]


def read_manifest(path, expected_names):
    entries = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9_.-]+)", line)
        require(match, f"Malformed checksum entry in {path.name}")
        digest, name = match.groups()
        require(name in expected_names and name not in entries,
                f"Unexpected or duplicate entry in {path.name}: {name}")
        entries[name] = digest
    require(set(entries) == set(expected_names), f"Incomplete {path.name}")
    return entries


def asset_index(release, expected_names):
    assets = {}
    for asset in release["assets"]:
        name = asset["name"]
        require(name in expected_names and name not in assets,
                f"Unexpected or duplicate release asset: {name}")
        require(asset["state"] == "uploaded" and asset["size"] > 0
                and re.fullmatch(r"sha256:[0-9a-f]{64}", asset.get("digest") or ""),
                f"Missing verified GitHub asset metadata: {name}")
        assets[name] = asset
    require(set(assets) == set(expected_names), "Incomplete release asset set")
    return assets


def verify_file(path, asset):
    require(path.is_file() and not path.is_symlink()
            and path.stat().st_size == asset["size"]
            and sha256(path) == asset["digest"][7:],
            f"Size or SHA-256 mismatch: {path.name}")


def source_release(repo, tag, commit, names, preview=False):
    release = api(f"repos/{repo}/releases/tags/{tag}")
    require(release["tag_name"] == tag and not release["draft"]
            and bool(release["published_at"]) and release["prerelease"] == preview,
            f"Source release is not published on the expected channel: {repo}")
    require(tag_commit(repo, tag) == commit, f"Unexpected release commit: {repo}")
    assets = asset_index(release, names)
    return release, assets


def download(repo, tag, assets, destination, names):
    destination.mkdir()
    patterns = [argument for name in sorted(names) for argument in ("--pattern", name)]
    command("gh", "release", "download", tag, "-R", repo,
            "--dir", str(destination), *patterns)
    for name in sorted(names):
        verify_file(destination / name, assets[name])


def verify_manifest_assets(manifest, assets):
    for name, digest in manifest.items():
        require(assets[name]["digest"] == "sha256:" + digest,
                f"Checksum manifest disagrees with GitHub: {name}")


def stage_source(repo, tag, commit, payload_names, destination, preview=False):
    extras = set(TV_FILES.values()) if preview else set()
    release, assets = source_release(
        repo, tag, commit, set(payload_names) | {SUMS} | extras, preview,
    )
    # Only the small TV packages are needed for existing installer discovery.
    # Do not expose TV installer EXEs to legacy desktop All Releases selectors.
    selected = set(TV_FILES) if preview else set(payload_names)
    download(repo, tag, assets, destination, selected | {SUMS} | extras)
    manifest = read_manifest(destination / SUMS, payload_names)
    verify_manifest_assets(manifest, assets)
    for name, checksum in TV_FILES.items() if preview else ():
        specific = read_manifest(destination / checksum, {name})
        require(specific[name] == manifest[name], f"Conflicting TV checksum: {name}")
    return {
        "repository": repo,
        "tag": tag,
        "commit": commit,
        "release_url": release["html_url"],
        "assets": {
            name: {"sha256": assets[name]["digest"][7:], "size": assets[name]["size"]}
            for name in sorted(selected | extras)
        },
    }


def write_checksums(directory, names):
    lines = [f"{sha256(directory / name)}  {name}\n" for name in sorted(names)]
    (directory / SUMS).write_text("".join(lines), encoding="utf-8", newline="\n")


def write_provenance(directory, sources):
    (directory / PROVENANCE).write_text(
        json.dumps({"migration": TAG, "sources": sources}, indent=2, sort_keys=True) + "\n",
        encoding="utf-8", newline="\n",
    )


def stage_all(root, mobile_commit):
    require(re.fullmatch(r"[a-f0-9]{40}", mobile_commit), "Expected full mobile commit SHA")
    tree = api(f"repos/{MOBILE}/git/commits/{mobile_commit}")["tree"]["sha"]
    require(tree == MOBILE_TESTED_TREE, "Mobile source is not the qualified 2.0.0 tree")
    desktop, phone, preview, stable = [root / name for name in
                                        ("desktop", "phone", "preview", "stable")]
    # Verify all sources before downloading any large artifact.
    source_release(MOBILE, TAG, mobile_commit, MOBILE_FILES | {SUMS})
    source_release(DESKTOP, TAG, DESKTOP_SOURCE, DESKTOP_FILES | {SUMS})
    source_release(TV, PREVIEW, TV_SOURCE, TV_SOURCE_FILES | {SUMS} | set(TV_FILES.values()), True)
    mobile = stage_source(MOBILE, TAG, mobile_commit, MOBILE_FILES, phone)
    pc = stage_source(DESKTOP, TAG, DESKTOP_SOURCE, DESKTOP_FILES, desktop)
    tv = stage_source(TV, PREVIEW, TV_SOURCE, TV_SOURCE_FILES, preview, True)
    stable.mkdir()
    for directory, names in ((desktop, DESKTOP_FILES), (phone, MOBILE_FILES)):
        for name in names:
            shutil.move(directory / name, stable / name)
    write_checksums(stable, DESKTOP_FILES | MOBILE_FILES)
    write_provenance(stable, [pc, mobile])
    write_checksums(preview, TV_FILES)
    write_provenance(preview, [tv])
    return stable, preview


def verify_android_signatures(directory, scratch, build_tools):
    """Preserve the original APK identity and certificate, not a new signing key."""
    baseline = "Starlit-Android-arm64-v8a-1.34.0.apk"
    baseline_sha = "703a83c169161d3b31df5207d206ffc34c38123602cb1eaca84a2716fe242d11"
    command("gh", "release", "download", "v1.34.0", "-R", LEGACY,
            "--pattern", baseline, "--dir", str(scratch))
    old = scratch / baseline
    require(sha256(old) == baseline_sha, "Original signing anchor digest mismatch")

    def certificate(apk):
        output = command(str(build_tools / "apksigner"), "verify", "--print-certs", str(apk))
        matches = re.findall(r"^Signer #[0-9]+ certificate SHA-256 digest: ([a-fA-F0-9]{64})$",
                             output, re.MULTILINE)
        require(len(matches) == 1, "Expected exactly one verified APK certificate")
        return matches[0].lower()

    expected = certificate(old)
    for abi in ABIS:
        apk = directory / f"Starlit-Android-{abi}-{VERSION}.apk"
        require(certificate(apk) == expected, f"Android certificate changed: {abi}")
        badging = command(str(build_tools / "aapt"), "dump", "badging", str(apk))
        require("package: name='com.starlit.app' versionCode='20000' versionName='2.0.0'" in badging
                and f"'{abi}'" in badging, f"Unexpected Android package identity: {abi}")
