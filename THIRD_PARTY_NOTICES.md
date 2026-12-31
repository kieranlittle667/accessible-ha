# Third-party notices

accessible-ha packages open-source Python libraries and, in release builds, a
Python runtime. Their licences are included with their installed package
metadata inside the application bundle where supplied by the projects.

## Prism

[Prism](https://github.com/ethindp/prism), installed from the `prismatoid`
Python package, provides screen-reader speech and braille integration. Prism is licensed under the Mozilla Public License 2.0.
Its package metadata includes the MPL 2.0 text, notices, and applicable
third-party licence texts in the frozen application.

## Other principal dependencies

- [Home Assistant](https://www.home-assistant.io/) supplies the APIs with
  which this independent client communicates. Home Assistant is licensed
  under Apache License 2.0.
- [wxPython](https://wxpython.org/) provides the native GUI and is distributed
  under the wxWindows Library Licence.
- [websocket-client](https://github.com/websocket-client/websocket-client)
  provides WebSocket transport and is licensed under Apache License 2.0.
- [PyYAML](https://pyyaml.org/) reads and writes YAML in Developer tools. It is
  licensed under the MIT License. Its binary wheels include LibYAML, which is
  also under the MIT License.
- [keyring](https://github.com/jaraco/keyring) provides operating-system vault
  integration and is licensed under the MIT License.
- [certifi](https://github.com/certifi/python-certifi) supplies the trusted
  certificate authorities in the macOS and Linux apps. It is licensed under the
  Mozilla Public License 2.0.
- [PyObjC](https://pyobjc.readthedocs.io/) provides the macOS Cocoa bridge and is
  licensed under the MIT License.
- [cryptography](https://cryptography.io/) verifies Ed25519 update signatures.
  It is dual-licensed under Apache License 2.0 and the BSD 3-Clause License.
  Its Apache/BSD licence files are included in its package metadata inside the
  app. Binary wheels also bundle OpenSSL.
- [CFFI](https://cffi.readthedocs.io/) supports native library integration and is
  licensed under the MIT License.
- [PyInstaller](https://pyinstaller.org/) creates release bundles and is
  licensed under GPL 2.0 with an exception permitting distribution of bundled
  applications.

This summary is informational. The licence files and package metadata shipped
with a release are authoritative. A generated dependency inventory can be
reviewed during the release audit described in `docs/RELEASING.md`.

Home Assistant and associated marks belong to their respective owners.
accessible-ha is an independent project and is not affiliated with or
endorsed by the Open Home Foundation or Nabu Casa.

## Python and bundled dependency notices

The package builders include `PYTHON-LICENSE.txt` and `PYTHON-THIRD-PARTY.txt`.
These are unmodified copies of `LICENSE` and `Doc/license.rst` from
[CPython v3.14.7](https://github.com/python/cpython/tree/v3.14.7), matching the
release runtime in `.python-version`. Update them when changing that runtime.
The second file keeps the upstream reStructuredText format and includes
Python's third-party acknowledgements.

Keyring's dependency metadata is collected recursively. Windows additionally
includes pywin32-ctypes metadata; Mac builds include both Cocoa and PyObjC core
metadata through recursive collection. These carry the licence files provided
by those packages. A dependency inventory is still needed to check native
components whose notices or source obligations aren't covered by wheel metadata.

Releases before 0.2.4 don't include all of these notices. The Windows downloads
for 0.1.0 to 0.1.8 have been removed.
