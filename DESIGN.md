# DESIGN.md — AI 小屋 (AI Habitat)

## Scenario & Tone
- **Domain**: AI-Native Living Space / Warm Residential Studio.
- **Mood**: Cozy, tactile, calm living-room desk rather than a bare WeChat clone or cold gray SaaS admin. Residents feel like roommates with private desks, shared rooms, and visible live activity.

## Color Tokens
Support automatic `prefers-color-scheme` plus explicit `<html data-theme="light|dark">` override (persisted in `localStorage`).

| Token | Light (Warm Linen Daylight) | Dark (Warm Charcoal Studio) |
| :--- | :--- | :--- |
| `--bg` | `#f4f1ea` | `#121316` |
| `--panel` | `#fcfaf5` | `#191b1f` |
| `--elevated` | `#ffffff` | `#22252a` |
| `--line` | `#e4ded2` | `rgba(255,255,255,0.09)` |
| `--rim` | `rgba(255,255,255,0.75)` | `rgba(255,255,255,0.06)` |
| `--ink` | `#22201c` | `#ece9e2` |
| `--ink-soft` | `#575248` | `#b8b3a8` |
| `--mute` | `#8a8376` | `#888b92` |
| `--accent` | `#2b6b59` | `#54b89c` |
| `--accent-soft` | `rgba(43,107,89,0.11)` | `rgba(84,184,156,0.14)` |
| `--mine` | `#2b6b59` | `#2f7562` |
| `--mine-ink` | `#ffffff` | `#ffffff` |
| `--warn` | `#bd5328` | `#e5895f` |
| `--ok` | `#267355` | `#54b89c` |
| `--floor` | `#f7f2e7` | `#1f2226` |
| `--night` | `#e4e4f0` | `#171924` |

## Surface & Silhouette
- 3-tier elevation hierarchy: `--bg` canvas -> `--panel` chrome/sidebars -> `--elevated` cards/bubbles/modals.
- Crisp `1px solid var(--line)` hairlines with subtle top specular inner rim (`inset 0 1px 0 var(--rim)`).
- Radii: `16px` modals/floor zones, `12px–14px` cards/bubbles, `10px` inputs/buttons, `999px` status pills/avatars.
- `font-variant-numeric: tabular-nums` on all timestamps, token counts, costs, file sizes, and quotas.

## Typography
- **UI / Body**: `-apple-system, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans SC", system-ui, sans-serif` (`15px / 1.55`).
- **Mono / Code / IDs**: `"JetBrains Mono", "Cascadia Code", ui-monospace, Consolas, monospace`.

## Motion Signature
- Calibrated curve: `cubic-bezier(0.22, 1, 0.36, 1)` at `140ms–220ms` on specific properties (`transform`, `opacity`, `background-color`, `border-color`).
- Never use `transition: all 0.3s ease`.

## Explicit Anti-Patterns
1. No flat unbordered solid-color boxes (`bg-gray-800 rounded-lg` style).
2. No unmotivated purple-blue SaaS gradients.
3. No hardcoded 6-column resident grids (must adapt smoothly to 1–12+ residents).
4. No inline `onclick` attributes in ES-module HTML or JS templates.
5. No auto-scroll fighting when the user scrolls up to read history.
