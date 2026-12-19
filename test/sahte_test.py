"""Sahte Sentinel-2 karoları ve sahte hava ile uçtan uca deneme.

  python test/sahte_test.py <çıktı klasörü>
"""
import datetime as dt
import functools
import http.server
import json
import math
import os
import shutil
import sys
import threading

import numpy as np
import rasterio
from rasterio.transform import Affine
from rasterio.warp import transform

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "localhost,127.0.0.1"
from islem import calistir, hava, uydu  # noqa: E402

CIKTI = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "/tmp/tarla_test")
shutil.rmtree(CIKTI, ignore_errors=True)
os.makedirs(CIKTI + "/karo")
BUGUN = dt.date.today()
LON0, LAT0 = 27.75, 37.85
xs, ys = transform("EPSG:4326", "EPSG:32635", [LON0], [LAT0])
X0 = math.floor(xs[0] / 60) * 60 - 1200
Y0 = math.floor(ys[0] / 60) * 60 + 1200  # sol üst


def utm2ll(x, y):
    lo, la = transform("EPSG:32635", "EPSG:4326", [x], [y])
    return [round(lo[0], 6), round(la[0], 6)]


def dikdortgen(x0, y0, w, h):
    return {"type": "Polygon", "coordinates": [[utm2ll(x0, y0), utm2ll(x0 + w, y0), utm2ll(x0 + w, y0 - h),
                                                utm2ll(x0, y0 - h), utm2ll(x0, y0)]]}


# İki tarla: A (mısır, damla, doğusunda zayıf şerit), B (mısır, salma)
A = dikdortgen(X0 + 300, Y0 - 300, 700, 500)
B = dikdortgen(X0 + 1100, Y0 - 1000, 600, 600)
ekim = (BUGUN - dt.timedelta(days=75)).isoformat()
fc = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "id": "tA", "geometry": A,
     "properties": {"ad": "Kuyu yanı", "urun": "misir", "ekim": ekim, "sulama": "damla", "toprak": "tinli"}},
    {"type": "Feature", "id": "tB", "geometry": B,
     "properties": {"ad": "Tarla 2", "urun": "misir", "ekim": ekim, "sulama": "salma", "toprak": "killi_tinli"}},
]}
docs = os.path.join(CIKTI, "docs")
os.makedirs(docs + "/veri")
with open(docs + "/veri/alanlar.geojson", "w") as f:
    json.dump(fc, f, ensure_ascii=False)
with open(docs + "/veri/sulamalar.json", "w") as f:
    json.dump([{"alan": "tB", "t": (BUGUN - dt.timedelta(days=12)).isoformat(), "mm": 80}], f)

# ---- sahte karolar ----
N10 = 240  # 2.4 km
yy, xx = np.mgrid[0:N10, 0:N10]


def karo_yaz(ad, arr, res):
    yol = f"{CIKTI}/karo/{ad}.tif"
    prof = dict(driver="GTiff", width=arr.shape[1], height=arr.shape[0], count=1, dtype=arr.dtype,
                crs="EPSG:32635", transform=Affine(res, 0, X0, 0, -res, Y0), nodata=0,
                tiled=True, blockxsize=256, blockysize=256, compress="deflate")
    with rasterio.open(yol, "w", **prof) as d:
        d.write(arr, 1)
    return ad


itemler = []
for k, gun in enumerate(range(70, -1, -5)):
    t = BUGUN - dt.timedelta(days=gun)
    hedef = min(0.85, 0.15 + 0.012 * (70 - gun))  # büyüyen mısır
    if gun < 12:
        hedef -= 0.10  # son günlerde düşüş (stres)
    red = np.full((N10, N10), 0.08)
    nir = red * (1 + hedef) / (1 - hedef)
    nir[:, 80:100] *= 0.6  # A tarlasının doğusunda zayıf şerit
    swir = nir * (1 - (0.25 if gun > 12 else 0.05)) / (1 + (0.25 if gun > 12 else 0.05))
    if gun < 8:
        nir[120:140, 115:135] *= 0.55  # B tarlasında yerel hasar (gerileme)
    rededge = red * 1.6 + (0.06 if gun < 5 else 0.02)  # son günlerde klorofil düşüşü
    scl = np.full((N10 // 2, N10 // 2), 4, np.uint8)
    if gun == 0:
        scl[72:78, 70:80] = 6  # B tarlasında su birikintisi
    if k % 4 == 1:
        scl[:, :] = 9  # tamamen bulutlu gün
    if k % 4 == 2:
        scl[:30, :] = 8  # kısmen bulutlu
    dn = lambda r: np.clip((r + 0.1) / 0.0001, 1, 65535).astype(np.uint16)  # noqa: E731
    p = f"{t:%Y%m%d}"
    karo_yaz(p + "_B04", dn(red), 10)
    karo_yaz(p + "_B08", dn(nir), 10)
    karo_yaz(p + "_B11", dn(swir[::2, ::2]), 20)
    karo_yaz(p + "_SCL", scl, 20)
    karo_yaz(p + "_B05", dn(rededge[::2, ::2]), 20)
    karo_yaz(p + "_B8A", dn(nir[::2, ::2]), 20)
    band = {"scale": 0.0001, "offset": -0.1, "nodata": 0}
    itemler.append({
        "id": f"S2X_T35SNB_{p}_L2A", "bbox": [LON0 - 0.1, LAT0 - 0.1, LON0 + 0.1, LAT0 + 0.1],
        "properties": {"datetime": f"{t}T09:10:00Z", "proj:epsg": 32635, "eo:cloud_cover": 20},
        "assets": {k2: {"href": f"http://localhost:8765/{p}_{b}.tif", "raster:bands": [band]}
                   for k2, b in (("red", "B04"), ("nir", "B08"), ("swir16", "B11"), ("scl", "SCL"),
                                     ("rededge1", "B05"), ("nir08", "B8A"))},
    })

# ---- sahte Landsat: A susuz (sıcak), B sulu (serin); çevrede kuru-ıslak çeşitlilik ----
from islem import landsat  # noqa: E402
rng = np.random.default_rng(3)
N30 = N10 // 3
ls_itemler = []
yy30, xx30 = np.mgrid[0:N30, 0:N30]
for k2, gun in enumerate((40, 24, 8, 2)):
    t = BUGUN - dt.timedelta(days=gun)
    nd = rng.uniform(0.1, 0.85, (N30, N30))
    islak = rng.random((N30, N30)) < 0.5
    lst = np.where(islak, 26 + rng.normal(0, 1, nd.shape), 46 - 18 * nd + rng.normal(0, 1, nd.shape))
    # A: satır 10-26, sütun 10-33 ; B: satır 33-53, sütun 36-56 (30 m piksel)
    nd[10:27, 10:34] = 0.75
    lst[10:27, 10:34] = (30 if gun > 20 else 31.5 + 0.0) + (0 if gun > 20 else 1.5)
    if gun <= 8:
        lst[10:27, 10:34] = 44 - 18 * 0.75 + 1  # A ısınıyor: kuru kenara yakın
    nd[33:54, 36:57] = 0.78
    lst[33:54, 36:57] = 26.5
    red = np.full(nd.shape, 0.06)
    nir = red * (1 + nd) / (1 - nd)
    pfx = f"ls{t:%Y%m%d}"
    karo_yaz(pfx + "_lwir", np.clip((lst + 273.15 - 149) / 0.00341802, 1, 65535).astype(np.uint16), 30)
    karo_yaz(pfx + "_red", np.clip((red + 0.2) / 2.75e-5, 1, 65535).astype(np.uint16), 30)
    karo_yaz(pfx + "_nir", np.clip((nir + 0.2) / 2.75e-5, 1, 65535).astype(np.uint16), 30)
    karo_yaz(pfx + "_qa", np.full(nd.shape, 21824, np.uint16), 30)
    sb = {"scale": 2.75e-05, "offset": -0.2, "nodata": 0}
    ls_itemler.append({"id": f"LC09_L2SP_180034_{t:%Y%m%d}", "properties": {
        "datetime": f"{t}T08:46:00Z", "proj:epsg": 32635, "platform": "landsat-9", "eo:cloud_cover": 5},
        "assets": {"lwir11": {"href": f"http://localhost:8765/{pfx}_lwir.tif", "raster:bands": [{"scale": 0.00341802, "offset": 149, "nodata": 0}]},
                   "red": {"href": f"http://localhost:8765/{pfx}_red.tif", "raster:bands": [sb]},
                   "nir08": {"href": f"http://localhost:8765/{pfx}_nir.tif", "raster:bands": [sb]},
                   "qa_pixel": {"href": f"http://localhost:8765/{pfx}_qa.tif", "raster:bands": [{}]}}})
landsat.ara = lambda bbox, bas, bit, max_bulut=70: [i for i in ls_itemler if bas <= i["properties"]["datetime"][:10] <= bit]
landsat.izin = lambda: "sahte=1"
hava.saatlik_sicaklik = lambda lat, lon, z, onb: 28.0

# ---- sahte geçmiş yıllar: her yıl buğday (Kas–Haz) + ikinci ürün mısır (Haz–Eki) ----
from islem import sezon  # noqa: E402


def sahte_ilerlet(alanlar, durum, gecmis, gozlem, bugun, butce_sn=0):
    r = np.random.default_rng(5)
    for a in alanlar:
        seri, d = [], dt.date(2018, 1, 1)
        while d < bugun - dt.timedelta(days=150):
            v = 0.13
            for y in range(2017, 2026):
                eb, em = dt.date(y, 11, 15), dt.date(y + 1, 6, 25)
                g = (d - eb).days
                if 0 <= g < 215:
                    v = 0.13 + 0.72 * min(1, max(0, (g - 12) / 140)) ** 1.2 if g < 150 else 0.85 - 0.65 * ((g - 150) / 60) ** 2
                g = (d - em).days
                if 0 <= g < 110:
                    v = 0.13 + 0.75 * min(1, max(0, (g - 8) / 55)) if g < 63 else 0.88 - 0.7 * ((g - 63) / 47) ** 2
            if r.random() < 0.4:
                seri.append([d.isoformat(), round(v + r.normal(0, 0.02), 3)])
            d += dt.timedelta(days=3)
        gecmis[a["id"]] = seri
        durum.setdefault("gecmis", {})[a["id"]] = {"hash": a["hash"], "bitis": (bugun - dt.timedelta(days=150)).isoformat(),
                                                    "yillar": list(range(2018, bugun.year + 1))}
    return True


sezon.ilerlet = sahte_ilerlet

srv = http.server.ThreadingHTTPServer(("localhost", 8765), functools.partial(
    http.server.SimpleHTTPRequestHandler, directory=CIKTI + "/karo"))
srv.RequestHandlerClass.log_message = lambda *a: None
threading.Thread(target=srv.serve_forever, daemon=True).start()


# Range isteği desteği için basit sunucu yerine GDAL tüm dosyayı da okuyabilir; küçük dosyalar.
def sahte_ara(bbox, bas, bit, max_bulut=85):
    return [i for i in itemler if bas <= i["properties"]["datetime"][:10] <= bit]


def sahte_cek(url, params):
    rng = np.random.default_rng(1)
    if "past_days" in params:
        bas = BUGUN - dt.timedelta(days=params["past_days"])
        bit = BUGUN + dt.timedelta(days=params["forecast_days"] - 1)
    else:
        bas, bit = dt.date.fromisoformat(params["start_date"]), dt.date.fromisoformat(params["end_date"])
    out, g = {}, bas
    while g <= bit:
        out[g.isoformat()] = {"et0": round(5.5 + rng.normal(0, 0.5), 2),
                              "p": float(12 if g == BUGUN - dt.timedelta(days=40) else 0),
                              "tmin": -1.0 if g == BUGUN + dt.timedelta(days=2) else 8.0, "tmax": 24.0}
        g += dt.timedelta(days=1)
    return out


uydu.ara = sahte_ara
hava._cek = sahte_cek
calistir.DOCS = docs
calistir.VERI = docs + "/veri"
calistir.SONUC = docs + "/sonuc"
calistir.RESIM = docs + "/sonuc/img"
os.environ.pop("TELEGRAM_TOKEN", None)
calistir.main()
v = json.load(open(docs + "/sonuc/veri.json"))
for a in v["alanlar"]:
    print("\n==", a["ad"], a["durum"], "gün kaldı:", a["su"].get("gun_kaldi"), "eksik mm:", a["su"].get("eksik_mm"))
    print("  gözlem:", len(a["gozlem"]), "temiz:", sum(1 for o in a["gozlem"] if o.get("ndvi") is not None))
    print("  son:", [o for o in a["gozlem"] if o.get("ndvi") is not None][-1])
    for y in a["yorum"]:
        print("  -", y)
    print("  sağlık:", a["saglik"])
    print("  ısıl:", [(o["t"][5:], o.get("tvdi"), o.get("lst"), o.get("dT"), o.get("kontrast")) for o in a["isil"]])
    print("  sezon:", len(a["sezonlar"]), [x["id"] + ":" + x["tur"] for x in a["sezonlar"]][-4:], {k: v for k, v in (a["gecmis_kars"] or {}).items() if k not in ("egriler", "bu_yil")})
    if a["susuzluk"]:
        print("  SUSUZLUK:", a["susuzluk"]["baslik"], "|", a["susuzluk"]["ozet"])
        for k in a["susuzluk"]["kanitlar"]:
            print("     -", k["durum"], "|", k["ad"], "|", k["deger"])
    for u in a["uyarilar"]:
        print("  !", u)
srv.shutdown()
