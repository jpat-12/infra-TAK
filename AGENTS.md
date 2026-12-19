# AGENTS.md

Notes for AI coding agents (and people) changing the infra-TAK console's web UI.
Architecture, ports and modules: ARCHITECTURE.md and docs/. Contribution rules: CONTRIBUTING.md.

## Mobile viewing

Operators open the console from a phone: on a Setup-AP box the phone is often the only
screen there is. Every UI change has to work at phone width, not only on a desktop.

### How the console handles phones
- There is ONE breakpoint: `@media (max-width: 900px)` in `templates/base.html`. Below it the
  sidebar becomes the hamburger menu and the page is a single column. Put phone rules in a
  `max-width: 900px` block (shared rules in base.html, page-only rules in that page's
  `page_css`). Don't add a second breakpoint.
- base.html's phone block also guards every page: inline flex rows wrap, inline
  `grid-template-columns` collapse to one column, tables scroll sideways. A grid declared in a
  page's own CSS class (for example `.form-grid{grid-template-columns:1fr 1fr}`) is NOT covered:
  give it its own `max-width: 900px` rule.
- Use the shared helpers in base.html (`.grid-2`, `.grid-3`, `.grid-auto`, `.btn-row`,
  `.table-wrap`, `.stack-sm`) before writing new layout CSS.
- Desktop (901px and up) must look the same after a phone fix.

### Rules
1. **Fields are 16px on phones.** iPhone Safari zooms the whole page into any input, select or
   textarea whose text is under 16px and stays zoomed after the keyboard closes. base.html sets
   16px below the breakpoint; don't override it with a smaller size or an inline `font-size`.
2. **Tap targets are at least 40px.** Buttons, links that act as buttons, toggles and close (x)
   controls need a 40px-tall (and for icons, 40px-wide) hit area on phones. Keep destructive
   buttons (Power Off, Uninstall, Delete) away from the button next to them.
3. **Nothing is wider than the screen.** No horizontal scrolling of the page at 390px or 320px.
   Long text wraps (`overflow-wrap:anywhere` for hostnames, hashes and keys); wide tables go in
   `.table-wrap`; fixed widths use `max-width:100%`.
4. **Text isn't cut off.** Labels, placeholders and banner or preview text must be readable at
   phone width; avoid `white-space:nowrap` with `overflow:hidden` on anything a person must read.
5. **Previews match the real thing.** If a page previews something that has its own phone rules
   (the custom banner, notice bars), the preview follows the same rules.

### Testing
- Check every page you touched at iPhone width (390x844, Playwright `devices['iPhone 13']`) and
  at 320px, plus the menu opened. Confirm `document.documentElement.scrollWidth` equals the
  viewport width.
- The console runs locally without a TAK stack: point `CONFIG_DIR` at a throwaway folder with an
  `auth.json` holding a test password hash, import `app.py` and run the Flask app on localhost.
  Use synthetic data only.
- Playwright's Chromium does not do Safari's focus zoom. Say so in the PR when a fix depends on
  it, and list a real-iPhone check as unverified until someone does it.

### Pull requests
- Every UI pull request includes **before and after phone screenshots** of each changed page
  (iPhone 13 size), side by side. Screenshots use synthetic data: no real hostnames, IPs,
  callsigns or keys.
- One small fix per pull request, so each can be reviewed and reverted on its own.
