"""Sentinel-2 görüntülerini bulur, tarla bazında NDVI / NDMI hesaplar ve PNG çizer."""
import logging
import math
import os

import numpy as np
import rasterio
import requests
from PIL import Image
from rasterio.features import rasterize
from rasterio.transform import Affine
from rasterio.warp import Resampling, calculate_default_transform, reproject, transform_geom
from rasterio.windows import from_bounds
from shapely.geometry import mapping, shape

from .ayarlar import TEMIZ_ORAN

log = logging.getLogger("uydu")

STAC = "https://earth-search.aws.element84.com/v1/search"
KOLEKSIYON = "sentinel-2-c1-l2a"
# Sen2Cor sahne sınıfları: 4 bitki, 5 çıplak toprak. Bulut, gölge, kar vb. dışarıda.
GECERLI_SCL = (4, 5)

GDAL_AYAR = dict(
    GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
    CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif,.TIF,.tiff",
    AWS_NO_SIGN_REQUEST="YES",
    GDAL_HTTP_MAX_RETRY="5",
    GDAL_HTTP_RETRY_DELAY="3",
    GDAL_HTTP_MULTIRANGE="YES",
    GDAL_HTTP_MERGE_CONSECUTIVE_RANGES="YES",
    VSI_CACHE="TRUE",
)

NDVI_RENK = [(-0.1, (165, 0, 38)), (0.15, (244, 109, 67)), (0.3, (254, 224, 139)),
             (0.45, (217, 239, 139)), (0.6, (102, 189, 99)), (0.75, (26, 152, 80)), (0.9, (0, 104, 55))]
NDMI_RENK = [(-0.3, (140, 45, 4)), (-0.1, (241, 105, 19)), (0.05, (253, 208, 162)),
             (0.2, (158, 202, 225)), (0.35, (66, 146, 198)), (0.5, (8, 81, 156))]


def ara(bbox, baslangic, bitis, max_bulut=85):
    """STAC araması; sayfaları takip eder."""
    govde = {
        "collections": [KOLEKSIYON],
        "bbox": bbox,
        "datetime": f"{baslangic}T00:00:00Z/{bitis}T23:59:59Z",
        "limit": 100,
        "query": {"eo:cloud_cover": {"lt": max_bulut}},
    }
    url, yontem, sonuc = STAC, "POST", []
    for _ in range(50):
        if yontem == "POST":
            r = requests.post(url, json=govde, timeout=90)
        else:
            r = requests.get(url, timeout=90)
        r.raise_for_status()
        d = r.json()
        sonuc += d.get("features", [])
        sonraki = [l for l in d.get("links", []) if l.get("rel") == "next"]
        if not sonraki:
            break
        n = sonraki[0]
        url, yontem = n["href"], n.get("method", "GET").upper()
        if yontem == "POST":
            govde = {**govde, **n.get("body", {})} if n.get("merge") else n.get("body", govde)
    return sonuc


def _epsg(item):
    p = item["properties"]
    if p.get("proj:epsg"):
        return int(p["proj:epsg"])
    return int(str(p.get("proj:code", "")).split(":")[-1])


def _olcek(asset, item):
    b = (asset.get("raster:bands") or [{}])[0]
    olcek = b.get("scale", 0.0001)
    ofset = b.get("offset")
    if ofset is None:
        try:
            ofset = -0.1 if float(item["properties"].get("s2:processing_baseline", "0")) >= 4 else 0.0
        except ValueError:
            ofset = 0.0
    return olcek, ofset


def _yon(dx, dy):
    adlar = ["doğu", "kuzeydoğu", "kuzey", "kuzeybatı", "batı", "güneybatı", "güney", "güneydoğu"]
    a = math.degrees(math.atan2(dy, dx)) % 360
    return adlar[int(((a + 22.5) % 360) // 45)]


def _renklendir(deger, kategori, renkler):
    """kategori: 0 dışarı, 1 geçerli, 2 bulutlu"""
    h, w = deger.shape
    rgba = np.zeros((h, w, 4), np.uint8)
    xs = [s[0] for s in renkler]
    v = np.nan_to_num(deger, nan=xs[0])
    for k in range(3):
        rgba[..., k] = np.interp(v, xs, [s[1][k] for s in renkler]).astype(np.uint8)
    rgba[..., 3] = np.where(kategori == 1, 235, 0)
    gri = kategori == 2
    rgba[gri] = (150, 150, 150, 170)
    return rgba


def png_kaydet(deger, kategori, t10, crs, renkler, yol):
    """UTM dizisini enlem-boylama çevirip PNG kaydeder; Leaflet sınırlarını döner."""
    h, w = deger.shape
    sol, ust = t10.c, t10.f
    sag, alt = sol + w * t10.a, ust + h * t10.e
    dt, dw, dh = calculate_default_transform(crs, "EPSG:4326", w, h, sol, alt, sag, ust)
    k = 3  # daha düzgün kenar için büyüt
    dt = dt * Affine.scale(1 / k)
    dw, dh = dw * k, dh * k
    d_deger = np.full((dh, dw), np.nan, np.float32)
    d_kat = np.zeros((dh, dw), np.uint8)
    reproject(deger.astype(np.float32), d_deger, src_transform=t10, src_crs=crs, dst_transform=dt,
              dst_crs="EPSG:4326", resampling=Resampling.nearest, src_nodata=np.nan, dst_nodata=np.nan)
    reproject(kategori, d_kat, src_transform=t10, src_crs=crs, dst_transform=dt,
              dst_crs="EPSG:4326", resampling=Resampling.nearest, src_nodata=0, dst_nodata=0)
    os.makedirs(os.path.dirname(yol), exist_ok=True)
    Image.fromarray(_renklendir(d_deger, d_kat, renkler), "RGBA").save(yol)
    bati, kuzey = dt.c, dt.f
    return [[round(kuzey + dh * dt.e, 7), round(bati, 7)], [round(kuzey, 7), round(bati + dw * dt.a, 7)]]


def isle_item(item, alanlar, resim_klasoru):
    """Bir uydu geçişini, kapsadığı tüm tarlalar için işler.

    alanlar: [{"id":..., "geom": GeoJSON (EPSG:4326)}]
    Döner: {alan_id: gözlem sözlüğü}
    """
    epsg = _epsg(item)
    crs = f"EPSG:{epsg}"
    a = item["assets"]
    tarih = item["properties"]["datetime"][:10]
    sonuc = {}
    with rasterio.Env(**GDAL_AYAR):
        ds = {k: rasterio.open(a[k]["href"]) for k in ("red", "nir", "swir16", "scl")}
        olc = {k: _olcek(a[k], item) for k in ("red", "nir", "swir16")}
        try:
            kb = ds["red"].bounds
            for alan in alanlar:
                g = transform_geom("EPSG:4326", crs, alan["geom"])
                poly = shape(g)
                x0, y0, x1, y1 = poly.bounds
                x0 = math.floor((x0 - 20) / 20) * 20
                y0 = math.floor((y0 - 20) / 20) * 20
                x1 = math.ceil((x1 + 20) / 20) * 20
                y1 = math.ceil((y1 + 20) / 20) * 20
                if x1 <= kb.left or x0 >= kb.right or y1 <= kb.bottom or y0 >= kb.top:
                    continue
                W, H = int((x1 - x0) / 10), int((y1 - y0) / 10)
                t10 = Affine(10, 0, x0, 0, -10, y1)

                def oku(d, cozunurluk):
                    win = from_bounds(x0, y0, x1, y1, d.transform).round_offsets().round_lengths()
                    arr = d.read(1, window=win, boundless=True, fill_value=0)
                    if cozunurluk == 20:
                        arr = np.repeat(np.repeat(arr, 2, 0), 2, 1)
                    out = np.zeros((H, W), arr.dtype)
                    out[: min(H, arr.shape[0]), : min(W, arr.shape[1])] = arr[:H, :W]
                    return out

                ham = {"red": oku(ds["red"], 10), "nir": oku(ds["nir"], 10),
                       "swir16": oku(ds["swir16"], 20), "scl": oku(ds["scl"], 20)}
                ic = poly.buffer(-10)  # kenardaki yol/hendek piksellerini at
                if ic.is_empty or ic.area < 0.4 * poly.area:
                    ic = poly
                icinde = rasterize([(mapping(ic), 1)], out_shape=(H, W), transform=t10,
                                   fill=0, dtype="uint8").astype(bool)
                n_ic = int(icinde.sum())
                if n_ic < 4:
                    continue
                veri = (ham["red"] > 0) & (ham["nir"] > 0) & (ham["swir16"] > 0) & (ham["scl"] > 0)
                if (icinde & veri).sum() < 0.8 * n_ic:
                    continue  # tarla bu karonun kenarında, başka karoda tam görünür
                refl = {k: ham[k].astype(np.float32) * olc[k][0] + olc[k][1] for k in olc}
                gecerli = icinde & veri & np.isin(ham["scl"], GECERLI_SCL)
                oran = float(gecerli.sum()) / n_ic
                kayit = {"t": tarih, "item": item["id"], "temiz": round(oran, 3),
                         "bulut_karo": item["properties"].get("eo:cloud_cover")}
                with np.errstate(divide="ignore", invalid="ignore"):
                    ndvi = (refl["nir"] - refl["red"]) / (refl["nir"] + refl["red"])
                    ndmi = (refl["nir"] - refl["swir16"]) / (refl["nir"] + refl["swir16"])
                ndvi = np.where(gecerli, np.clip(ndvi, -1, 1), np.nan)
                ndmi = np.where(gecerli, np.clip(ndmi, -1, 1), np.nan)
                kat = np.where(icinde, np.where(gecerli, 1, 2), 0).astype(np.uint8)

                if oran >= TEMIZ_ORAN:
                    v = ndvi[gecerli]
                    med = float(np.median(v))
                    kayit.update({
                        "ndvi": round(float(v.mean()), 3),
                        "ndvi_med": round(med, 3),
                        "ndvi_p10": round(float(np.percentile(v, 10)), 3),
                        "ndvi_p90": round(float(np.percentile(v, 90)), 3),
                        "ndmi": round(float(np.nanmean(ndmi[gecerli])), 3),
                    })
                    zayif = gecerli & (ndvi < med - 0.1) if med >= 0.3 else np.zeros_like(gecerli)
                    zo = float(zayif.sum()) / max(1, int(gecerli.sum()))
                    kayit["zayif"] = round(zo, 3)
                    if zo >= 0.05:
                        rr, cc = np.nonzero(zayif)
                        r0, c0 = np.nonzero(gecerli)
                        dx = (cc.mean() - c0.mean()) * 10
                        dy = -(rr.mean() - r0.mean()) * 10
                        kayit["yon"] = _yon(dx, dy) if math.hypot(dx, dy) > 0.12 * max(W, H) * 10 else "dağınık"
                    klasor = os.path.join(resim_klasoru, alan["id"])
                    kayit["sinir"] = png_kaydet(ndvi, kat, t10, crs, NDVI_RENK, os.path.join(klasor, f"{tarih}_ndvi.png"))
                    png_kaydet(ndmi, kat, t10, crs, NDMI_RENK, os.path.join(klasor, f"{tarih}_ndmi.png"))
                sonuc[alan["id"]] = kayit
        finally:
            for d in ds.values():
                d.close()
    return sonuc
