"""Geçici deneme: Planetary Computer Landsat erişimi ve SoilGrids verisi.

  python -m islem.arastir
"""
import json
import os
import time

import numpy as np
import rasterio
import requests
from rasterio.warp import transform_bounds
from rasterio.windows import from_bounds
from shapely.geometry import shape

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def landsat():
    print("===== LANDSAT =====")
    body = {"collections": ["landsat-c2-l2"], "bbox": [27.5, 37.7, 28.0, 38.0],
            "datetime": "2026-07-01T00:00:00Z/2026-08-31T23:59:59Z", "limit": 10,
            "query": {"eo:cloud_cover": {"lt": 20}, "platform": {"in": ["landsat-8", "landsat-9"]}}}
    r = requests.post("https://planetarycomputer.microsoft.com/api/stac/v1/search", json=body, timeout=60)
    print("stac", r.status_code)
    d = r.json()
    for it in d["features"]:
        p = it["properties"]
        print(it["id"], p["datetime"], p.get("platform"), p.get("proj:epsg") or p.get("proj:code"), p.get("eo:cloud_cover"))
    it = d["features"][0]
    for k, a in it["assets"].items():
        print("ASSET", k, a.get("href", "")[:100], json.dumps(a.get("raster:bands"))[:220])
    tok = requests.get("https://planetarycomputer.microsoft.com/api/sas/v1/token/landsat-c2-l2", timeout=30)
    print("token", tok.status_code, list(tok.json().keys()))
    t = tok.json()["token"]
    for k in ("lwir11", "qa_pixel", "red", "nir08"):
        href = it["assets"][k]["href"] + "?" + t
        with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"):
            with rasterio.open(href) as ds:
                b = transform_bounds("EPSG:4326", ds.crs, 27.62, 37.86, 27.68, 37.90)
                arr = ds.read(1, window=from_bounds(*b, ds.transform))
                print(k, ds.crs, ds.res, ds.dtypes, ds.nodata, arr.shape, int(arr.min()), int(arr.max()), float(arr.mean()))


def soilgrids():
    print("===== SOILGRIDS =====")
    fc = json.load(open(os.path.join(KOK, "docs/veri/alanlar.geojson")))
    props = ["clay", "sand", "silt", "bdod", "soc", "phh2o", "wv0033", "wv1500", "cfvo"]
    depths = ["0-5cm", "5-15cm", "15-30cm", "30-60cm", "60-100cm", "100-200cm"]
    out = {}
    for f in fc["features"]:
        c = shape(f["geometry"]).centroid
        url = "https://rest.isric.org/soilgrids/v2.0/properties/query"
        params = [("lon", round(c.x, 5)), ("lat", round(c.y, 5))] + [("property", p) for p in props] + \
                 [("depth", d) for d in depths] + [("value", "mean"), ("value", "Q0.05"), ("value", "Q0.95")]
        for deneme in range(4):
            r = requests.get(url, params=params, timeout=60)
            if r.status_code == 200:
                break
            time.sleep(15)
        if r.status_code != 200:
            print(f["properties"]["ad"], "HATA", r.status_code, r.text[:200])
            continue
        kayit = {"lon": round(c.x, 5), "lat": round(c.y, 5)}
        for L in r.json()["properties"]["layers"]:
            dfac = L["unit_measure"]["d_factor"]
            kayit[L["name"]] = {"birim": L["unit_measure"]["target_units"],
                                **{dd["label"]: {k: (None if v is None else round(v / dfac, 3)) for k, v in dd["values"].items()}
                                   for dd in L["depths"]}}
        out[f["properties"]["ad"]] = kayit
        time.sleep(7)  # API: dakikada en fazla 5 istek
    print("SOILGRIDS_JSON " + json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    for fn in (soilgrids, landsat):
        try:
            fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
