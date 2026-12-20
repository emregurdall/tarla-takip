"""NASA erişim denemesi (GitHub Actions'ta çalışır, şifre yazdırmaz)."""
import datetime as dt, json, os, sys
import requests, rasterio, numpy as np
from shapely.geometry import shape
from rasterio.warp import transform_geom
from rasterio.windows import from_bounds

fc = json.load(open("docs/veri/alanlar.geojson"))
b = [shape(f["geometry"]).bounds for f in fc["features"]]
bbox = [min(x[0] for x in b), min(x[1] for x in b), max(x[2] for x in b), max(x[3] for x in b)]
lon, lat = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
print("bbox", [round(v, 3) for v in bbox])
bugun = dt.date.today()
print("kullanıcı tanımlı:", bool(os.environ.get("EARTHDATA_USER")), "şifre tanımlı:", bool(os.environ.get("EARTHDATA_PASS")))

def cmr(short, ver, bas, bit, bb=True):
    p = {"short_name": short, "version": ver, "temporal": f"{bas}T00:00:00Z,{bit}T23:59:59Z", "page_size": 100}
    if bb:
        p["bounding_box"] = ",".join(str(v) for v in bbox)
    r = requests.get("https://cmr.earthdata.nasa.gov/search/granules.json", params=p, timeout=60)
    r.raise_for_status()
    return r.json()["feed"]["entry"]

# 1. ECOSTRESS
try:
    g = cmr("ECO_L2T_LSTE", "002", (bugun - dt.timedelta(days=30)).isoformat(), bugun.isoformat())
    print("ECOSTRESS granül:", len(g))
    for e in g[:40]:
        print("  ", e["title"], e.get("time_start"), "gündüz" if e.get("day_night_flag") else "", e.get("day_night_flag"))
    if g:
        e = g[-1]
        links = [l["href"] for l in e["links"] if l["href"].endswith(".tif")]
        print("  bağlantı örnek:", [l.split("/")[-1] for l in links][:12])
        lst = next((l for l in links if l.endswith("_LST.tif") and l.startswith("https")), None)
        with rasterio.Env(GDAL_HTTP_COOKIEFILE=os.path.expanduser("~/cookies.txt"), GDAL_HTTP_COOKIEJAR=os.path.expanduser("~/cookies.txt"),
                          GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_NETRC="YES"):
            with rasterio.open(lst) as ds:
                print("  LST açıldı:", ds.crs, ds.res, ds.dtypes, ds.nodata, ds.shape, ds.scales, ds.offsets)
                geo = transform_geom("EPSG:4326", ds.crs, {"type": "Polygon", "coordinates": [[(bbox[0], bbox[1]), (bbox[2], bbox[1]), (bbox[2], bbox[3]), (bbox[0], bbox[3]), (bbox[0], bbox[1])]]})
                s = shape(geo).bounds
                w = from_bounds(*s, ds.transform)
                a = ds.read(1, window=w, boundless=True)
                print("  pencere", a.shape, "min/med/max", np.nanmin(a), np.nanmedian(a), np.nanmax(a))
except Exception as ex:
    print("ECOSTRESS HATA:", type(ex).__name__, ex)

# 2. IMERG
for kisa in ("GPM_3IMERGDL", "GPM_3IMERGDE"):
    try:
        g = cmr(kisa, "07", (bugun - dt.timedelta(days=6)).isoformat(), bugun.isoformat(), bb=False)
        print(kisa, "granül:", len(g), [e["title"] for e in g][-3:])
        if g:
            e = g[-1]
            for l in e["links"]:
                print("   link:", l.get("rel", "").split("#")[-1], l["href"][:150])
            od = next((l["href"] for l in e["links"] if "opendap" in l["href"]), None)
            if od:
                i = round((lon + 179.95) / 0.1); j = round((lat + 89.95) / 0.1)
                s = requests.Session()
                s.auth = (os.environ["EARTHDATA_USER"], os.environ["EARTHDATA_PASS"])
                u = od + f".ascii?precipitation[0:0][{i}:{i}][{j}:{j}]"
                r = s.get(u, timeout=60)
                print("   opendap", r.status_code, r.text[:400].replace("\n", " | "))
    except Exception as ex:
        print(kisa, "HATA:", type(ex).__name__, ex)

# 3. Ensemble
for m in ("ecmwf_ifs025", "ecmwf_ifs", "ecmwf_aifs025", "icon_seamless", "gfs_seamless", "icon_eu"):
    try:
        r = requests.get("https://ensemble-api.open-meteo.com/v1/ensemble", params={
            "latitude": lat, "longitude": lon, "daily": "precipitation_sum", "models": m, "forecast_days": 8,
            "timezone": "Europe/Istanbul"}, timeout=60)
        d = r.json()
        if r.status_code != 200:
            print("ensemble", m, r.status_code, str(d)[:200]); continue
        k = [x for x in d.get("daily", {}) if x != "time"]
        print("ensemble", m, "üye:", len(k), k[:3], "gün:", d["daily"]["time"][:2])
        v = np.array([d["daily"][x] for x in k], dtype=float)
        print("   ≥10 mm olasılık:", [round(float(np.mean(v[:, i] >= 10)), 2) for i in range(v.shape[1])])
    except Exception as ex:
        print("ensemble", m, "HATA:", ex)
