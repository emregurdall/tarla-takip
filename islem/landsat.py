"""Landsat 8/9 ısıl görüntüleriyle tarla bazında su stresi (TVDI).

Yöntem: Sıcaklık-Bitki Kuruluk İndeksi (TVDI, Sandholt ve ark. 2002).
Her görüntüde tarlanın çevresindeki ~6 km'lik alanda, her piksel için yüzey sıcaklığı (LST) ile
yeşillik (NDVI) birlikte ele alınır. Aynı yeşillikteki en sıcak pikseller "kuru kenarı",
en serin yeşil pikseller "ıslak kenarı" verir. Tarlanın sıcaklığı bu iki kenar arasında nerede
duruyorsa TVDI odur: 0 = bol sulu (bitki terleyip serinliyor), 1 = tamamen kuru.
Ayrıca yüzey sıcaklığı ile o saatteki hava sıcaklığı farkı (ΔT) da kaydedilir.

Veri: Microsoft Planetary Computer, landsat-c2-l2 (USGS Collection 2 Level-2), anahtarsız SAS izniyle.
"""
import datetime as dt
import logging
import math
import os
import time

import numpy as np
import rasterio
import requests
from rasterio.features import rasterize
from rasterio.warp import transform_geom
from rasterio.windows import from_bounds
from rasterio.transform import Affine
from shapely.geometry import mapping, shape

from .uydu import png_kaydet

log = logging.getLogger("landsat")

STAC = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
TOKEN = "https://planetarycomputer.microsoft.com/api/sas/v1/token/landsat-c2-l2"
CEVRE = 3000  # m: tarlanın etrafında kuru/ıslak kenar için bakılan mesafe

TVDI_RENK = [(0.0, (33, 102, 172)), (0.2, (103, 169, 207)), (0.4, (209, 229, 240)),
             (0.5, (253, 219, 199)), (0.6, (244, 165, 130)), (0.8, (214, 96, 77)), (1.0, (178, 24, 43))]

_izin = {"token": None, "bitis": 0}


def izin():
    if not _izin["token"] or time.time() > _izin["bitis"] - 300:
        r = requests.get(TOKEN, timeout=30)
        r.raise_for_status()
        d = r.json()
        _izin["token"] = d["token"]
        try:
            _izin["bitis"] = dt.datetime.fromisoformat(d["msft:expiry"].replace("Z", "+00:00")).timestamp()
        except (KeyError, ValueError):
            _izin["bitis"] = time.time() + 1800
    return _izin["token"]


def ara(bbox, baslangic, bitis, max_bulut=70):
    govde = {"collections": ["landsat-c2-l2"], "bbox": bbox,
             "datetime": f"{baslangic}T00:00:00Z/{bitis}T23:59:59Z", "limit": 100,
             "query": {"eo:cloud_cover": {"lt": max_bulut}, "platform": {"in": ["landsat-8", "landsat-9"]}}}
    url, yontem, sonuc = STAC, "POST", []
    for _ in range(30):
        r = requests.post(url, json=govde, timeout=90) if yontem == "POST" else requests.get(url, timeout=90)
        r.raise_for_status()
        d = r.json()
        sonuc += d.get("features", [])
        nxt = [l for l in d.get("links", []) if l.get("rel") == "next"]
        if not nxt:
            break
        url, yontem = nxt[0]["href"], nxt[0].get("method", "GET").upper()
        if yontem == "POST":
            govde = nxt[0].get("body", govde)
    return sonuc


def _olcek(a):
    b = (a.get("raster:bands") or [{}])[0]
    return b.get("scale", 1.0), b.get("offset", 0.0)


def _kenarlar(lst, ndvi, gecerli):
    """Kuru kenar (doğru) ve ıslak kenar (sabit) — None dönerse görüntüde yeterli çeşitlilik yok."""
    m = gecerli & (ndvi > 0.05) & (ndvi < 0.9)
    if m.sum() < 400:
        return None
    n, t = ndvi[m], lst[m]
    xs, ys = [], []
    for a in np.arange(0.1, 0.85, 0.05):
        s = (n >= a) & (n < a + 0.05)
        if s.sum() >= 20:
            xs.append(a + 0.025)
            ys.append(np.percentile(t[s], 95))
    if len(xs) < 4:
        return None
    b, a0 = np.polyfit(xs, ys, 1)
    if b >= 0:
        return None
    yesil = t[n >= 0.5]
    t_islak = float(np.percentile(yesil, 3)) if yesil.size >= 30 else float(np.percentile(t, 1))
    return float(a0), float(b), t_islak


def isle_item(item, alanlar, resim_klasoru, hava_sicakligi):
    """alanlar: [{"id", "geom"}]; hava_sicakligi(lat, lon, datetime_utc) -> °C ya da None
    Döner: {alan_id: gözlem sözlüğü}"""
    p = item["properties"]
    epsg = int(p.get("proj:epsg") or str(p.get("proj:code", "")).split(":")[-1])
    crs = f"EPSG:{epsg}"
    zaman = dt.datetime.fromisoformat(p["datetime"].replace("Z", "+00:00"))
    tarih = zaman.date().isoformat()
    a = item["assets"]
    tk = izin()
    polys = {al["id"]: shape(transform_geom("EPSG:4326", crs, al["geom"])) for al in alanlar}
    ub = [min(pp.bounds[0] for pp in polys.values()) - CEVRE, min(pp.bounds[1] for pp in polys.values()) - CEVRE,
          max(pp.bounds[2] for pp in polys.values()) + CEVRE, max(pp.bounds[3] for pp in polys.values()) + CEVRE]
    sonuc = {}
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_MAX_RETRY="5", GDAL_HTTP_RETRY_DELAY="3",
                      GDAL_HTTP_MULTIRANGE="YES", GDAL_HTTP_MERGE_CONSECUTIVE_RANGES="YES"):
        bantlar = ("lwir11", "red", "nir08", "qa_pixel") + (("swir16",) if "swir16" in a else ())
        ds = {k: rasterio.open(a[k]["href"] + "?" + tk) for k in bantlar}
        try:
            ref = ds["lwir11"]
            kb = ref.bounds
            x0, y0 = max(ub[0], kb.left), max(ub[1], kb.bottom)
            x1, y1 = min(ub[2], kb.right), min(ub[3], kb.top)
            if x1 - x0 < 300 or y1 - y0 < 300:
                return {}
            win = from_bounds(x0, y0, x1, y1, ref.transform).round_offsets().round_lengths()
            T = ref.window_transform(win)
            ham = {k: d.read(1, window=win, boundless=True, fill_value=0) for k, d in ds.items()}
        finally:
            for d in ds.values():
                d.close()
    H, W = ham["lwir11"].shape
    so, oo = _olcek(a["lwir11"])
    lst = np.where(ham["lwir11"] > 0, ham["lwir11"].astype(np.float32) * so + oo - 273.15, np.nan)
    sr, orr = _olcek(a["red"])
    red = ham["red"].astype(np.float32) * sr + orr
    nir = ham["nir08"].astype(np.float32) * sr + orr
    with np.errstate(divide="ignore", invalid="ignore"):
        ndvi = np.clip((nir - red) / (nir + red), -1, 1)
        ndmi = None
        if "swir16" in ham:
            sw = ham["swir16"].astype(np.float32) * sr + orr
            ndmi = np.clip((nir - sw) / (nir + sw), -1, 1)
    qa = ham["qa_pixel"].astype(np.uint32)
    temiz = (((qa >> 6) & 1) == 1) & (((qa >> 7) & 1) == 0) & (((qa >> 3) & 1) == 0) & (((qa >> 4) & 1) == 0) \
        & (((qa >> 1) & 1) == 0) & (qa != 1)
    gecerli = temiz & np.isfinite(lst) & (ham["red"] > 0) & (ham["nir08"] > 0)

    for al in alanlar:
        poly = polys[al["id"]]
        ic = poly.buffer(-15)
        if ic.is_empty or ic.area < 0.3 * poly.area:
            ic = poly
        icinde = rasterize([(mapping(ic), 1)], out_shape=(H, W), transform=T, fill=0, dtype="uint8").astype(bool)
        n_ic = int(icinde.sum())
        if n_ic < 4 or (icinde & np.isfinite(lst)).sum() < 0.8 * n_ic:
            continue
        g = icinde & gecerli
        oran = float(g.sum()) / n_ic
        kayit = {"t": tarih, "item": item["id"], "uydu": p.get("platform"), "temiz": round(oran, 3),
                 "saat": zaman.strftime("%H:%M")}
        if oran < 0.7:
            sonuc[al["id"]] = kayit
            continue
        # tarlanın etrafındaki 6 km'lik pencere
        bx0, by0, bx1, by1 = poly.bounds
        c0 = max(0, int((bx0 - CEVRE - T.c) / T.a))
        c1 = min(W, int(math.ceil((bx1 + CEVRE - T.c) / T.a)))
        r0 = max(0, int((T.f - (by1 + CEVRE)) / -T.e))
        r1 = min(H, int(math.ceil((T.f - (by0 - CEVRE)) / -T.e)))
        sl = (slice(r0, r1), slice(c0, c1))
        ken = _kenarlar(lst[sl], ndvi[sl], gecerli[sl])
        nd = float(np.mean(ndvi[g]))
        lt = float(np.mean(lst[g]))
        kayit.update({"lst": round(lt, 1), "ndvi": round(nd, 3)})
        if ndmi is not None and np.isfinite(ndmi[g]).any():
            kayit["ndmi"] = round(float(np.nanmean(ndmi[g])), 3)
        c = poly.centroid
        lon, lat = transform_geom(crs, "EPSG:4326", mapping(c))["coordinates"]
        ta = hava_sicakligi(lat, lon, zaman)
        if ta is not None:
            kayit.update({"hava": round(ta, 1), "dT": round(lt - ta, 1)})
        if ken:
            a0, b, t_islak = ken
            kuru = a0 + b * ndvi
            fark = kuru - t_islak
            kontrast = float(a0 + b * nd - t_islak)
            kayit.update({"kuru_kenar": round(float(a0 + b * nd), 1), "islak_kenar": round(t_islak, 1),
                          "kontrast": round(kontrast, 1)})
            with np.errstate(divide="ignore", invalid="ignore"):
                tvdi = np.clip((lst - t_islak) / fark, 0, 1)
            tvdi = np.where(g & (fark > 1), tvdi, np.nan)
            if np.isfinite(tvdi).sum() >= 4:
                v = tvdi[np.isfinite(tvdi)]
                kayit.update({"tvdi": round(float(v.mean()), 3), "tvdi_p90": round(float(np.percentile(v, 90)), 3),
                              "kuru_oran": round(float((v >= 0.6).mean()), 3)})
                kat = np.where(icinde, np.where(np.isfinite(tvdi), 1, 2), 0).astype(np.uint8)
                # resmi sadece tarlanın çevresi için kes
                fc0 = max(0, int((bx0 - 60 - T.c) / T.a))
                fc1 = min(W, int(math.ceil((bx1 + 60 - T.c) / T.a)))
                fr0 = max(0, int((T.f - (by1 + 60)) / -T.e))
                fr1 = min(H, int(math.ceil((T.f - (by0 - 60)) / -T.e)))
                kesit = (slice(fr0, fr1), slice(fc0, fc1))
                kayit["sinir"] = png_kaydet(tvdi[kesit], kat[kesit], T * Affine.translation(fc0, fr0), crs, TVDI_RENK,
                                            os.path.join(resim_klasoru, al["id"], f"{tarih}_isil.png"))
        sonuc[al["id"]] = kayit
    return sonuc
