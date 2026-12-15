"""Derive contours, hillshade DEM tiles and survey outlines from the hosted NT raster-array (MRT) depth tilesets.
Everything is written as static files under data/nt/ and served by GitHub Pages, so no Mapbox upload (or CU) is needed.
  data/nt/vt/{z}/{x}/{y}.pbf          vector tiles z12-14, layer `contours` {d: depth m, survey: title}, 1 m interval
  data/nt/shade/<survey>/{z}/{x}/{y}.png hillshade overlay (RGBA, transparent where the survey has no data or the
                                       ground is above 0 m) z8-14, drawn straight above each survey's depth colours
  data/nt/coverage.geojson            survey outlines with the same fields as the hosted `coverage` layer
usage (from repo root): python3 scripts/nt_derive.py [cache_dir]   (needs numpy scipy shapely contourpy pillow mapbox-vector-tile)"""
import os, sys, json, math, gzip, io, urllib.request
from concurrent.futures import ThreadPoolExecutor
import numpy as np, contourpy, mapbox_vector_tile
from scipy import ndimage
from PIL import Image
from shapely.geometry import LineString, MultiLineString, Polygon, box, mapping
from shapely.ops import unary_union
from shapely.affinity import scale, translate
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mrt

TOKEN = os.environ.get('MAPBOX_TOKEN', 'pk.eyJ1IjoiY2Fsdm9zcyIsImEiOiJjbXd4aGJiNXIwMTRzMzBwbnU0ZXdsNndyIn0.Bw66EcxfHM12PQPJAmcvlA')
HDR = {'Referer': 'https://calvoss.github.io/seaclear/'}   # the public token is URL-restricted
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'nt')
CACHE = sys.argv[1] if len(sys.argv) > 1 else '/tmp/mrtcache'
# survey key in src.html SURVEYS, tileset, title (matches SURVEYS[k].title), outline fields, contour max zoom
SURVEYS = [
  ('nt-darwin-2015', 'nt-darwin-harbour-2015', 'Darwin Harbour 2015', {'resolution_m': '1', 'sensor': 'Multibeam', 'year': '2015', 'vertical_datum': 'MSL'}, 14),
  ('nt-darwin-2011', 'nt-darwin-harbour-2011', 'Darwin Harbour 2011', {'resolution_m': '1', 'sensor': 'Multibeam', 'year': '2011'}, 14),
  ('nt-bynoe-2016', 'nt-bynoe-harbour-2016', 'Bynoe Harbour 2016', {'resolution_m': '1', 'sensor': 'Multibeam', 'year': '2016'}, 14),
  ('nt-coastal-dem', 'nt-coastal-dem-ntz52', 'NT coastal DEM ntz52', {'resolution_m': '5', 'sensor': 'Coastal elevation model'}, 13),
]
CT_Z, DEM_Z, COV_Z, EXT = (12, 13, 14), range(8, 15), 11, 4096

def get(url):
    req = urllib.request.Request(url, headers=HDR)
    try:
        with urllib.request.urlopen(req, timeout=60) as r: b = r.read()
    except urllib.error.HTTPError as e:
        if e.code in (204, 404): return b''
        raise
    return gzip.decompress(b) if b[:2] == b'\x1f\x8b' else b

def tilejson(ts): return json.loads(get(f'https://api.mapbox.com/v4/calvoss.{ts}.json?access_token={TOKEN}'))

def tile_range(bounds, z):
    w, s, e, n = bounds; N = 2 ** z
    tx = lambda lon: int((lon + 180) / 360 * N)
    ty = lambda lat: int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * N)
    return [(x, y) for x in range(tx(w), tx(e) + 1) for y in range(ty(n), ty(s) + 1)]

def fetch(ts, job, z, x, y):
    p = os.path.join(CACHE, ts, str(z), str(x), f'{y}.mrt')
    if not os.path.exists(p):
        b = get(f'https://api.mapbox.com/rasterarrays/v1/calvoss.{ts}/{z}/{x}/{y}.mrt?access_token={TOKEN}&jobid={job}')
        os.makedirs(os.path.dirname(p), exist_ok=True); open(p, 'wb').write(b)
    b = open(p, 'rb').read()
    if not b: return None
    v, buf, size = mrt.read_band(b)
    return None if np.isnan(v).all() else (v, buf, size)

def load(ts, job, z, bounds):
    tiles = tile_range(bounds, z)
    with ThreadPoolExecutor(8) as ex: res = list(ex.map(lambda t: fetch(ts, job, z, *t), tiles))
    return {t: r for t, r in zip(tiles, res) if r is not None}

def tile_lines(v, buf, size):
    """1 m contours (elevation -1, -2, ... and 0) of one tile, in vector-tile extent units, clipped to a small buffer."""
    lo = np.nanmin(v)
    if lo >= 0: return {}
    z = np.where(np.isnan(v), np.nan, v).astype(np.float64)
    gen = contourpy.contour_generator(z=np.ma.masked_invalid(z), line_type='Separate')
    k = EXT / size; clip = box(-64, -64, EXT + 64, EXT + 64); out = {}
    for d in range(0, int(math.ceil(-lo)) + 1):
        segs = gen.lines(-float(d))
        geoms = []
        for s in segs:
            if len(s) < 2: continue
            g = LineString((s - buf) * k).simplify(2).intersection(clip)
            if g.is_empty: continue
            geoms += list(g.geoms) if hasattr(g, 'geoms') else [g]
        geoms = [g for g in geoms if g.geom_type == 'LineString' and g.length > 6]
        if geoms: out[d] = MultiLineString(geoms)
    return out

def shade_png(v, buf, size, z, lat):
    """Hillshade overlay, the same maths as the PG2016 canvases in src.html (computeShade + paint): Horn slope with 3x
    vertical exaggeration, light from the north-west at 45 degrees, only cells below 0 m shaded and land neighbours
    clamped to 0 m. Shadows darken towards #03121c, lit slopes lighten towards white; baked at full strength
    (Shading strength 100%) so the page scales it with raster-opacity. Uses the tile's 1 px buffer so tiles meet."""
    cs = 40075016.686 * math.cos(math.radians(lat)) / 2 ** z / size
    zf, L = 3, math.sqrt(0.5)
    Lx, Ly, Lz = -L * L, L * L, L
    h = v.astype(np.float64)
    wet = h <= 0
    if not np.any(wet[buf:buf + size, buf:buf + size]): return None
    c = np.minimum(h, 0)                       # NaN stays NaN
    p = np.pad(c, 1, constant_values=np.nan)
    nb = lambda a: np.where(np.isnan(a), c, a)  # a missing neighbour takes the centre cell's value, as in computeShade
    A, B, C = nb(p[:-2, :-2]), nb(p[:-2, 1:-1]), nb(p[:-2, 2:])
    D, F = nb(p[1:-1, :-2]), nb(p[1:-1, 2:])
    G, H, Q = nb(p[2:, :-2]), nb(p[2:, 1:-1]), nb(p[2:, 2:])
    dx = ((C + 2 * F + Q) - (A + 2 * D + G)) / (8 * cs) * zf
    dn = ((A + 2 * B + C) - (G + 2 * H + Q)) / (8 * cs) * zf
    sh = np.nan_to_num((-dx * Lx - dn * Ly + Lz) / np.sqrt(dx * dx + dn * dn + 1) - Lz)   # -1..1, 0 on the flat
    k = 2.2
    ok = wet & ~np.isnan(h)
    alpha = np.where(sh < 0, np.minimum(.9, -sh * k), np.minimum(.6, sh * k * .63))
    alpha = np.where(ok, alpha, 0)[buf:buf + size, buf:buf + size]
    dark = (sh < 0)[buf:buf + size, buf:buf + size]
    # 64-colour palette PNG: shadow or light, times 32 opacity steps (about a fifth of the size of RGBA)
    lv = np.minimum(31, np.round(alpha * 31)).astype(np.uint8)
    if not lv.any(): return None
    im = Image.fromarray(np.where(dark, lv, lv + 32).astype(np.uint8), 'P')
    im.putpalette([3, 18, 28] * 32 + [255, 255, 255] * 32)
    b = io.BytesIO(); im.save(b, 'PNG', compress_level=9, transparency=bytes(round(i / 31 * 255) for i in range(32)) * 2); return b.getvalue()

def outline(tiles, z):
    polys = []
    for (x, y), (v, buf, size) in tiles.items():
        m = (~np.isnan(v[buf:buf + size, buf:buf + size])).astype(np.float64)
        m = np.pad(m, 1)
        fills, kinds = contourpy.contour_generator(z=m, fill_type='OuterOffset').filled(0.5, 1.5)
        for pts, offs in zip(fills, kinds):
            rings = [pts[offs[i]:offs[i + 1]] for i in range(len(offs) - 1)]
            ll = [[px2ll(x + (px - 1) / size, y + (py - 1) / size, z) for px, py in r] for r in rings]
            p = Polygon(ll[0], ll[1:]).buffer(0)
            if not p.is_empty: polys.append(p)
    u = unary_union(polys).buffer(0.0002).buffer(-0.0002).simplify(0.0002)
    # drop slivers and specks under about 0.05 km2
    if u.geom_type == 'MultiPolygon': u = unary_union([g for g in u.geoms if g.area > 4e-6])
    return u

def px2ll(X, Y, z):
    N = 2 ** z
    return (round(X / N * 360 - 180, 6), round(math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * Y / N)))), 6))

def main():
    vt, feats = {}, []
    for key, ts, title, props, ctmax in SURVEYS:
        tj = tilejson(ts); job, bounds = tj['rasterarray_job_id'], tj['bounds']
        print(ts, 'job', job, bounds, flush=True)
        for z in DEM_Z:
            if z > tj['maxzoom']: continue
            n = 0
            for (x, y), (v, buf, size) in load(ts, job, z, bounds).items():
                lat = px2ll(x + .5, y + .5, z)[1]
                png = shade_png(v, buf, size, z, lat)
                if png is None: continue
                p = os.path.join(OUT, 'shade', key, str(z), str(x), f'{y}.png'); os.makedirs(os.path.dirname(p), exist_ok=True)
                open(p, 'wb').write(png); n += 1
            print(' dem z', z, n, 'tiles', flush=True)
        cov = load(ts, job, COV_Z, bounds)
        g = outline(cov, COV_Z)
        feats.append({'type': 'Feature', 'properties': {'title': title, 'state': 'NT', 'region': key, **props}, 'geometry': mapping(g)})
        for z in CT_Z:
            zz = min(z, ctmax)
            tiles = load(ts, job, zz, bounds)
            for (x, y), (v, buf, size) in tiles.items():
                lines = tile_lines(v, buf, size)
                if not lines: continue
                # ntz52 stops at z13, so its z13 lines are split into the z14 children (a vector source never
                # overzooms one survey's tiles inside another survey's tile)
                k = 2 ** (z - zz)
                for cx in range(k):
                    for cy in range(k):
                        fs = []
                        for d, g in lines.items():
                            if k > 1:
                                g = scale(translate(g, -cx * EXT / k, -cy * EXT / k), k, k, origin=(0, 0)).intersection(box(-64, -64, EXT + 64, EXT + 64))
                                if g.is_empty or g.geom_type not in ('LineString', 'MultiLineString'): continue
                            fs.append({'geometry': g.wkt, 'properties': {'d': d, 'survey': title}})
                        if fs: vt.setdefault((z, x * k + cx, y * k + cy), []).extend(fs)
            print(' contours z', z, len(tiles), 'tiles', flush=True)
    for (z, x, y), fs in vt.items():
        b = mapbox_vector_tile.encode([{'name': 'contours', 'features': fs}], default_options={'extents': EXT, 'y_coord_down': True})
        p = os.path.join(OUT, 'vt', str(z), str(x), f'{y}.pbf'); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, 'wb').write(b)
    json.dump({'type': 'FeatureCollection', 'features': feats}, open(os.path.join(OUT, 'coverage.geojson'), 'w'), separators=(',', ':'))
    print('vector tiles', len(vt))

if __name__ == '__main__': main()
