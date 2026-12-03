# GlassBox design

## Idea
A glass box: nothing about a decision is hidden. The landing page shows the ledger itself:
every decision on record is a cell in a dark field, placed by how risky the applicant looked
(left to right) and how sure the engine was (bottom to top). A verification scan keeps sweeping
the field the way `verify_chain()` re-hashes it; outcomes that came back wrong glow red where they
sit. Hover any cell to read that decision, click it to open its full record.

## Two surfaces
- **Landing (`#/`)** persuades. One dark field, slow pacing, a scroll story in four acts:
  open a real decision stage by stage (pinned scroll), watch it learn (charts draw in), try to
  rewrite history (the hash chain cracks), then real cases from the ledger.
- **Workspace (every other route)** is a tool. The chrome holds no colour; the accent marks the one
  main data element on a screen; good / warning / critical appear only for state, always with a label.

## Tokens
| Role | Value | Use |
|---|---|---|
| ground | `#07090D` | page |
| surface | `#0D1117` | panels, chart surface |
| raised | `#141A23` | hover, inputs, selected |
| rule / rule-2 | `#1A212C` / `#252E3B` | edges |
| ink / soft / dim | `#ECEFF3` / `#A2ABB9` / `#77808F` | text |
| glass (accent) | `#9CC3FF` | primary action, the scan, focus |
| good / warning / critical | `#0AAC23` / `#FBB315` / `#EB6263` | state only, never a series |
| series 1 / 2 | `#338CED` / `#E76624` | learning vs static (validated on `#0D1117`) |

## Type
- **Instrument Serif** for display: wordmark, headings, headline figures.
- **Geist** for the interface, **Geist Mono** for hashes, IDs and code.

## Motion
- Lenis smooth scroll driven by the GSAP ticker; ScrollTrigger entrances staggered 70 ms, rising 24 px.
- Headline words rise out of a mask (SplitText). Figures roll like an odometer. Hashes and IDs
  resolve out of noise. Cards catch a faint glass light under the cursor; primary buttons are magnetic.
- Landing signature: cells drop into the field in ledger order, then the scan sweeps.
- Everything has a `prefers-reduced-motion` fallback (static render, no smooth scroll).

## House rules
No eyebrow labels over headings, no index numbering, no gradient buttons, no icons in tinted
squares, no frosted-glass navigation, no sparklines on KPIs. Two typefaces plus a mono for data.
