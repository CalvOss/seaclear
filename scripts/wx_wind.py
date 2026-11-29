"""Wind forecast for planning mode: NOAA GFS 10 m wind -> Mapbox raster-array tileset calvoss.wx-wind.

Run by .github/workflows/weather.yml every 6 hours. Steps:
  1. Find the newest GFS cycle on the NOAA open-data bucket (AWS) whose forecast reaches +168 h.
  2. For every 3-hourly step, download only the 10 m UGRD/VGRD messages (HTTP byte ranges from the .idx files).
  3. Crop to the region below and write one NetCDF with u10, v10 and speed (m/s), one time slice per step.
     Tileset layers: wind10 (u/v pair for the particle animation) and speed10 (speed for the colour field).
     The time dimension holds the valid time in seconds since 1970-01-01 UTC, which becomes each band's name.
  4. Replace the tileset source, create or update the recipe, and publish.

usage: python3 wx_wind.py [--no-upload] [--out wind.nc]   (upload needs MAPBOX_SECRET_TOKEN)
GFS data is US Government public domain."""
import argparse, datetime as dt, os, sys, tempfile, time
import numpy as np, requests, xarray as xr

BUCKET = 'https://noaa-gfs-bdp-pds.s3.amazonaws.com'
REGION = dict(west=100, east=165, south=-48, north=0)   # Australia and surrounding seas
HOURS = range(0, 169, 3)
U = 'calvoss'; SOURCE = 'wx-wind'; TILESET = f'{U}.wx-wind'; LAYER = 'wind10'; SPEED = 'speed10'
RECIPE = {'version': 1, 'type': 'rasterarray', 'minzoom': 0, 'maxzoom': 4,
          'sources': [{'uri': f'mapbox://tileset-source/{U}/{SOURCE}', 'crs': 'EPSG:4326'}],
          'layers': {LAYER: {'tilesize': 256, 'resampling': 'bilinear', 'buffer': 1, 'units': 'm/s',
                             'offset': -80, 'scale': 0.01,
                             'source_rules': {'filter': [['==', ['get', 'NETCDF_VARNAME'], 'u10'], ['==', ['get', 'NETCDF_VARNAME'], 'v10']],
                                              'name': ['to-number', ['get', 'NETCDF_DIM_time']],
                                              'sort_key': ['to-number', ['get', 'NETCDF_DIM_time']], 'order': 'asc'}},
                     # scalar wind speed for the colour field (raster layers draw one value per band)
                     SPEED: {'tilesize': 256, 'resampling': 'bilinear', 'buffer': 1, 'units': 'm/s', 'offset': 0, 'scale': 0.01,
                             'source_rules': {'filter': ['==', ['get', 'NETCDF_VARNAME'], 'speed'],
                                              'name': ['to-number', ['get', 'NETCDF_DIM_time']],
                                              'sort_key': ['to-number', ['get', 'NETCDF_DIM_time']], 'order': 'asc'}}}}
WGS84 = 'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563]],PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433],AUTHORITY["EPSG","4326"]]'
S = requests.Session()


def get(url, **kw):
    for k in range(5):
        try:
            r = S.get(url, timeout=60, **kw)
            if r.status_code in (200, 206, 404): return r
        except requests.RequestException as e:
            print('retry', url, e)
        time.sleep(2 * (k + 1))
    r.raise_for_status(); return r


def path(day, cyc, fh, idx=False):
    return f'{BUCKET}/gfs.{day}/{cyc:02d}/atmos/gfs.t{cyc:02d}z.pgrb2.0p25.f{fh:03d}' + ('.idx' if idx else '')


def latest_cycle():
    now = dt.datetime.now(dt.timezone.utc)
    for back in range(0, 48, 6):
        t = now - dt.timedelta(hours=back); cyc = t.hour // 6 * 6; day = t.strftime('%Y%m%d')
        if get(path(day, cyc, HOURS[-1], True)).status_code == 200:
            return day, cyc
    sys.exit('no complete GFS cycle found in the last 48 hours')


def wind_bytes(day, cyc, fh):
    """Byte ranges of the 10 m UGRD and VGRD messages, read from the .idx inventory."""
    lines = get(path(day, cyc, fh, True)).text.strip().splitlines()
    offs = [int(l.split(':')[1]) for l in lines]
    out = b''
    for var in ('UGRD', 'VGRD'):
        i = next(i for i, l in enumerate(lines) if f':{var}:10 m above ground:' in l)
        end = offs[i + 1] - 1 if i + 1 < len(offs) else ''
        out += get(path(day, cyc, fh), headers={'Range': f'bytes={offs[i]}-{end}'}).content
    return out


def build(out):
    day, cyc = latest_cycle(); print('GFS cycle', day, f'{cyc:02d}z')
    us, vs, times = [], [], []
    with tempfile.TemporaryDirectory() as tmp:
        for fh in HOURS:
            f = os.path.join(tmp, f'f{fh:03d}.grib2')
            open(f, 'wb').write(wind_bytes(day, cyc, fh))
            ds = xr.open_dataset(f, engine='cfgrib', backend_kwargs={'indexpath': ''})
            ds = ds.sel(latitude=slice(REGION['north'], REGION['south']), longitude=slice(REGION['west'], REGION['east']))
            us.append(ds['u10'].values.astype('float32')); vs.append(ds['v10'].values.astype('float32'))
            times.append(int(ds['valid_time'].values.astype('datetime64[s]').astype('int64')))
            lat, lon = ds['latitude'].values, ds['longitude'].values
            ds.close()
    t = xr.DataArray(np.array(times, dtype='int64'), dims='time', attrs={'units': 'seconds since 1970-01-01 00:00:00', 'long_name': 'valid time (UTC)'})
    la = xr.DataArray(lat.astype('float64'), dims='lat', attrs={'units': 'degrees_north', 'standard_name': 'latitude'})
    lo = xr.DataArray(lon.astype('float64'), dims='lon', attrs={'units': 'degrees_east', 'standard_name': 'longitude'})
    attrs = {'units': 'm s-1', '_FillValue': np.float32(-9999), 'grid_mapping': 'crs'}
    crs = xr.DataArray(np.int32(0), attrs={'grid_mapping_name': 'latitude_longitude', 'longitude_of_prime_meridian': 0.0,
                                           'semi_major_axis': 6378137.0, 'inverse_flattening': 298.257223563, 'crs_wkt': WGS84, 'spatial_ref': WGS84})
    nc = xr.Dataset({'u10': (('time', 'lat', 'lon'), np.stack(us), {**attrs, 'long_name': '10 m eastward wind'}),
                     'v10': (('time', 'lat', 'lon'), np.stack(vs), {**attrs, 'long_name': '10 m northward wind'}),
                     'speed': (('time', 'lat', 'lon'), np.hypot(np.stack(us), np.stack(vs)), {**attrs, 'long_name': '10 m wind speed'}), 'crs': crs},
                    coords={'time': t, 'lat': la, 'lon': lo},
                    attrs={'Conventions': 'CF-1.8', 'source': f'NOAA GFS 0.25 deg, cycle {day} {cyc:02d}z'})
    nc.to_netcdf(out, encoding={'time': {'dtype': 'int64'}, 'u10': {'zlib': True}, 'v10': {'zlib': True}, 'speed': {'zlib': True}})
    print('wrote', out, f'{len(times)} steps, {len(lat)}x{len(lon)} grid, {os.path.getsize(out)/1e6:.1f} MB')


def upload(nc):
    T = os.environ['MAPBOX_SECRET_TOKEN']; A = {'access_token': T}; B = 'https://api.mapbox.com/tilesets/v1'
    def ok(r, what):
        print(what, r.status_code, r.text[:200])
        if r.status_code >= 400: sys.exit(f'{what} failed')
        return r
    with open(nc, 'rb') as f:   # PUT replaces the previous forecast
        ok(requests.put(f'{B}/sources/{U}/{SOURCE}', params=A, files={'file': ('wind.nc', f)}, timeout=600), 'source')
    if requests.get(f'{B}/{TILESET}', params=A, timeout=60).status_code == 404:
        ok(requests.post(f'{B}/{TILESET}', params=A, json={'recipe': RECIPE, 'name': 'SeaClear GFS wind forecast', 'private': True}, timeout=60), 'create')
    else:
        ok(requests.patch(f'{B}/{TILESET}/recipe', params=A, json=RECIPE, timeout=60), 'recipe')
    job = ok(requests.post(f'{B}/{TILESET}/publish', params=A, timeout=60), 'publish').json().get('jobId')
    for _ in range(60):   # wait up to 30 minutes so a failed job shows up in the Actions log
        time.sleep(30)
        st = requests.get(f'{B}/{TILESET}/jobs/{job}', params=A, timeout=60).json()
        print('job', st.get('stage'), st.get('errors') or '')
        if st.get('stage') == 'success': return
        if st.get('stage') == 'failed': sys.exit('tileset job failed')
    sys.exit('tileset job still running after 30 minutes')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('--out', default='wind.nc'); ap.add_argument('--no-upload', action='store_true')
    a = ap.parse_args()
    build(a.out)
    if not a.no_upload: upload(a.out)
