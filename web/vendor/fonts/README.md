# Dashboard type

Atlas Studio ships with **no webfont request**. The interface used to pull
Cinzel, Inter and Newsreader from Google Fonts on every launch, which meant a
third party learned each time the app was opened, and a machine with no network
waited on a stylesheet that would never arrive. Neither is acceptable for an
application whose whole claim is that it runs locally.

Without those faces the dashboard uses the next entry in each stack — Georgia
for display type, the platform UI sans for everything else. Layout is
unaffected: the stacks are metric-compatible enough that nothing reflows.

## Restoring the intended type

Both faces are SIL Open Font License and redistributable. Drop the `.woff2`
files here:

| role | file | source |
|---|---|---|
| display (headings, the wordmark) | `Cinzel-Regular.woff2`, `Cinzel-SemiBold.woff2` | <https://github.com/NDISCOVER/Cinzel> |
| body (everything else) | `Inter-Regular.woff2`, `Inter-Medium.woff2`, `Inter-SemiBold.woff2` | <https://github.com/rsms/inter> |
| optional serif | `Newsreader-Regular.woff2` | <https://github.com/productiontype/Newsreader> |

Then add this to the top of `web/styles.css`:

```css
@font-face {
  font-family: 'Cinzel';
  src: url('vendor/fonts/Cinzel-Regular.woff2') format('woff2');
  font-weight: 500;
  font-display: swap;
}
@font-face {
  font-family: 'Cinzel';
  src: url('vendor/fonts/Cinzel-SemiBold.woff2') format('woff2');
  font-weight: 600;
  font-display: swap;
}
@font-face {
  font-family: 'Inter';
  src: url('vendor/fonts/Inter-Regular.woff2') format('woff2');
  font-weight: 400;
  font-display: swap;
}
```

…and the matching rules for the remaining weights. The stacks in
`styles.css` already name these families first, so nothing else changes.

The rules are deliberately **not** included by default: a `@font-face` pointing
at a file that is not there produces a 404 on every page load, and shipping a
guaranteed failed request to say "these fonts are optional" is worse than
saying it here.

This is the same arrangement as `assets/fonts/README.md`, which covers the
TrueType faces used to letter the atlas plates. Fetching a font is a download,
and that is the author's call rather than the generator's.
