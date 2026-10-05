# axe-core test dependency

Unmodified axe-core 4.13.0 from the cached official npm package:
[axe-core 4.13.0 tarball](https://registry.npmjs.org/axe-core/-/axe-core-4.13.0.tgz).
The cached archive's SHA-512 integrity was verified before extracting these files.

- Archive integrity: `sha512-UzGt8zg7Ny8djbYMhxl2zuEevVa7r2gJjYY5Lwr1xM7+XU2nd6CkIWFTVcCIbAP63vSz71NaVyyuSk9lHKcy0A==`
- `axe.min.js` SHA-256: `c24f097bd2f451d4f933e8bc7d8d539f8672a2ebcb5cc9f9f3eec8ca9470a0c1`
- License: [Mozilla Public License 2.0](LICENSE), retained from the package.
- Upstream documentation and package metadata are retained without modification.

Only tests inject this asset; it is outside `web/` and the frozen application's
data list. No install, network download or production dependency is required by
the gate. To update, verify a new official archive, replace the unmodified files,
review license changes, and update the version/digest in `tests/axe_probe.py`.

The audit checks WCAG 2.0/2.1/2.2 A and AA rules without rule/selector exceptions.
It fails every reported violation and saves the full violation and incomplete
records. Incomplete results require manual review; automated checks do not
establish full accessibility or replace the keyboard/screen-reader journeys.
