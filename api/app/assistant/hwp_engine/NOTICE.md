# Vendored binary HWP editor

Source: https://github.com/nathankim0/easy-hwp
Revision: 039b7d0926b867b0a21ca7b3113666fef5c56897

`cell-patch.mjs` contains the original raw patch implementation plus a documented
application extension `blackenFilledCells`, which clones character styles with
only the text color set to black. Original style definitions are retained.
`cell-inspect.mjs` is the original table inspection helper (extension renamed).
Both are MIT licensed; see LICENSE. Retained dependencies:

- rhwp: MIT, Edward Kim; see vendor/rhwp/LICENSE. Used for reading only.
- SheetJS cfb: Apache-2.0; see vendor/cfb/LICENSE. Optional container fallback.

The application wrapper `fill.mjs` edits an isolated copy of a hash-pinned public
template and verifies all six tables, cell merges, every target and every
untouched cell. No Hancom program, browser automation, network or conversion is
used in this path. Rendering still needs visual inspection; structural validation
does not prove pagination fidelity.
