# SeaClear

Seabed depth maps for fishing and diving, built on Mapbox GL JS.

- `index.html` - the homepage (static; animated reef hero uses three.js r128 from cdnjs).

## Aquarium

The **Aquarium** tab on the homepage (`index.html#aquarium`) hands the reef scene to the visitor: drag to orbit (shift or right drag pans), scroll or pinch to zoom, arrow keys and +/- work too. Tapping a fish (or its name in the species chips) follows it with the camera and opens a card with its common and scientific names, typical depth, length, habitat, diet, range and IUCN status. The facts live in `INFO` in `index.html`, taken from FishBase, SeaLifeBase and Fishes of Australia, with links on each card. Animals: barcheek coral trout, red emperor, Moorish idol, ovalspot butterflyfish, blueback sprat (the bait ball) and the ornate rock lobster in its cave.
- `map.html` - the map app, built from `scripts/src.html` by `scripts/build.py`. Served by GitHub Pages.
- `data/` - PG2016 (WA) depth grid, terrain tiles and contours that the page colours in the browser.
- Hosted layers (NT depth, contours and survey outlines) come from Mapbox tilesets in the `calvoss` account.
- `scripts/` - processing: BAG/GeoTIFF -> shaded depth tilesets, contours, survey outlines. `src.html` + `build.py` rebuild the page.

## Map

- Top left: menu. Left: the area pin (its own card, showing the current state) opens the area panel, which has a back arrow one level up, a search box for areas and states, the current area pinned at the top, and states with surveys listed first. Under it: Map layers, Base map, and the survey quality filter. Bottom left: map configuration (depth colours, shading, contours, display mode, 3D exaggeration) and the coordinates readout.
- Top right: account (a link back to the home page; sign-in and billing are placeholders until identity management and payments are set up). Right tool bar: move, zoom, north, 3D, measure, depth profile, coordinates, mini map.
- Modes: the switch at the top of the map flips between **Bathymetry** (depth map and its tools) and **Weather** (weather tools). Weather mode hides the depth tools and shows the weather layers (Wind, Waves, Swell, Currents), Tides and Units on the right, a 7-day timeline along the bottom (drag it, use the arrow keys, or press play to step through the hours), and a tide and swell card for the pinned spot (tap the map to move the pin and see the speed and direction of the shown layer there).
- Weather map: a colour field with animated particles for direction, drawn in the browser from Open-Meteo's forecast and marine APIs (no tilesets, no build job). The page asks for two lattices of points: a fine one over the view (about 12 cells across, 0.1° to 4° spacing by zoom) and a coarse one reaching a screen beyond it on every side. It caches each point's hourly forecast, interpolates it smoothly (bicubic, bilinear at the coast) and paints each lattice as a Mapbox image source, so the colours move with the map while panning and zooming and the coarse field fills the edges until the fine one loads. Particles (about one per 1,100 px², drawn as thick short streaks) pause while the map moves and restart from the cached field as soon as it settles.
- Forecast models: Best (Open-Meteo best match), ECMWF (IFS 9 km, WAM waves), GFS (NOAA GFS, GFS Wave) and ICON (DWD; waves fall back to best match). Currents come from a single model, so the model choice does not apply to them.
- Weather base map: **Coastline** (default in weather mode) is a SeaClear style on Mapbox Streets: plain dark land and sea under the colours, a dark coastline with a blurred shadow cast on the land, rivers, borders and labels above them. The Map button in the weather tools switches to any other base map; bathymetry mode keeps its own choice. Waves, Swell and Currents are clipped to the base map's own water polygons (Mapbox Streets `water` layer), so nothing is drawn over land. Each lattice point counts as one Open-Meteo call (free tier: 10,000 calls a day per IP, non-commercial use; a paid API key is needed once SeaClear charges).
- Tides: tapping the tide card (or Tides) opens a tide explorer reaching about 3 months ahead, with 1, 3 or 7 day views, day and night shading and daily highs and lows. The prediction is a least-squares fit of 14 tidal constituents to the last 92 days of Open-Meteo modelled sea level (about 8 km grid, heights above mean sea level), so it is approximate near the coast until FES2022 or official port predictions are added.
- Depth colours: **Dive** (default) is the QGIS bathymetry colour ramp, 1 m discrete bands from 0 m to deeper than 34 m with land above 0 m in black. **Fish** uses the same colours in 5 m bands. **Custom** shows the editor (starting palette, depth span, stepped bands, colour stops). Contours default to 1 m.
- PG2016 is drawn at its native 5 m with nearest-neighbour resampling, so each survey cell shows as a square as in QGIS. The grid is split into 1024 px canvases so it stays inside phone texture limits.
- 3D: a see-through sea surface sits at 0 m (the survey datum) so the seabed can be judged against the water line. Toggle and opacity are under Map configuration > 3D seabed.
- Bathymetry quick toggles: in Bathymetry mode a small card under the quality pill holds Survey (shaded, hatched survey areas), Depth (survey depth colours) and Contours. They follow the zoom by default (`AUTO_Z` in `scripts/src.html`): survey areas below zoom 13, depth colours from zoom 8, contours from zoom 13. Tapping one, or its switch under Map layers, keeps it the way you set it (the gold dot goes); AUTO hands all three back to the zoom.
- Depth profile: draw a line (Finish or double-click) to see the seabed along it. Every survey under the line gets its own line in the chart, coloured by its quality stars (the same colours as the quality filter; a second survey of the same quality is dashed), with a legend giving the survey, its resolution and sensor, and its depth under the chart cursor. The headline stats and the `elevation_m` CSV column use the best survey at each point; the CSV also has one column per survey. PG2016 is read from its 5 m grid. The NT surveys are hosted as shaded picture tiles with no depth values, so their profiles are joined up from the hosted 1 m contours (`contours` layer of the state vector tilesets), inside each survey's `coverage` outline. Once the NT depth grids are uploaded as raster-array tilesets they can be read directly instead.
- Sea marks: an optional OpenSeaMap overlay (buoys, beacons, lights, wrecks) under Map layers > Reference layers, from zoom 9. Tiles are CC BY-SA, credited in the map attribution.
- Survey bathymetry only shows once an area is chosen. Areas are presets in `REGIONS` and surveys in `SURVEYS` in `scripts/src.html`; add entries there to extend them.
- Shipwrecks: the Shipwrecks toggle under Map layers (on by default, Bathymetry mode only) shows the WA Museum shipwreck database (WAM-022, about 950 located wrecks, CC BY 4.0). The page reads it live from the open SLIP map service (`People_and_Society/MapServer/11`) in one request, clusters it below zoom 10, labels names from zoom 11, rings protected wrecks in red, and opens a details card on tap. Positions and depths are the museum's and can be approximate.
- Marine parks: set `MARINE_PARKS` in `scripts/src.html` once a boundary tileset exists.

Survey quality stars come from grid resolution: 5 m or better 5 stars, 5 to 10 m 4, 10 to 30 m 3, 30 to 50 m 2, coarser than 50 m 1.

## Processing rules

- Hillshade is applied to bathymetry only (below sea level). Nothing above sea level is hillshaded.

Depths are relative to each survey's vertical datum and are not for navigation.
