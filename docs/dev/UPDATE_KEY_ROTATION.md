# Rotating the update signing key

The desktop updater and the Unlocked client installer in Play trust the Ed25519 public key in
`app/electron/updates/update-public-key.pem` and an optional second public key in
`app/electron/updates/update-public-key-next.pem`. A signature from either bundled key is
sufficient. Feeds retain one signature in the existing format, so a build signed with the
current key can carry both public keys and reach existing installs. Artifact size, SHA-256,
version and HTTPS origin checks keep their existing rules.

## Planned rotation

1. Prepare a replacement key separately and keep its private half in protected offline storage.
   Put only its Ed25519 SPKI public PEM in `update-public-key-next.pem`.
2. Sign a bridge release with the current key. In a packaged test, check both public files in the
   app ASAR and the frozen backend. Check an update from an existing build and validate offers
   for both the desktop app and Unlocked with controlled feeds signed by each key.
3. Once users have had time to install the bridge, switch the protected signing configuration
   (`NUCLEUS_UPDATE_SIGNING_KEY`) for all stable, preview and Unlocked feed publishing jobs.
   Old-key-only installs need the bridge or a trusted, platform-signed fresh installer once
   the feed switches.
4. Ship a release that places the replacement public key in `update-public-key.pem` and removes
   `update-public-key-next.pem`. Verify it rejects old signatures. Until users install that
   release, any build carrying the retired key can still accept signatures made with it.

## Lost or exposed key

If no installed build trusts a usable replacement and the current private key is lost,
automatic recovery cannot authenticate an update. Distribute a fresh platform-signed installer
through an independently trusted channel. If the key is exposed, revoke access to publishing
infrastructure, restore control of the feed, and distribute a build that drops the exposed
key. Treat old-key-only installations as requiring trusted out-of-band recovery. Keep the
replacement private key outside the repository. The app's feed key and the OS installer
signing identities have separate lifecycles.
