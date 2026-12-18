# Licensing and attribution

The [MIT license](LICENSE) covers original LayerPass software and its associated
text documentation. Third-party code retains its own notices and terms.
The film, subtitles, stills, evidence recordings and third-party marks are
not relicensed under this software grant. These materials document the project;
no blanket right to reuse the media or endorsement by a network is implied.

## QR code generation

`vendor/qrcodegen.py` is Project Nayuki’s QR Code generator 1.8.0, included
unmodified under the MIT license reproduced in that file. Source: [upstream
tag](https://github.com/nayuki/QR-Code-generator/blob/v1.8.0/python/qrcodegen.py)
and [Python release](https://pypi.org/project/qrcodegen/1.8.0/).

- Wheel SHA-256: `06bf87021bc351f1c6e722ac67db8a059c4fe27bbfbca39ed7a9a2364abdd7a6`
- Module SHA-256: `b089855caf16185c61421ea4927c1b213cf9468940d71fa8ab11ef83662dcc84`

`docs/practice-qr.js` is a fixed-format encoder for the simulator’s practice
strings only. Its layout was checked against the same MIT-licensed project;
the source retains the Project Nayuki notice. The merchant application uses
the full Python encoder, not the restricted practice encoder.

## Optional software

The application and core unit tests require no package downloads. [Browser
tests](VERIFICATION.md) optionally use Playwright, Pillow and ZXing-C++.
Their packages and browser binaries are not redistributed. A Fiber node is
required for the separate merchant mode; no node binary or wallet is bundled.
