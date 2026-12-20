# BoardUI design adaptation

Reference: https://www.boardui.com/installation

## Compatibility check (2026-12-20)

| | BoardUI | HeDesk-v1 |
|---|---|---|
| React | 19 | 19.0.0 ✅ |
| Tailwind | v4 (`@theme` tokens, CSS-first) | 3.4.17 (JS config, CRA + craco) ❌ |
| Extra deps | react-aria-components, @remixicon/react, tailwind-merge | Radix + lucide-react (tailwind-merge already present) |
| Font | Inter via `--font-inter` | now Inter (Google Fonts) |

BoardUI's CLI (`npx boardui init/add`), MCP server and agent skill were
**not run**: they would write Tailwind v4 `@theme` CSS and React Aria
components into a Tailwind v3 / Radix codebase and break the Emergent
build. No new dependencies were added.

## What was adapted manually

- Tokens (`src/index.css`): Inter, slate/blue palette (BoardUI slate-200
  `#ebeff5`, blue-400 `#3392ff`), 10px control radius, soft 6%/10%
  shadow recipes (`--shadow-card/sm/md/lg/sidebar/nav-selected/dropdown`),
  blue focus ring, thin slate scrollbars.
- Tailwind theme (`tailwind.config.js`): Inter font family, BoardUI
  shadow scale (`shadow-card`, `shadow-sidebar`, `shadow-nav-selected`,
  `shadow-dropdown`, softer sm–xl), `rounded-2lg` (10px) and
  `rounded-2.5xl` (20px), slate-200/blue-400 overrides.
- Primitives (`src/components/ui/`): button (blue gradient primary,
  white outline, slate secondary), card, input, badge, tabs, table —
  BoardUI surfaces on the existing Radix/shadcn APIs, so no call sites
  changed.
- App shell (`src/components/AppLayout.jsx`): sidebar elevation shadow,
  selected-nav ring, 13.5px nav text, 18px icons, search field card.
- Helpers: `.board-card`, `.board-panel`, `.board-input`, `.board-label`,
  `.board-table` component classes for clinic/hospital screens.

## Future migration

A real BoardUI install needs Tailwind v4 first (CRA/craco → Vite or
Next, `@tailwindcss/postcss`, CSS-first theme). Do that as its own
migration, then `npx boardui init` can replace these manual tokens.
