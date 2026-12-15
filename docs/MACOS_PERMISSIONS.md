# Mac permissions

- **Local Network** lets accessible-ha connect to Home Assistant on your network.
- **Keychain** controls access to your saved Home Assistant credentials.
- **Gatekeeper** checks the publisher and integrity of a downloaded app.

macOS uses the app's signing identity to recognise it across updates. When you
switch from the earlier locally signed build to the Developer ID download,
macOS may ask for access again. Signing doesn't grant permissions automatically.

## If Local Network keeps asking

1. Quit accessible-ha. Keep one copy in `/Applications` or `~/Applications`.
   Check that any Dock shortcut opens that copy.
2. Open **System Settings > Privacy & Security > Local Network** and allow
   accessible-ha. Reopen the app and try connecting again.
3. If it still asks, check whether this happens every time you open the same
   copy or only after updates. Include that detail and your macOS version in
   a report. Leave out your server address and credentials.

For a manual installation, [choose the Mac ZIP](guide.md#macos) for your
processor. Releases before 0.4.7 use the original local certificate.
Local development builds may have a different identity each time you build.
Repeated prompts still need testing on affected Macs.

See Apple's guides to [local network privacy](https://developer.apple.com/documentation/technotes/tn3179-understanding-local-network-privacy)
and [app identity](https://developer.apple.com/documentation/technotes/tn3127-inside-code-signing-requirements).
