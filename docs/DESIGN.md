# Design notes

The app follows the system light/dark setting at first and remembers the visitor's choice from the toggle in the top bar.

## Layout
Three columns on desktop: step rail 264 px, work area (content max 880 px), release-check panel 336 px. Top bar 56 px with a frosted-glass surface. Below 1180 px the panel drops under the content; below 820 px the rail becomes a horizontal stepper. A faint two-colour glow sits behind everything and drifts slowly.

## Tokens
| Role | Light | Dark |
|---|---|---|
| Canvas / surface / sunken | `#F3F5FA` / `#FFFFFF` / `#F7F8FC` | `#0A0E18` / `#121827` / `#0E1320` |
| Ink / muted / faint | `#18202F` / `#566277` / `#8590A3` | `#E8ECF5` / `#9AA6BB` / `#6F7B91` |
| Line / strong line | `#E3E7EE` / `#CBD2DD` | `#222B3E` / `#323E57` |
| Accent / strong / soft | `#3D5CF5` / `#2C46D4` / `#EDF0FE` | `#7D93FF` / `#A6B5FF` / 14% accent |
| Button fill (top / bottom of gradient) | `#5472FF` / `#3D5CF5` | `#6079FF` / `#4A63F0` |
| Success text / soft | `#0C7A4A` / `#E7F6EE` | `#4FDC9C` / 12% green |
| Danger text / soft | `#B3261E` / `#FDECEA` | `#FF8F86` / 12% red |
| Warning text / soft | `#8F5500` / `#FFF3D9` | `#F6C04F` / 12% amber |
| Code surface / text | `#121826` / `#D9E1F2` | `#080C15` / `#D9E1F2` |
| Radius | 6 (tags), 9 (buttons, inputs), 14 (sheets) | same |

Type: **Geist** for everything, **Geist Mono** for identifiers, paths, evidence references and code. Page title 27/1.2 semibold, section title 15 semibold, body 14/1.55, small 12.5. Sentence case throughout.

## Components
Primary (gradient with a sheen on hover), secondary and quiet buttons; theme toggle; status chip (dot plus text, never colour alone); evidence chip (clickable, struck through when the section was removed); callouts (info, success, warning, danger); selectable dataset row; model picker (two cards with a ready or needs-setup chip) and a chip per model in the top bar; Fix panel with one button per model and a change list (added citations in green, removed in red strike); endpoint card with field-mapping table; pipeline diagram; safeguard-lab presets and filterable picker; stepper node (todo, current, done, blocked, retest, locked); release-check row; production-path timeline; code block with syntax colours; toast; evidence and confirm dialogs.

## Motion
Each step rises in (header, card, footer, 70 ms apart). Completed rail steps pop and draw their tick while the progress line fills. The pipeline diagram has dots flowing between nodes, faster while Gemini works. Test results reveal row by row with ticks drawing and numbers counting up. Approval fires confetti and pulses the release panel. The theme switch is a circular reveal from the toggle. Ambient motion is limited to the background glow and a slow pulse on the current step. All of it stops for visitors who ask their system to reduce motion.
