# CLIX website (3D prototype)

Landing page for CLIX with a metal film reel built entirely in code (three.js, no 3D model files),
following the "Build 3D websites that run live" guide: geometry from code in real millimetres,
physical metal materials, a studio baked into the environment, a scroll-driven camera script,
an exploded view, hold-to-roll with Web Audio sound, blueprint mode, and bloom/ACES/grain.

## Files
- `index.html`: the page and all section text
- `css/site.css`: layout and colours
- `js/engine.js`: the 3D engine (one plain three.js class; works unchanged inside Next.js)
- `js/page.js`: the camera script (CUES), scroll blending, the CLIX Experience demo
- `brand/`: CLIX logo set (emblem, wordmark, reel mark) as SVG

## Run locally
ES modules need a web server (opening the file directly will not work):

    cd website
    python -m http.server 8000

Then open http://localhost:8000

## Change the camera
Each section has a `data-cue` name. Its shot lives in `CUES` in `js/page.js`:
`tx/ty/tz` = what the camera looks at (mm), `frame` = how many mm fit on screen,
`el/az` = camera angle, `off` = slide the scene left (-) or right (+) of the text.

## Next step: Next.js
Move `engine.js` in as-is, put the sections into components, and mount the engine
in a client component with one fixed `<canvas>` behind the content.
