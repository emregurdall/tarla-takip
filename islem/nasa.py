"""NASA Earthdata kaynakları: ECOSTRESS yaprak sıcaklığı (70 m) ve GPM IMERG uydu yağışı (≈10 km).

Kimlik: EARTHDATA_USER / EARTHDATA_PASS ortam değişkenleri (GitHub gizli değerleri). İş akışı bunları
~/.netrc dosyasına da yazar; GDAL (rasterio) ECOSTRESS dosyalarını açarken oradan okur.
"""
import datetime as dt
import logging
import os
import re

import numpy as np
import rasterio
import requests
from rasterio.features import rasterize
from rasterio.warp import transform_geom
from rasterio.windows import from_bounds
from shapely.geometry import mapping, shape

log = logging.getLogger("nasa")

CMR = "https://cmr.earthdata.nasa.gov/search/granules.json"
URS = "urs.earthdata.nasa.gov"


def kimlik_var():
    return bool(os.environ.get("EARTHDATA_USER") and os.environ.get("EARTHDATA_PASS"))


class _Oturum(requests.Session):
    """Yönlendirmede kimliği yalnızca NASA giriş sunucusuna gönderir."""

    def rebuild_auth(self, istek, yanit):
        if "Authorization" in istek.headers:
            eski, yeni = requests.utils.urlparse(yanit.request.url).hostname, requests.utils.urlparse(istek.url).hostname
            if eski != yeni and yeni != URS and eski != URS:
                del istek.headers["Authorization"]


_oturum = None


def oturum():
    global _oturum
    if _oturum is None:
        _oturum = _Oturum()
        _oturum.auth = (os.environ.get("EARTHDATA_USER", ""), os.environ.get("EARTHDATA_PASS", ""))
    return _oturum


def granuller(kisa_ad, surum, bas, bit, bbox=None):
    p = {"short_name": kisa_ad, "version": surum, "temporal": f"{bas}T00:00:00Z,{bit}T23:59:59Z",
         "page_size": 200, "sort_key": "start_date"}
    if bbox:
        p["bounding_box"] = ",".join(f"{v:.5f}" for v in bbox)
    r = requests.get(CMR, params=p, timeout=60)
    r.raise_for_status()
    return r.json()["feed"]["entry"]


# ---------- GPM IMERG günlük yağış ----------

def _imerg_deger(granul, lat, lon):
    od = next((l["href"] for l in granul["links"] if "opendap" in l["href"]), None)
    if not od:
        return None
    i = int(round((lon + 179.95) / 0.1))
    j = int(round((lat + 89.95) / 0.1))
    r = oturum().get(od + f".ascii?precipitation[0:0][{i}:{i}][{j}:{j}]", timeout=60)
    r.raise_for_status()
    for satir in r.text.splitlines():
        if satir.startswith("precipitation.precipitation"):
            m = re.findall(r"-?\d+(?:\.\d+)?(?:[eE]-?\d+)?", satir.split(",")[-1])
            if m:
                v = float(m[-1])
                return None if v < 0 or v > 1000 else round(v, 1)
    return None


def imerg_gunluk(lat, lon, bas, bit, onbellek):
    """{tarih: mm} — Late (≈14 saat gecikme) varsa o, yoksa Early (≈4 saat). Önbellek: onbellek["imerg"]."""
    if not kimlik_var():
        return {}
    ob = onbellek.setdefault("imerg", {}).setdefault(f"{lat:.1f},{lon:.1f}", {})
    eksik = [d for d in (bas + dt.timedelta(days=k) for k in range((bit - bas).days + 1))
             if (ob.get(d.isoformat()) or {}).get("tur") != "L"]
    if not eksik:
        return {t: v["mm"] for t, v in ob.items() if bas.isoformat() <= t <= bit.isoformat()}
    for kisa, tur in (("GPM_3IMERGDL", "L"), ("GPM_3IMERGDE", "E")):
        try:
            gl = granuller(kisa, "07", min(eksik).isoformat(), max(eksik).isoformat())
        except Exception as e:
            log.warning("IMERG %s araması başarısız: %s", kisa, e)
            continue
        for g in gl:
            m = re.search(r"3IMERG\.(\d{8})", g["title"])
            if not m:
                continue
            t = dt.datetime.strptime(m[1], "%Y%m%d").date().isoformat()
            onceki = ob.get(t) or {}
            if onceki.get("tur") == "L" or (tur == "E" and onceki.get("tur") == "E"):
                continue
            try:
                v = _imerg_deger(g, lat, lon)
            except Exception as e:
                log.warning("IMERG %s %s okunamadı: %s", tur, t, e)
                continue
            if v is not None:
                ob[t] = {"mm": v, "tur": tur}
    # 60 günden eskiyi at
    for t in [t for t in ob if t < (bit - dt.timedelta(days=60)).isoformat()]:
        ob.pop(t)
    return {t: v["mm"] for t, v in ob.items() if bas.isoformat() <= t <= bit.isoformat()}


# ---------- ECOSTRESS yaprak sıcaklığı ----------

def ecostress_ara(bbox, bas, bit):
    """Gündüz (yerel 09–17) geçişleri."""
    out = []
    for g in granuller("ECO_L2T_LSTE", "002", bas.isoformat(), bit.isoformat(), bbox):
        if (g.get("day_night_flag") or "").upper() != "DAY":
            continue
        z = dt.datetime.fromisoformat(g["time_start"].replace("Z", "+00:00"))
        if not 6 <= z.hour < 14:  # UTC 06–14 = TR 09–17
            continue
        lst = next((l["href"] for l in g["links"] if l["href"].startswith("https") and l["href"].endswith("_LST.tif")), None)
        bulut = next((l["href"] for l in g["links"] if l["href"].startswith("https") and l["href"].endswith("_cloud.tif")), None)
        if lst:
            out.append({"id": g["title"], "zaman": z, "lst": lst, "bulut": bulut})
    return out


def ecostress_isle(gr, alanlar, hava_sicakligi):
    """alanlar: [{"id","geom"}] → {alan_id: kayıt}"""
    env = dict(GDAL_HTTP_COOKIEFILE=os.path.expanduser("~/cookies.txt"), GDAL_HTTP_COOKIEJAR=os.path.expanduser("~/cookies.txt"),
               GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_NETRC="YES", GDAL_HTTP_MAX_RETRY="4",
               GDAL_HTTP_RETRY_DELAY="3")
    sonuc = {}
    with rasterio.Env(**env):
        with rasterio.open(gr["lst"]) as ds:
            crs = ds.crs
            polys = {a["id"]: shape(transform_geom("EPSG:4326", crs, a["geom"])) for a in alanlar}
            ub = [min(p.bounds[0] for p in polys.values()) - 200, min(p.bounds[1] for p in polys.values()) - 200,
                  max(p.bounds[2] for p in polys.values()) + 200, max(p.bounds[3] for p in polys.values()) + 200]
            kb = ds.bounds
            if ub[2] < kb.left or ub[0] > kb.right or ub[3] < kb.bottom or ub[1] > kb.top:
                return {}
            win = from_bounds(*ub, ds.transform).round_offsets().round_lengths()
            T = ds.window_transform(win)
            lst = ds.read(1, window=win, boundless=True, fill_value=np.nan).astype(np.float32)
        bulut = np.zeros(lst.shape, bool)
        if gr.get("bulut"):
            try:
                with rasterio.open(gr["bulut"]) as dc:
                    bulut = dc.read(1, window=win, boundless=True, fill_value=1) > 0
            except Exception as e:
                log.info("ECOSTRESS bulut maskesi okunamadı: %s", e)
    lst_c = np.where((lst > 200) & (lst < 350) & ~bulut, lst - 273.15, np.nan)
    H, W = lst.shape
    tarih = (gr["zaman"] + dt.timedelta(hours=3)).date().isoformat()
    for a in alanlar:
        poly = polys[a["id"]]
        ic = poly.buffer(-20)
        if ic.is_empty or ic.area < 0.3 * poly.area:
            ic = poly
        m = rasterize([(mapping(ic), 1)], out_shape=(H, W), transform=T, fill=0, dtype="uint8", all_touched=False).astype(bool)
        n = int(m.sum())
        if n < 2:
            continue
        v = lst_c[m]
        temiz = float(np.isfinite(v).mean())
        kayit = {"t": tarih, "saat": (gr["zaman"] + dt.timedelta(hours=3)).strftime("%H:%M"), "kaynak": "ecostress",
                 "granul": gr["id"], "temiz": round(temiz, 2), "piksel": n}
        if temiz >= 0.7 and np.isfinite(v).sum() >= 2:
            lt = float(np.nanmean(v))
            kayit["lst"] = round(lt, 1)
            c = poly.centroid
            lon, lat = transform_geom(crs, "EPSG:4326", mapping(c))["coordinates"]
            ta = hava_sicakligi(lat, lon, gr["zaman"])
            if ta is not None:
                kayit.update({"hava": round(ta, 1), "dT": round(lt - ta, 1)})
        sonuc[a["id"]] = kayit
    return sonuc
