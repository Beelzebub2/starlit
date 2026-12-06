# Migrating existing Starlit installations to 2.0.0

The final legacy release is a compatibility mirror of the independently published
2.0.0 desktop and Android packages. Existing supported in-app updaters discover
it at their original release endpoint and install the same binaries as the new
repositories. There is no extra intermediate application update.

- [Desktop releases](https://github.com/starlit-tv/starlit-desktop/releases)
- [Mobile releases](https://github.com/starlit-tv/starlit-mobile/releases)
- [TV releases and installer](https://github.com/starlit-tv/starlit-tv/releases)

The packages preserve existing installation identities. Android retains its original
signing certificate and increases its version code to 20000. Do not uninstall an
existing installation to migrate. Store-managed installations continue to use their
store; Android TV and iOS are outside this in-app update bridge. Flatpak bundles
retain their documented manual update procedure.

The matching legacy TV developer preview mirrors the WGT and IPK and their exact
package checksums. Existing TV installers select the preview matching the stable
legacy tag. The legacy TV installer does not update itself automatically; install
the official new installer from the TV repository or the new Windows setup
option if needed. TV packages require the normal developer-mode pairing or signing.
The preview does not become a stable device-accepted release, and old stable-only
TV update checkers do not discover it automatically.

## Publisher and provenance

After all three canonical releases are published, dispatch the legacy
`standalone-update-migration.yml` workflow on Dev with the exact reviewed
legacy Dev commit and the published mobile source SHA. It verifies the immutable
desktop and TV commits and the tested mobile source tree, compares the GitHub
asset digests with the published checksum manifests and downloaded bytes,
and verifies all four Android APK identities and original signing certificate.
The workflow stages complete drafts before publishing the TV preview and then
the stable migration release. It does not rebuild or resign upstream packages.

The legacy tag identifies the migration publisher, not the application source.
Each release includes `SOURCE-PROVENANCE.json` with the original release links,
commit IDs, and hashes for the copied files. Existing releases and mismatched
assets must never be replaced. A retry may resume a matching incomplete draft.

The original monolithic release builder is not used for this migration. Future
application updates belong to the separate repositories.
