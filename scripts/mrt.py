"""Minimal reader for Mapbox Raster Tiles (MRT, the raster-array tile format), after mapbox-gl-js 3.17's decoder.
read_band(buf, layer, band) -> (values float32 HxW with NaN for nodata, buffer px)."""
import gzip, struct
import numpy as np

NO_DATA = 0xFFFFFFFF

class _Pbf:
    def __init__(self, b, pos=0, end=None):
        self.b, self.pos, self.end = b, pos, len(b) if end is None else end
    def varint(self):
        r = s = 0
        while True:
            c = self.b[self.pos]; self.pos += 1
            r |= (c & 127) << s; s += 7
            if not c & 128: return r
    def fields(self):
        while self.pos < self.end:
            t = self.varint(); yield t >> 3, t & 7
    def skip(self, w):
        if w == 0: self.varint()
        elif w == 1: self.pos += 8
        elif w == 2: n = self.varint(); self.pos += n
        elif w == 5: self.pos += 4
    def sub(self):
        n = self.varint(); p = _Pbf(self.b, self.pos, self.pos + n); self.pos += n; return p
    def string(self):
        n = self.varint(); s = self.b[self.pos:self.pos + n].decode(); self.pos += n; return s
    def fixed32(self): v = struct.unpack_from('<I', self.b, self.pos)[0]; self.pos += 4; return v
    def fixed64(self): v = struct.unpack_from('<Q', self.b, self.pos)[0]; self.pos += 8; return v
    def f32(self): v = struct.unpack_from('<f', self.b, self.pos)[0]; self.pos += 4; return v
    def f64(self): v = struct.unpack_from('<d', self.b, self.pos)[0]; self.pos += 8; return v

FMT = {0: ('uint32', 1), 1: ('uint32', 1), 2: ('uint16', 2), 3: ('uint8', 4)}

def _entry(p):
    e = {'filters': [], 'codec': None, 'offset': 0.0, 'scale': 0.0, 'bands': [], 'off0': 0.0, 'sc0': 0.0}
    for f, w in p.fields():
        if f == 1: e['first'] = p.fixed64()
        elif f == 2: e['last'] = p.fixed64()
        elif f == 3:
            q = p.sub()
            for g, w2 in q.fields():
                e['filters'].append({1: 'delta', 2: 'zigzag', 3: 'bitshuffle', 4: 'byteshuffle'}[g]); q.skip(w2)
        elif f == 4:
            q = p.sub()
            for g, w2 in q.fields():
                e['codec'] = {1: 'gzip', 2: 'jpeg', 3: 'webp', 4: 'png'}.get(g); q.skip(w2)
        elif f == 5: e['off0'] = p.f32()
        elif f == 6: e['sc0'] = p.f32()
        elif f == 7: e['bands'].append(p.string())
        elif f == 8: e['offset'] = p.f64()
        elif f == 9: e['scale'] = p.f64()
        else: p.skip(w)
    e['offset'] = e['offset'] or e['off0']; e['scale'] = e['scale'] or e['sc0']
    return e

def header(buf):
    if buf[0] != 13: raise ValueError('not an MRT')
    hl = struct.unpack_from('<I', buf, 1)[0]
    p = _Pbf(buf, 0, hl); layers = {}
    for f, w in p.fields():
        if f == 5:
            q = p.sub(); L = {'index': []}
            for g, w2 in q.fields():
                if g == 1: L['version'] = q.varint()
                elif g == 2: L['name'] = q.string()
                elif g == 3: L['units'] = q.string()
                elif g == 4: L['tileSize'] = q.varint()
                elif g == 5: L['buffer'] = q.varint()
                elif g == 6: L['fmt'] = q.varint()
                elif g == 7: L['index'].append(_entry(q.sub()))
                else: q.skip(w2)
            layers[L['name']] = L
        elif f == 1: p.fixed32()
        else: p.skip(w)
    return layers

def _delta(d, shape):
    # d viewed as shape (bands, rows, cols, dim): cumulative sums along cols then rows (inverse of the encoder's delta)
    a = d.reshape(shape)
    np.cumsum(a, axis=2, dtype=a.dtype, out=a)
    np.cumsum(a, axis=1, dtype=a.dtype, out=a)

def read_band(buf, layer='depth', band='band-1'):
    L = header(buf)[layer]
    fmt, dim = FMT[L['fmt']]; size = L['tileSize'] + 2 * L['buffer']
    for e in L['index']:
        if band not in e['bands']: continue
        if e['codec'] != 'gzip': raise ValueError('codec ' + str(e['codec']))
        raw = gzip.decompress(bytes(buf[e['first']:e['last'] + 1]))
        n = len(e['bands']) * size * size  # one uint32 per pixel; uint16/uint8 formats pack 2 or 4 values into it
        vals = np.zeros(n, dtype=np.uint32); p = _Pbf(raw)
        for f, w in p.fields():
            if f == 2:
                q = p.sub()
                for g, w2 in q.fields():
                    if g == 1:
                        r = q.sub(); i = 0
                        while r.pos < r.end: vals[i] = r.varint(); i += 1
                    else: q.skip(w2)
            else: p.skip(w)
        data = vals.view({'uint32': np.uint32, 'uint16': np.uint16, 'uint8': np.uint8}[fmt])
        for flt in reversed(e['filters']):
            if flt == 'delta': _delta(data, (len(e['bands']), size, size, dim))
            elif flt == 'zigzag':
                data[:] = (data >> 1) ^ (-(data & 1).astype(np.int64)).astype(data.dtype)
            elif flt == 'bitshuffle':
                if fmt != 'uint32': raise ValueError('bitshuffle for ' + fmt)
            else: raise ValueError('filter ' + str(flt))
        bi = e['bands'].index(band)
        u32 = vals.reshape(len(e['bands']), size * size)[bi]
        d = data.reshape(len(e['bands']), size * size, dim)[bi].astype(np.float64)
        v = sum(d[:, k] * 256 ** k for k in range(dim)) if fmt == 'uint8' else d[:, 0]
        out = (v * e['scale'] + e['offset']).astype(np.float32)
        out[u32 == NO_DATA] = np.nan
        return out.reshape(size, size), L['buffer'], L['tileSize']
    raise KeyError(band)
