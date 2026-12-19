"""Geçmiş sezonlar: Sentinel-2 arşivinden NDVI serisi, sezon tespiti ve bu yılla karşılaştırma.

Sezon tespiti: NDVI eğrisinde en az 0,45'e çıkan ve öncesindeki çukurdan en az 0,20 yükselen her tepe
bir sezondur. Çıkış = çukurdan sonra NDVI'nın çukurun 0,10 üstüne kalıcı olarak çıktığı gün.
Tahmini ekim = çıkış - gecikme (kış tahılında 18, yaz ürününde 20 gün; kullanıcının verdiği gerçek ekim tarihlerinden ayarlandı).
Tür: çıkış Ekim–Şubat → kış tahılı, Mart–Ağustos → yaz ürünü (Eylül çıkışı ilkbaharda biterse kış).
"""
import datetime as dt
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np

from . import uydu

log = logging.getLogger("sezon")

BASLANGIC_YIL = 2018
GECIKME = {"kis": 18, "yaz": 20, "diger": 18}  # gün; 2022–2026 arası 35 sezonun gerçek ekim tarihinden ölçüldü (ortanca)
TUR_ADI = {"kis": "Kış tahılı", "yaz": "Yaz ürünü", "diger": "Diğer"}
URUN_GRUP = {"bugday": "kis", "arpa": "kis", "misir": "yaz"}


# ---------------- arşivden geçmiş seri ----------------
def ilerlet(alanlar, durum, gecmis, gozlem, bugun, butce_sn=12 * 60):
    """Eksik geçmiş yılları sırayla işler; süre bitince kaldığı yerden sonraki çalışmada devam eder."""
    bas = time.time()
    gd = durum.setdefault("gecmis", {})
    canli = {a["id"] for a in alanlar}
    for aid in list(gd):
        if aid not in canli:
            gd.pop(aid)
            gecmis.pop(aid, None)
    for a in alanlar:
        k = gd.get(a["id"])
        if not k or k.get("hash") != a["hash"]:
            ilk = min((o["t"] for o in gozlem.get(a["id"], [])), default=bugun.isoformat())
            gd[a["id"]] = {"hash": a["hash"], "bitis": ilk, "yillar": []}
            gecmis[a["id"]] = []
    for yil in range(BASLANGIC_YIL, bugun.year + 1):
        hedef = [a for a in alanlar if yil not in gd[a["id"]]["yillar"] and f"{yil}-01-01" < gd[a["id"]]["bitis"]]
        if not hedef:
            continue
        if time.time() - bas > butce_sn:
            log.info("Geçmiş: süre doldu, %d yılından devam edilecek", yil)
            return False
        son = min(f"{yil}-12-31", min(gd[a["id"]]["bitis"] for a in hedef))
        try:
            from shapely.geometry import shape
            sn = [shape(a["geom"]).bounds for a in hedef]
            bbox = [min(b[0] for b in sn), min(b[1] for b in sn), max(b[2] for b in sn), max(b[3] for b in sn)]
            itemler = uydu.ara(bbox, f"{yil}-01-01", son, max_bulut=60)
        except Exception as e:
            log.warning("Geçmiş %d araması başarısız: %s", yil, e)
            return False
        sonuc = {a["id"]: {} for a in hedef}
        hatali = 0
        with ThreadPoolExecutor(max_workers=8) as ex:
            isler = [ex.submit(uydu.isle_gecmis, it, hedef) for it in itemler]
            for f in as_completed(isler):
                try:
                    for aid, (t, oran, nd) in f.result().items():
                        if t < gd[aid]["bitis"] and (t not in sonuc[aid] or oran > sonuc[aid][t][0]):
                            sonuc[aid][t] = (oran, nd)
                except Exception as e:
                    hatali += 1
                    log.debug("geçmiş item hatası: %s", e)
        if itemler and hatali > len(itemler) * 0.2:
            log.warning("Geçmiş %d: %d/%d geçiş okunamadı, sonra tekrar denenecek", yil, hatali, len(itemler))
            continue
        for a in hedef:
            liste = [o for o in gecmis.setdefault(a["id"], []) if not o[0].startswith(str(yil))]
            liste += [[t, nd] for t, (oran, nd) in sonuc[a["id"]].items() if nd is not None]
            gecmis[a["id"]] = sorted(liste)
            gd[a["id"]]["yillar"].append(yil)
        log.info("Geçmiş %d: %d geçiş, %d tarla", yil, len(itemler), len(hedef))
    return True


# ---------------- sezon tespiti ----------------
def _seri(gecmis_liste, gozlem_liste):
    pts = {t: v for t, v in gecmis_liste if v is not None}
    for o in gozlem_liste:
        if o.get("ndvi") is not None:
            pts[o["t"]] = o["ndvi"]
    s = sorted((dt.date.fromisoformat(t).toordinal(), v) for t, v in pts.items())
    # bulut artığı gibi tek düşük noktaları at
    temiz = []
    for i, (g, v) in enumerate(s):
        if 0 < i < len(s) - 1:
            (g0, v0), (g1, v1) = s[i - 1], s[i + 1]
            if g1 - g0 <= 30 and v < min(v0, v1) - 0.12:
                continue
        temiz.append((g, v))
    return temiz


def _gunluk(s, bosluk=40):
    if len(s) < 3:
        return None, None
    g0, g1 = s[0][0], s[-1][0]
    gunler = np.arange(g0, g1 + 1)
    xs = np.array([g for g, _ in s])
    ys = np.array([v for _, v in s])
    deger = np.interp(gunler, xs, ys)
    sag = np.searchsorted(xs, gunler)
    sol = np.clip(sag - 1, 0, len(xs) - 1)
    sag = np.clip(sag, 0, len(xs) - 1)
    deger[(xs[sag] - xs[sol]) > bosluk] = np.nan
    return gunler, deger


def _yumusat(v, p=9):
    out = np.full_like(v, np.nan)
    h = p // 2
    for i in range(len(v)):
        w = v[max(0, i - h): i + h + 1]
        w = w[np.isfinite(w)]
        if w.size:
            out[i] = w.mean()
    return out


def bul(gecmis_liste, gozlem_liste, bugun):
    s = _seri(gecmis_liste, gozlem_liste)
    gunler, ham = _gunluk(s)
    if gunler is None:
        return [], s
    sm = _yumusat(ham)
    n = len(sm)
    tepeler = []
    for i in range(n):
        if not np.isfinite(sm[i]) or sm[i] < 0.45:
            continue
        w = sm[max(0, i - 45): i + 46]
        if sm[i] >= np.nanmax(w) and (not tepeler or i - tepeler[-1] > 60):
            tepeler.append(i)
    sezonlar, onceki = [], 0
    for i in tepeler:
        sol = sm[max(onceki, i - 200): i]
        if not np.isfinite(sol).any():
            continue
        j = max(onceki, i - 200) + int(np.nanargmin(sol))
        cukur = sm[j]
        if sm[i] - cukur < 0.2:
            continue
        cikis = None
        for k in range(j, i):
            if np.isfinite(ham[k]) and ham[k] >= cukur + 0.10 and np.nanmin(ham[k: min(i, k + 10) + 1]) >= cukur + 0.08:
                cikis = k
                break
        sag = sm[i: min(n, i + 150)]
        jr = i + int(np.nanargmin(sag)) if np.isfinite(sag).any() else None
        bitis = None
        if jr is not None and jr > i:
            esik = sm[jr] + 0.3 * (sm[i] - sm[jr])
            for k in range(i, jr + 1):
                if np.isfinite(sm[k]) and sm[k] <= esik:
                    bitis = k
                    break
        onceki = jr if jr is not None else i
        zirve = dt.date.fromordinal(int(gunler[i]))
        if (bugun - zirve).days < 30 or cikis is None:
            continue  # süren sezon ya da başlangıcı görülemeyen sezon
        c = dt.date.fromordinal(int(gunler[cikis]))
        b = dt.date.fromordinal(int(gunler[bitis])) if bitis is not None else None
        # tür, çıkış ayına göre: Ekim–Şubat kış tahılı, Mart–Ağustos yaz ürünü (ikinci ürün mısır Ağustos başında çıkar);
        # Eylül çıkışı ancak ilkbaharda biterse (erken ekilmiş kışlık) kış, yoksa diğer
        if c.month in (10, 11, 12, 1, 2):
            tur = "kis"
        elif 3 <= c.month <= 8:
            tur = "yaz"
        else:
            tur = "kis" if b and 3 <= b.month <= 6 and (b - c).days > 150 else "diger"
        gozlem_say = sum(1 for g, _ in s if gunler[j] <= g <= gunler[i])
        sezonlar.append({
            "id": zirve.strftime("%Y-%m"), "tur": tur, "cikis": c.isoformat(),
            "tahmini_ekim": (c - dt.timedelta(days=GECIKME[tur])).isoformat(),
            "zirve": zirve.isoformat(), "zirve_ndvi": round(float(sm[i]), 2),
            "bitis": dt.date.fromordinal(int(gunler[bitis])).isoformat() if bitis is not None else None,
            "guven": "iyi" if gozlem_say >= 6 else "düşük",
        })
    return sezonlar, s


def _duzeltme(sez, duz, idler):
    """Kullanıcı kaydı: önce sezon kimliğiyle; yoksa (sezon kimliği kaydıysa ya da kayıt hiçbir sezona
    bağlanamamışsa) en yakın zirve tarihiyle — yalnızca başka bir sezona ait olmayan ve türü uyan kayıtlar."""
    if sez["id"] in duz:
        return duz[sez["id"]]
    z = dt.date.fromisoformat(sez["zirve"])
    for k, d in duz.items():
        if k in idler or not d.get("zirve"):
            continue
        grup = URUN_GRUP.get(d.get("urun") or "")
        if grup and sez["tur"] not in (grup, "diger"):
            continue
        sinir = 20 if k.startswith("e") else 45
        if abs((dt.date.fromisoformat(d["zirve"]) - z).days) <= sinir:
            return d
    return {}


def karsilastir(ozellik, sezonlar, duz, seri, gozlem_liste, bugun):
    """Bu sezonu geçmiş sezonlarla ekimden sonraki gün sayısına göre hizalayıp karşılaştırır."""
    urun, ekim = ozellik.get("urun"), ozellik.get("ekim")
    idler = {s["id"] for s in sezonlar}
    for sz in sezonlar:  # kullanıcı düzeltmelerini sezonlara işle
        d = _duzeltme(sz, duz, idler)
        sz["urun"] = d.get("urun") or None
        sz["ekim"] = d.get("ekim") or None
    if urun not in URUN_GRUP or not ekim:
        return None
    grup = URUN_GRUP[urun]
    ekim_g = dt.date.fromisoformat(ekim)
    uzunluk = 260 if grup == "kis" else 170
    # aynı grup: buğday ve arpa birlikte (ilk aylarda benzer gelişir), mısır kendi başına;
    # ürünü girilmemiş sezonlarda aynı tür (kış tahılı / yaz ürünü), görüntüsü yeterliyse
    gecen = [s for s in sezonlar if s.get("urun") != "yok"
             and ((s["urun"] and URUN_GRUP.get(s["urun"]) == grup)
                  or (not s["urun"] and s["tur"] == grup and s["guven"] == "iyi"))]
    xs = np.array([g for g, _ in seri])
    ys = np.array([v for _, v in seri])
    egriler = []
    for s in gecen:
        e = dt.date.fromisoformat(s["ekim"] or s["tahmini_ekim"]).toordinal()
        m = (xs >= e) & (xs <= e + uzunluk)
        if m.sum() < 5:
            continue
        ad = {"bugday": "buğday", "arpa": "arpa", "misir": "mısır"}.get(s["urun"] or "", "")
        egriler.append({"etiket": f"{s['zirve'][:4]} {ad} ({'ekim girildi' if s['ekim'] else 'tahmini ekim'})".replace("  ", " "),
                        "girilen": bool(s["ekim"]),
                        "yil": int(s["zirve"][:4]), "nokta": [[int(g - e), round(float(v), 3)] for g, v in zip(xs[m], ys[m])]})
    bu = [[(dt.date.fromisoformat(o["t"]) - ekim_g).days, o["ndvi"]] for o in gozlem_liste
          if o.get("ndvi") is not None and o["t"] >= ekim]
    sonuc = {"egriler": egriler, "bu_yil": bu, "sezon_sayisi": len(egriler)}
    if not bu or not egriler:
        return sonuc
    g_son, v_son = bu[-1]
    degerler, girilen = [], 0
    for e in egriler:
        n = np.array(e["nokta"])
        if n[:, 0].min() <= g_son <= n[:, 0].max():
            i = np.searchsorted(n[:, 0], g_son)
            if i > 0 and n[i, 0] - n[i - 1, 0] <= 25:
                degerler.append(float(np.interp(g_son, n[:, 0], n[:, 1])))
                girilen += e["girilen"]
    sonuc.update({"gun": int(g_son), "deger": v_son, "n": len(degerler), "n_girilen": girilen})
    if degerler:
        sonuc.update({"ort": round(float(np.mean(degerler)), 3), "min": round(min(degerler), 3),
                      "max": round(max(degerler), 3)})
    return sonuc
