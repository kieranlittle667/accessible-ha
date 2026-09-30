# Mac permissions

There are three different prompts you might see. They don't all mean the same
thing:

- **Local Network** lets the app connect to Home Assistant on your LAN.
- **Keychain** lets it read or update your saved Home Assistant token.
- **Gatekeeper** checks whether macOS trusts the downloaded app's publisher.

## Why Local Network keeps asking

This isn't because the app is written in Python. Apple uses the code signature
and executable identity to associate network permission with an app. Unsigned
or ad-hoc builds can lose that association when rebuilt. Our self-signed local
certificate keeps a consistent signer, but Apple only documents reliable
tracking with an Apple-issued signing identity. It isn't safe to promise that
our certificate will stop repeated prompts.

The app already has a fixed bundle ID and a Local Network usage description.
It also uses a recent PyInstaller, which gives each built executable an
appropriate UUID. Adding another permission string or changing language
wouldn't solve the underlying identity problem.

On a Mac with this problem:

1. Quit accessible-ha and keep one installed copy in Applications or
   `~/Applications`. Make sure your Dock shortcut opens that copy.
2. Open **System Settings > Privacy & Security > Local Network** and allow
   accessible-ha. Reopen the app and try connecting again.
3. Check whether the prompt happens on every launch of the same build, or only
   after an update. Include that distinction and your macOS version in a report.

These steps help diagnose it; they don't guarantee a fix. Apple fixed several
Local Network bugs in macOS 15.1, so update first if you're still on 15.0.

## What can be done without paying Apple?

For your own use, running the source app from Terminal is a practical option:
activate the virtual environment and run `python -m accessible_ha`. Apple
exempts command-line programs started from Terminal or SSH, including their
child processes, from this particular network permission. That doesn't turn
the Finder-launched app into a trusted, notarised distribution, and Keychain
permissions are separate.

A free Xcode Personal Team is also available for personal development and
testing. It isn't a replacement for Developer ID distribution. I haven't
verified it with this packaged app, so it isn't offered as a tested fix.

For a normal public Mac download with Apple's distribution identity and
notarisation, Developer ID requires Apple Developer Program membership. Even
then, users still have to grant Local Network access the first time. Signing
helps macOS recognise subsequent versions; it doesn't remove the permission.

We can keep the current free signing arrangement, but repeated prompts remain
a known limitation. We won't run the app as root or disable system-wide privacy
checks to avoid a prompt.

The app's Ed25519 update signatures are independent of all this and don't
require a paid certificate.

## Sources

- [Apple: Understanding local network privacy](https://developer.apple.com/documentation/technotes/tn3179-understanding-local-network-privacy)
- [Apple: Code-signing requirements and app identity](https://developer.apple.com/documentation/technotes/tn3127-inside-code-signing-requirements)
- [Apple: Free development and programme membership](https://developer.apple.com/support/compare-memberships/)
- [Apple: Developer ID](https://developer.apple.com/developer-id/)
- [PyInstaller: executable UUID fix](https://pyinstaller.org/en/v6.17.0/CHANGES.html)

Checked on 30 September 2026. The reported repeated prompt still needs testing
on the affected Mac; this review was carried out on Windows.
