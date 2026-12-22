# UniQ design tokens (21 Dec 2026)

Rule: solid base, ONE unexpected accent, no gradients/glass/glow.
Source synthesis: Instagram saved folders (Website development + Ai) —
one accent colour (@uxui_shrut), one signature interaction only
(React Bits / 21st.dev style), subtle motion, Lighthouse after.

## Colour
- paper  #F7F3EC  warm solid base
- card   #FFFFFF
- ink    #1C1917 / soft #44403C / faint #78716C
- line   #E4DCCF / strong #C8BBA3
- accent #BC3F12  persimmon (the one unexpected colour; token name `blue`)
- accent-deep #9A3412, accent-wash #FDECE4
- functional only: green #166534, amber #92400E, red #991B1B

## Type
- Display: Fraunces (serif), tight leading, sentence case headlines
- UI/body: Inter, 14–15px, 1.6–1.8 line-height
- Eyebrow: 12px uppercase, 0.14em tracking, accent

## Shape & spacing
- Radius: 6px controls, 8px panels. No pills except step chips.
- Borders: 1px line token. Shadow: 0 1px 2px rgba(28,25,23,.05) only.
- Grid: 1120px shell, 24px gutters, 8px spacing scale.

## Motion
- One signature: accent underline draws under hero promise on load.
- Else: 200–300ms colour/opacity transitions, wizard step slide.
- prefers-reduced-motion disables all.

## Never
Gradients, frosted glass, glow, indigo/violet/cyan trio, generic
"genuinely fit / unlock / seamless" copy, localhost instructions in UI.
