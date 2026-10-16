# Qt licence source record

The Linux CartoVox bundle installs these reviewed, unmodified licence texts at
`_internal/third-party-licenses/qt/`:

| File | Canonical source | Retrieved | SHA-256 |
|---|---|---|---|
| `GPL-3.0.txt` | <https://www.gnu.org/licenses/gpl-3.0.txt> | 21 September 2026 | `3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986` |
| `LGPL-3.0.txt` | <https://www.gnu.org/licenses/lgpl-3.0.txt> | 21 September 2026 | `e3a994d82e644b03a792a930f574002658412f62407f5fee083f2555c5f23118` |

The PySide6 wheel metadata declares `LGPL-3.0-only OR GPL-2.0-only OR
GPL-3.0-only`, but the 6.9.1, 6.9.3 and 6.12.0 wheels do not contain the full licence files. The
release verifier compares the two bundled files byte for byte with these
source-controlled copies.
