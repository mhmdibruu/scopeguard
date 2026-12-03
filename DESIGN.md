# DESIGN.md: "Phone Message Pad"

ScopeGuard looks like the stationery on a busy agency's front desk: cream paper,
black ink, a blue ballpoint, and pink "While you were out" slips that a receptionist
leaves on the PM's desk. It's calm, tactile and a little analogue. The product
promise is "the PM never took the call", and the UI shows that literally: the call
was taken for you and the message is waiting.

## 1. Color

| Token | Hex | Use |
|---|---|---|
| `--paper` | `#F6F1E4` | Page background (warm cream) |
| `--paper-2` | `#EFE7D3` | Recessed areas, input fills, table stripes |
| `--card` | `#FFFDF7` | Cards / sheets sitting on the paper |
| `--rule` | `#DDD2BA` | Hairlines, ruled-paper lines, borders |
| `--ink` | `#1C1A15` | Body text, headings |
| `--ink-2` | `#4B463B` | Secondary text |
| `--ink-3` | `#7C7564` | Labels, meta, placeholders |
| `--blue` | `#1F3FB8` | **Ballpoint blue = the shell.** Top bar, primary buttons, links, focus rings, progress fill, "Quote sent" stamp |
| `--blue-dark` | `#152C85` | Hover/pressed blue |
| `--blue-wash` | `#E6EAF8` | Selected rows, the client's chat bubbles |
| `--pink` | `#F8CDD6` | **Change Orders only.** The "While you were out" slip |
| `--pink-edge` | `#E79AAD` | Slip border / perforation |
| `--pink-ink` | `#8C1D3B` | Text printed on the slip (headings, labels) |
| `--canary` | `#FFE46B` | **Thinking state only** (assistant working). Never decorative |
| `--ok` | `#2E6B3A` | "Completed" dot only |

Rules:
- Pink appears **only** on Change Orders (agency slips; the client's "Your requests" tags while under review). Nothing else may be pink.
- Canary appears **only** while the assistant is working (the "thinking" pill, the listening/thinking indicator).
- Blue is the one action colour. There is one primary (blue) button per region.

## 2. Typography

- **Archivo** (600/700/800): headings, labels, buttons, the slip's printed form text. Labels are uppercase with `letter-spacing: .08em` at 11–12px.
- **Figtree** (400/500/600): body, chat, inputs.
- Numbers use **tabular figures** everywhere (`font-variant-numeric: tabular-nums`): money, hours, percentages, dates.
- Scale: 12 / 14 / 16 (body) / 20 / 28 / 40. Line height 1.5 for body, 1.15 for headings.
- Client-written words (quotes on slips) are set in Figtree italic and wrapped in curly quotes, as if handwritten into the "Message" field.

## 3. Spacing, shape and depth

- 4px base grid: 4, 8, 12, 16, 24, 32, 48.
- Radius: 3px (paper doesn't have big rounded corners). Pills: 999px.
- Cards: `--card` background, 1px `--rule` border, shadow `0 1px 0 var(--rule)`. No heavy shadows.
- Ruled paper: long-text areas (chat transcript, SOW) may carry faint horizontal rules, `repeating-linear-gradient` at 28px using `--rule` at ~35% opacity.
- Slips get a slightly stronger shadow (`0 2px 8px rgba(60,20,30,.12)`), a perforated top edge (a row of paper-coloured dots), and a −0.6° rotation, straightening on hover.

## 4. Components

- **Top bar (shell):** full-width `--blue`, paper-coloured text. Left: the agency name (client page) or the agency name + "Dashboard" (agency side). The ScopeGuard wordmark is small and quiet ("powered by ScopeGuard") on client pages.
- **Buttons:** Archivo 600, 13px, uppercase, `.04em` tracking, 10×16px padding, 3px radius.
  - Primary: `--blue` fill, `--card` text, hover `--blue-dark`.
  - Secondary: transparent, 1px `--ink` border, `--ink` text, hover `--paper-2`.
  - Quiet: text-only `--blue`, underline on hover.
- **Inputs:** `--card` fill, 1px `--rule` border, 3px radius, focus ring 2px `--blue`.
- **While-you-were-out slip (Change Order):** pink card. Printed header "WHILE YOU WERE OUT" in Archivo 800 `--pink-ink`. Form rows: **To**, **From** (client), **Re** (feature), **Date**. A "Message" area with the client's quote in italic. Below a dashed rule: reason, hours × rate = cost (tabular). Checkboxes printed like the real pad ("☐ Telephoned ☑ Wants a change ☐ Will call again"), purely decorative but on-theme. Action: primary **Approve & send quote**. When approved, a rotated blue double-bordered rubber stamp, "QUOTE SENT · $X", lands on the slip.
- **Progress milestone:** task name, a status dot (green Completed / blue In Progress / hollow Pending), a 6px progress track (`--paper-2`) with a `--blue` fill, and a tabular percentage.
- **Request tag (client):** pill. Under review = pink background, `--pink-ink` text. Quote sent = `--blue-wash`, `--blue` text, with the amount. A tag logged during the live call shows an **Undo** quiet button.
- **Thinking pill:** canary pill with three pulsing dots, "Checking your plan…".
- **Chat:** assistant lines on the ruled paper in ink; client lines right-aligned in `--blue-wash` bubbles.

## 5. Motion

- New slip arrives: it drops in from −24px with a slight rotate (300ms, ease-out), then settles.
- The stamp lands with a scale from 1.4 to 1 and a 2° rotate (180ms).
- Everything respects `prefers-reduced-motion` (no movement, only opacity).

## 6. Voice and tone of UI copy

Plain, warm, short. "Your requests", not "Change request ledger". The client page never mentions hours, internal reasons, or prices that haven't been sent.
