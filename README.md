# SeaClear

Seabed depth maps for fishing and diving, built on Mapbox GL JS.

- `index.html` - the site (static, no build step). Served by GitHub Pages.
- `data/` - PG2016 (WA) depth grid, terrain tiles and contours that the page colours in the browser.
- Hosted layers (NT depth, contours and survey outlines) come from Mapbox tilesets in the `calvoss` account.
- `scripts/` - processing: BAG/GeoTIFF -> shaded depth tilesets, contours, survey outlines. `src.html` + `build.py` rebuild the page.

## Map

- Top left: menu and current area. Left rail: Select area (country, state, area, with survey details), Map layers, Base map, and the survey quality filter. Bottom left: map configuration (depth colours, shading, contours, display mode, 3D exaggeration) and the coordinates readout.
- Top right: account (sign-in and billing are placeholders until identity management and payments are set up). Right tool bar: move, zoom, north, 3D, measure, depth profile, coordinates, mini map.
- Planning mode (calendar button on the tool bar): the mini map is replaced by a conditions panel for the map centre or a tapped spot, with a 7-day tide curve, swell bars, wind arrows and current, plus a day and hour picker. Data is from the Open-Meteo marine and forecast APIs (free for non-commercial use, CC BY 4.0). The tide is Open-Meteo's modelled sea level, which is approximate near the coast, until FES2022 tide predictions are added.
- Planning mode weather map: Wind, Waves, Swell or Currents (picked from the bar at the top of the map) as a colour field with animated particles showing direction, following the panel's day and hour. It is drawn in the browser (no tilesets, no build job): the page asks Open-Meteo's forecast and marine APIs for a lattice of points over the visible area (about 14 cells across, spacing 0.1° to 4° depending on zoom), caches each point's 7-day hourly forecast, interpolates it smoothly (bicubic, bilinear at the coast) and paints the field as a Mapbox image source plus a particle canvas over the map. Panning fetches only new lattice points; changing the day, hour or layer type needs no new request unless Waves/Swell has not been loaded yet. Each lattice point counts as one Open-Meteo call (free tier: 10,000 calls a day per IP, non-commercial use; a paid API key is needed once SeaClear charges).
- Depth colours: **Dive** (default) is the QGIS bathymetry colour ramp, 1 m discrete bands from 0 m to deeper than 34 m with land above 0 m in black. **Fish** uses the same colours in 5 m bands. **Custom** shows the editor (starting palette, depth span, stepped bands, colour stops). Contours default to 1 m.
- PG2016 is drawn at its native 5 m with nearest-neighbour resampling, so each survey cell shows as a square as in QGIS. The grid is split into 1024 px canvases so it stays inside phone texture limits.
- 3D: a see-through sea surface sits at 0 m (the survey datum) so the seabed can be judged against the water line. Toggle and opacity are under Map configuration > 3D seabed.
- Survey bathymetry only shows once an area is chosen. Areas are presets in `REGIONS` and surveys in `SURVEYS` in `scripts/src.html`; add entries there to extend them.
- Marine parks: set `MARINE_PARKS` in `scripts/src.html` once a boundary tileset exists.

Survey quality stars come from grid resolution: 5 m or better 5 stars, 5 to 10 m 4, 10 to 30 m 3, 30 to 50 m 2, coarser than 50 m 1.

## Processing rules

- Hillshade is applied to bathymetry only (below sea level). Nothing above sea level is hillshaded.

Depths are relative to each survey's vertical datum and are not for navigation.
