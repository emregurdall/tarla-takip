"""Ana program: GitHub Actions her çalıştığında bunu çalıştırır.

  python -m islem.calistir
"""
import datetime as dt
import hashlib
import json
import logging
import os
import shutil
import sys
import time
from zoneinfo import ZoneInfo

import numpy as np
from shapely.geometry import shape

from . import gubre, hava, karne, landsat, nasa, sezon, su, telegram, uydu, yaprak, yorum
from .ayarlar import GERIYE_GUN, SAKLANAN_RESIM, SULAMA_ADI, URUNLER

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s", stream=sys.stdout)
log = logging.getLogger("ana")

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(KOK, "docs")
VERI = os.path.join(DOCS, "veri")
SONUC = os.path.join(DOCS, "sonuc")
RESIM = os.path.join(SONUC, "img")
TZ = ZoneInfo("Europe/Istanbul")
SURE_SINIRI = 40 * 60  # uydu işleme için en fazla 40 dakika; kalan bir sonraki çalışmaya
SURUM = 3  # hesaplama yöntemi değişince artır: tüm geçmiş yeniden işlenir


def _dizi_klasoru():
    return os.path.join(SONUC, "dizi")


def dizi_oku(aid):
    try:
        with np.load(os.path.join(_dizi_klasoru(), f"{aid}.npz")) as z:
            d = {"t": str(z["t"]), "epsg": int(z["epsg"]), "x0": float(z["x0"]), "y1": float(z["y1"]), "ndvi": z["ndvi"]}
            if "ndre" in z.files:
                d["ndre"] = z["ndre"]
            return d
    except (FileNotFoundError, KeyError, ValueError, OSError):
        return None


def dizi_yaz(aid, d):
    os.makedirs(_dizi_klasoru(), exist_ok=True)
    ek = {"ndre": d["ndre"]} if d.get("ndre") is not None else {}
    np.savez_compressed(os.path.join(_dizi_klasoru(), f"{aid}.npz"), t=d["t"], epsg=d["epsg"], x0=d["x0"], y1=d["y1"],
                        ndvi=d["ndvi"], **ek)

DURUM_ADI = {"acil": "🔴 Sulama zamanı", "yakin": "🟠 Sulama yaklaşıyor", "izle": "🟡 Bu hafta sulama",
             "iyi": "🟢 Su yeterli", "sezon_disi": "⚪ Sezon dışı", "eksik": "⚪ Bilgi eksik"}


def oku(yol, varsayilan):
    try:
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return varsayilan


def yaz(yol, veri, girinti=None):
    os.makedirs(os.path.dirname(yol), exist_ok=True)
    tmp = yol + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False, indent=girinti, separators=None if girinti else (",", ":"))
    os.replace(tmp, yol)


def alanlari_yukle():
    fc = oku(os.path.join(VERI, "alanlar.geojson"), {"features": []})
    alanlar = []
    for f in fc.get("features", []):
        g = f.get("geometry") or {}
        if g.get("type") not in ("Polygon", "MultiPolygon"):
            continue
        p = f.get("properties") or {}
        aid = str(f.get("id") or p.get("id") or "")
        if not aid:
            continue
        alanlar.append({"id": aid, "geom": g, "p": p, "ad": p.get("ad") or aid,
                        "hash": hashlib.sha1(json.dumps(g, sort_keys=True).encode()).hexdigest()[:12]})
    return alanlar


def _yakin_ndvi(gozlemler, t, gun=10):
    """t tarihine en yakın (±gun) bulutsuz Sentinel NDVI'si."""
    g = dt.date.fromisoformat(t)
    aday = [(abs((dt.date.fromisoformat(o["t"]) - g).days), o["ndvi"]) for o in gozlemler if o.get("ndvi") is not None]
    aday = [x for x in aday if x[0] <= gun]
    return min(aday)[1] if aday else None


def alan_dekar(geom):
    """Yaklaşık alan (dekar), enlem-boylamdan yerel metreye çevirerek."""
    import shapely
    g = shape(geom)
    c = g.centroid
    olcek = np.array([111320 * np.cos(np.radians(c.y)), 110540])
    return shapely.transform(g, lambda xy: (xy - [c.x, c.y]) * olcek).area / 1000


def site_adresi():
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" in repo:
        sahip, ad = repo.split("/", 1)
        return f"https://{sahip.lower()}.github.io/{ad}/"
    return ""


def main():
    bugun = dt.datetime.now(TZ).date()
    baslama = time.time()
    alanlar = alanlari_yukle()
    durum = oku(os.path.join(SONUC, "durum.json"), {})
    gozlem = oku(os.path.join(SONUC, "gozlem.json"), {})
    onbellek = oku(os.path.join(SONUC, "hava_onbellek.json"), {})
    isil = oku(os.path.join(SONUC, "isil.json"), {})
    gecmis = oku(os.path.join(SONUC, "gecmis.json"), {})
    sezon_duz = oku(os.path.join(VERI, "sezonlar.json"), {})
    sulamalar = oku(os.path.join(VERI, "sulamalar.json"), [])
    tg_sulamalar = oku(os.path.join(SONUC, "tg_sulamalar.json"), [])
    gubreler = oku(os.path.join(VERI, "gubreler.json"), [])
    # Uydu ile model yağışı çok farklıyken senin cevabın (bot): {tarih: {"secim": u|m|o|b, "mm": sayı}}
    yagis_cevap = {r["t"]: r for r in oku(os.path.join(SONUC, "tg_yagis.json"), []) if r.get("t")}
    yagis_soru = {}
    # "Toprak nasıl?" cevapları (bot): [{"alan","t","secim": k|i|n|b,"olay"}]
    toprak_cevap = oku(os.path.join(SONUC, "tg_toprak.json"), [])
    toprak_soru = {}
    tg_gubreler = oku(os.path.join(SONUC, "tg_gubreler.json"), [])
    # Yaprak analizi: site sonuçları + bottaki "örnek aldım / yaptırmayacağım" cevapları
    yaprak_kayit = [r for r in oku(os.path.join(VERI, "yaprak.json"), []) + oku(os.path.join(SONUC, "tg_yaprak.json"), []) if isinstance(r, dict)]
    token = os.environ.get("TELEGRAM_TOKEN", "").strip()
    chat_id = (os.environ.get("TELEGRAM_CHAT_ID", "").strip() or durum.get("chat_id")
               or oku(os.path.join(SONUC, "bot_durum.json"), {}).get("chat_id"))
    log.info("%d tarla, bugün %s", len(alanlar), bugun)

    # Telegram'dan gelen mesajları ayrı çalışan bot (islem/bot.py) anında işler; burada yalnızca bildirim gönderilir.
    simdi = dt.datetime.now(TZ)
    mesai = 10 <= simdi.hour < 19  # otomatik bildirimler yalnızca 10:00–19:00 arası

    # Veri kaynaklarının sağlığı: en son ne zaman sorunsuz alındı (uzun süre alınamazsa Telegram'dan haber verilir)
    saglik = durum.setdefault("kaynak", {})

    def saglam(ad):
        saglik[ad] = simdi.isoformat(timespec="minutes")

    # ---------- 2. Uydu görüntüleri ----------
    islenen = durum.setdefault("islenen", {})
    canli = {a["id"] for a in alanlar}
    if durum.get("surum", 1) < SURUM:
        log.info("Hesaplama yöntemi güncellendi: tüm geçmiş yeniden işlenecek")
        islenen.clear()
        durum["surum"] = SURUM
    for aid in list(islenen):
        if aid not in canli:
            islenen.pop(aid)
            gozlem.pop(aid, None)
            shutil.rmtree(os.path.join(RESIM, aid), ignore_errors=True)
            try:
                os.remove(os.path.join(_dizi_klasoru(), f"{aid}.npz"))
            except FileNotFoundError:
                pass
    bas, diziler = {}, {}
    for a in alanlar:
        k = islenen.get(a["id"])
        if not k or k.get("hash") != a["hash"]:  # yeni ya da sınırı değişmiş tarla
            islenen[a["id"]] = {"hash": a["hash"], "items": []}
            gozlem[a["id"]] = []
            shutil.rmtree(os.path.join(RESIM, a["id"]), ignore_errors=True)
            bas[a["id"]] = bugun - dt.timedelta(days=GERIYE_GUN)
            diziler[a["id"]] = []
        else:
            bas[a["id"]] = bugun - dt.timedelta(days=15)
            d = dizi_oku(a["id"])
            diziler[a["id"]] = [d] if d else []
    yeni_goruntu = set()
    if alanlar:
        try:
            sinirlar = [shape(a["geom"]).bounds for a in alanlar]
            bbox = [min(b[0] for b in sinirlar), min(b[1] for b in sinirlar),
                    max(b[2] for b in sinirlar), max(b[3] for b in sinirlar)]
            itemler = uydu.ara(bbox, min(bas.values()).isoformat(), bugun.isoformat())
            itemler.sort(key=lambda i: i["properties"]["datetime"])
            log.info("%d uydu geçişi bulundu", len(itemler))
            if itemler:
                saglam("sentinel")
            for it in itemler:
                if time.time() - baslama > SURE_SINIRI:
                    log.warning("Süre sınırı: kalan görüntüler bir sonraki çalışmada işlenecek")
                    break
                t = it["properties"]["datetime"][:10]
                ib = it.get("bbox")
                hedef = []
                for a, b in zip(alanlar, sinirlar):
                    if it["id"] in islenen[a["id"]]["items"] or t < bas[a["id"]].isoformat():
                        continue
                    if ib and (b[2] < ib[0] or b[0] > ib[2] or b[3] < ib[1] or b[1] > ib[3]):
                        continue
                    hedef.append(a)
                if not hedef:
                    continue
                onceki = {}
                for a in hedef:
                    adaylar = [d for d in diziler[a["id"]] if d["t"] < t]
                    if adaylar:
                        onceki[a["id"]] = adaylar[-1]
                try:
                    sonuc = uydu.isle_item(it, hedef, RESIM, onceki)
                except Exception as e:
                    log.warning("%s işlenemedi: %s", it["id"], e)
                    continue
                for a in hedef:
                    islenen[a["id"]]["items"] = (islenen[a["id"]]["items"] + [it["id"]])[-400:]
                for aid, (kayit, dizi) in sonuc.items():
                    liste = gozlem.setdefault(aid, [])
                    eski = next((o for o in liste if o["t"] == kayit["t"]), None)
                    if eski and eski.get("temiz", 0) >= kayit["temiz"]:
                        continue
                    if eski:
                        liste.remove(eski)
                    liste.append(kayit)
                    liste.sort(key=lambda o: o["t"])
                    if dizi is not None:
                        dl = [d for d in diziler[aid] if d["t"] != dizi["t"]] + [dizi]
                        diziler[aid] = sorted(dl, key=lambda d: d["t"])[-3:]
                    if kayit.get("ndvi") is not None:
                        yeni_goruntu.add(aid)
                log.info("%s: %d tarla işlendi", it["id"], len(sonuc))
        except Exception as e:
            log.exception("Uydu araması başarısız: %s", e)
        for aid, dl in diziler.items():
            if dl:
                dizi_yaz(aid, dl[-1])

    # ---------- 2b. Landsat ısıl ----------
    ls = durum.setdefault("landsat", {})
    for aid in list(ls):
        if aid not in canli:
            ls.pop(aid)
            isil.pop(aid, None)
    ls_bas = {}
    for a in alanlar:
        k = ls.get(a["id"])
        kayip = any(o.get("sinir") and not os.path.exists(os.path.join(RESIM, a["id"], f"{o['t']}_isil.png"))
                    for o in isil.get(a["id"], []))  # Sentinel yeniden işlenince resim klasörü silinmiş olabilir
        if not k or k.get("hash") != a["hash"] or kayip:
            ls[a["id"]] = {"hash": a["hash"], "items": []}
            isil[a["id"]] = []
            ls_bas[a["id"]] = bugun - dt.timedelta(days=GERIYE_GUN)
        else:
            ls_bas[a["id"]] = bugun - dt.timedelta(days=20)
    if alanlar:
        try:
            sinirlar = [shape(a["geom"]).bounds for a in alanlar]
            bbox = [min(b[0] for b in sinirlar), min(b[1] for b in sinirlar),
                    max(b[2] for b in sinirlar), max(b[3] for b in sinirlar)]
            ls_item = landsat.ara(bbox, min(ls_bas.values()).isoformat(), bugun.isoformat())
            ls_item.sort(key=lambda i: i["properties"]["datetime"])
            log.info("%d Landsat geçişi bulundu", len(ls_item))
            saglam("landsat")
            sicaklik = lambda lat, lon, z: hava.saatlik_sicaklik(lat, lon, z, onbellek)  # noqa: E731
            for it in ls_item:
                if time.time() - baslama > SURE_SINIRI + 10 * 60:
                    log.warning("Süre sınırı: kalan Landsat görüntüleri bir sonraki çalışmada")
                    break
                t = it["properties"]["datetime"][:10]
                hedef = [a for a in alanlar if it["id"] not in ls[a["id"]]["items"] and t >= ls_bas[a["id"]].isoformat()]
                if not hedef:
                    continue
                try:
                    sonuc = landsat.isle_item(it, hedef, RESIM, sicaklik)
                except Exception as e:
                    log.warning("Landsat %s işlenemedi: %s", it["id"], e)
                    continue
                for a in hedef:
                    ls[a["id"]]["items"] = (ls[a["id"]]["items"] + [it["id"]])[-300:]
                for aid, kayit in sonuc.items():
                    liste = isil.setdefault(aid, [])
                    eski = next((o for o in liste if o["t"] == kayit["t"]), None)
                    if eski and eski.get("temiz", 0) >= kayit["temiz"]:
                        continue
                    if eski:
                        liste.remove(eski)
                    liste.append(kayit)
                    liste.sort(key=lambda o: o["t"])
                log.info("Landsat %s: %d tarla", it["id"], len(sonuc))
        except Exception as e:
            log.exception("Landsat araması başarısız: %s", e)

    # ---------- 2b2. ECOSTRESS (NASA, 70 m yaprak sıcaklığı) ----------
    eco = oku(os.path.join(SONUC, "ecostress.json"), {})
    for aid in [k for k in eco if k not in canli]:
        eco.pop(aid)
    if alanlar and nasa.kimlik_var():
        ed = durum.setdefault("ecostress", {"granuller": []})
        try:
            sinirlar = [shape(a["geom"]).bounds for a in alanlar]
            bbox = [min(b[0] for b in sinirlar), min(b[1] for b in sinirlar), max(b[2] for b in sinirlar), max(b[3] for b in sinirlar)]
            geri = 20 if ed["granuller"] else GERIYE_GUN
            grl = nasa.ecostress_ara(bbox, bugun - dt.timedelta(days=geri), bugun)
            log.info("%d gündüz ECOSTRESS geçişi bulundu", len(grl))
            saglam("ecostress")
            sicaklik = lambda lat, lon, z: hava.saatlik_sicaklik(lat, lon, z, onbellek)  # noqa: E731
            for gr in grl:
                if gr["id"] in ed["granuller"]:
                    continue
                if time.time() - baslama > SURE_SINIRI + 12 * 60:
                    log.warning("Süre sınırı: kalan ECOSTRESS geçişleri bir sonraki çalışmada")
                    break
                try:
                    sonuc = nasa.ecostress_isle(gr, [{"id": a["id"], "geom": a["geom"]} for a in alanlar], sicaklik)
                except Exception as e:
                    log.warning("ECOSTRESS %s işlenemedi: %s", gr["id"], e)
                    continue
                ed["granuller"] = (ed["granuller"] + [gr["id"]])[-400:]
                for aid, kayit in sonuc.items():
                    liste = [o for o in eco.setdefault(aid, []) if o.get("granul") != kayit["granul"]]
                    liste.append(kayit)
                    eco[aid] = sorted(liste, key=lambda o: (o["t"], o["saat"]))[-80:]
                log.info("ECOSTRESS %s: %d tarla", gr["id"], len(sonuc))
        except Exception as e:
            log.exception("ECOSTRESS araması başarısız: %s", e)
    # Aynı geçişte yeşil tarlalara göre ne kadar sıcak (göreli)
    for aid, liste in eco.items():
        for o in liste:
            if o.get("lst") is None or "goreli" in o:
                continue
            ndvi_o = _yakin_ndvi(gozlem.get(aid, []), o["t"])
            o["ndvi"] = ndvi_o
            diger = [x["lst"] for k, l2 in eco.items() if k != aid for x in l2
                     if x.get("granul") == o["granul"] and x.get("lst") is not None
                     and (_yakin_ndvi(gozlem.get(k, []), x["t"]) or 0) >= 0.5]
            if len(diger) >= 2:
                o["goreli"] = round(o["lst"] - float(np.median(diger)), 1)

    # Landsat NDVI ile Sentinel boşluklarını doldur (aynı gün çiftlerinden sapma düzeltmesi)
    ciftler = []
    for aid, liste in isil.items():
        s_obs = [o for o in gozlem.get(aid, []) if o.get("ndvi") is not None]
        for o in liste:
            if o.get("ndvi") is None or o.get("temiz", 0) < 0.7:
                continue
            yakin = [x for x in s_obs if abs((dt.date.fromisoformat(x["t"]) - dt.date.fromisoformat(o["t"])).days) <= 1]
            if yakin:
                ciftler.append(o["ndvi"] - yakin[0]["ndvi"])
    ls_sapma = float(np.median(ciftler)) if len(ciftler) >= 5 else 0.0
    gozlem_l = {}
    for aid, liste in isil.items():
        s_gun = [dt.date.fromisoformat(o["t"]) for o in gozlem.get(aid, []) if o.get("ndvi") is not None]
        for o in liste:
            if o.get("ndvi") is None or o.get("temiz", 0) < 0.7:
                continue
            g = dt.date.fromisoformat(o["t"])
            if any(abs((g - x).days) <= 3 for x in s_gun):
                continue
            gozlem_l.setdefault(aid, []).append({"t": o["t"], "ndvi": round(o["ndvi"] - ls_sapma, 3),
                                                 **({"ndmi": o["ndmi"]} if o.get("ndmi") is not None else {}),
                                                 "kaynak": "landsat"})
    if ciftler:
        log.info("Landsat-Sentinel NDVI sapması %.3f (%d çift)", ls_sapma, len(ciftler))

    # ---------- 2c. Geçmiş yıllar (Sentinel-2 arşivi) ----------
    if alanlar:
        try:
            sezon.ilerlet(alanlar, durum, gecmis, gozlem, bugun, butce_sn=max(60, 45 * 60 - (time.time() - baslama)))
        except Exception as e:
            log.exception("Geçmiş yıllar işlenemedi: %s", e)

    # ---------- 3. Hava ve su bilançosu ----------
    tum_sulama = [s for s in sulamalar + tg_sulamalar if s.get("alan") and s.get("t")]
    hava_veri, bilanco = {}, {}
    gruplar = {}
    for a in alanlar:
        p = a["p"]
        if p.get("urun") in URUNLER and p.get("ekim"):
            c = shape(a["geom"]).centroid
            gruplar.setdefault(hava.anahtar(c.y, c.x), []).append((a, c))
    for key, liste in gruplar.items():
        try:
            ekimler = [dt.date.fromisoformat(a["p"]["ekim"]) for a, _ in liste]
            # ilkbahar/yaz ekiminde toprağın ekim günkü nemi için önceki 120 gün de gerekir
            bas_t = min([e - dt.timedelta(days=120) if 4 <= e.month <= 9 else e for e in ekimler] + [bugun])
            c = liste[0][1]
            hava_veri[key] = hava.gunluk(c.y, c.x, bas_t, bugun, onbellek)
            saglam("hava")
        except Exception as e:
            log.warning("Hava verisi alınamadı (%s): %s", key, e)
            continue
        hv = hava_veri[key]
        try:  # uydu yağışı (IMERG): geçmiş günlerde model yağışıyla ortalaması
            im = nasa.imerg_gunluk(c.y, c.x, max(bas_t, bugun - dt.timedelta(days=45)), bugun - dt.timedelta(days=1), onbellek)
            if any(t >= (bugun - dt.timedelta(days=4)).isoformat() for t in im):
                saglam("imerg")
            for t, mm in im.items():
                w = hv.get(t)
                if w and not w.get("tahmin") and w.get("p") is not None:
                    w["p_model"], w["p_uydu"] = w["p"], mm
                    w["p"] = round((w["p"] + mm) / 2, 1)
                    pm = w["p_model"]
                    if (max(pm, mm) >= YAGIS_SORU_MM and abs(pm - mm) >= YAGIS_SORU_MM
                            and max(pm, mm) >= 3 * max(min(pm, mm), 1) and t >= (bugun - dt.timedelta(days=7)).isoformat()):
                        o = yagis_soru.get(t)
                        if not o or abs(pm - mm) > abs(o["pm"] - o["pu"]):
                            yagis_soru[t] = {"pm": pm, "pu": mm}
            for t, w in hv.items():  # senin cevabın her şeyden önce gelir
                r = yagis_cevap.get(t)
                if not r or w.get("tahmin"):
                    continue
                if r.get("mm") is not None:
                    w["p"], w["p_kaynak"] = float(r["mm"]), "sen"
                elif r.get("secim") == "u" and w.get("p_uydu") is not None:
                    w["p"], w["p_kaynak"] = w["p_uydu"], "uydu"
                elif r.get("secim") == "m" and w.get("p_model") is not None:
                    w["p"], w["p_kaynak"] = w["p_model"], "model"
        except Exception as e:
            log.warning("IMERG alınamadı: %s", e)
        try:  # yağış olasılığı (çoklu tahmin)
            olas = hava.yagis_olasiligi(c.y, c.x, onbellek)
            if olas:
                saglam("olasilik")
            for t, o in olas.items():
                if t in hv:
                    hv[t]["olas"] = o
        except Exception as e:
            log.warning("Yağış olasılığı alınamadı: %s", e)
    for a in alanlar:
        p = a["p"]
        hv = None
        if p.get("urun") in URUNLER and p.get("ekim"):
            c = shape(a["geom"]).centroid
            hv = hava_veri.get(hava.anahtar(c.y, c.x))
        if hv is None and p.get("urun") in URUNLER and p.get("ekim"):
            bilanco[a["id"]] = {"durum": "eksik", "neden": "hava"}
            continue
        try:
            kuru = [r["t"] for r in toprak_cevap if r.get("alan") == a["id"] and r.get("secim") == "k"
                    and p.get("ekim") and r["t"] >= p["ekim"]]
            bilanco[a["id"]] = su.bilanco(p, hv or {}, sorted(gozlem.get(a["id"], []) + gozlem_l.get(a["id"], []), key=lambda o: o["t"]),
                                          [s for s in tum_sulama if s["alan"] == a["id"]], bugun, kuru)
        except Exception as e:
            log.exception("Su bilançosu hatası (%s): %s", a["id"], e)
            bilanco[a["id"]] = {"durum": "eksik", "neden": "hata"}

    # ---------- 3b. Gübre ----------
    gubre_sonuc = {}

    def gubre_hesapla(a, mesgul=()):
        p = a["p"]
        if p.get("urun") not in URUNLER or not p.get("ekim"):
            return None
        c = shape(a["geom"]).centroid
        hv = hava_veri.get(hava.anahtar(c.y, c.x)) or {}
        kardes = []
        temiz = [o for o in gozlem.get(a["id"], []) if o.get("ndvi") is not None]
        for d in alanlar:
            if d["id"] == a["id"] or d["p"].get("urun") != p.get("urun") or not d["p"].get("ekim") or not temiz:
                continue
            if abs((dt.date.fromisoformat(d["p"]["ekim"]) - dt.date.fromisoformat(p["ekim"])).days) > 10:
                continue
            dt_temiz = [o for o in gozlem.get(d["id"], []) if o.get("ndvi") is not None]
            if dt_temiz and abs((dt.date.fromisoformat(dt_temiz[-1]["t"]) - dt.date.fromisoformat(temiz[-1]["t"])).days) <= 6:
                kardes.append(dt_temiz[-1])
        kayit = [r for r in gubreler + tg_gubreler if r.get("alan") == a["id"] and r.get("t") and r.get("urun") and r.get("kg")]
        return gubre.hesapla(a, p, hv, gozlem.get(a["id"], []), bilanco.get(a["id"]), kayit, kardes, a["dekar"], bugun,
                             simdi.hour if simdi.date() == bugun else None, mesgul,
                             (durum.get("gubre", {}).get("imza", {}).get(a["id"]) or {}).get("imza", ""), yaprak_kayit)

    for a in alanlar:
        a["dekar"] = alan_dekar(a["geom"])
        try:
            gubre_sonuc[a["id"]] = gubre_hesapla(a)
        except Exception as e:
            log.exception("Gübre hesabı hatası (%s): %s", a["id"], e)
            gubre_sonuc[a["id"]] = None
    # Damla tarlalar aynı tankları kullanıyor: önce dönemi en erken kapanan tarla gün seçer, diğeri başka güne kayar
    damla = [a for a in alanlar if (gubre_sonuc.get(a["id"]) or {}).get("yontem") == "damla"
             and (gubre_sonuc[a["id"]].get("bu_hafta") or {}).get("karar") == "uygula"]
    damla.sort(key=lambda a: gubre_sonuc[a["id"]]["bu_hafta"].get("son") or "9999")
    mesgul = set()
    for a in damla:
        try:
            if mesgul:
                gubre_sonuc[a["id"]] = gubre_hesapla(a, mesgul)
            h = gubre_sonuc[a["id"]].get("bu_hafta") or {}
            mesgul |= {x for x in [h.get("gun")] + [y.get("gun") for y in (h.get("karisim") or {}).get("ayri", [])] if x}
        except Exception as e:
            log.exception("Gübre hesabı hatası (%s): %s", a["id"], e)

    yaprak_durum = {}
    for a in alanlar:
        g = gubre_sonuc.get(a["id"])
        try:
            yaprak_durum[a["id"]] = yaprak.durum(a["id"], a["p"], g["evreler"], g["adimlar"], yaprak_kayit, bugun) if g else []
        except Exception as e:
            log.exception("Yaprak analizi hatası (%s): %s", a["id"], e)
            yaprak_durum[a["id"]] = []

    # ---------- 4. Yorum ve uyarılar ----------
    cikti, tum_uyari = [], []
    # Aynı uydu geçişinde her yeşil tarlanın klorofil (NDRE) değişimi: hepsi birden düştüyse sebep ışık/atmosferdir
    dre_gun = {}
    for aid, liste in gozlem.items():
        tz = [o for o in liste if o.get("ndre") is not None and o.get("ndvi") is not None]
        for i in range(1, len(tz)):
            if tz[i]["ndvi"] >= 0.3 and 0 < (dt.date.fromisoformat(tz[i]["t"]) - dt.date.fromisoformat(tz[i - 1]["t"])).days <= 30:
                dre_gun.setdefault(tz[i]["t"], {})[aid] = tz[i]["ndre"] - tz[i - 1]["ndre"]
    for a in alanlar:
        p, b = a["p"], bilanco.get(a["id"], {"durum": "eksik"})
        temiz = [o for o in gozlem.get(a["id"], []) if o.get("ndvi") is not None]
        kardes = []
        for d in alanlar:
            if d["id"] == a["id"] or d["p"].get("urun") != p.get("urun") or not p.get("ekim") or not d["p"].get("ekim"):
                continue
            if abs((dt.date.fromisoformat(d["p"]["ekim"]) - dt.date.fromisoformat(p["ekim"])).days) > 7:
                continue
            if temiz:  # ekimden sonraki aynı gündeki değer: birkaç gün geç ekilen tarla haksız yere "geride" sayılmasın
                yas = dt.date.fromisoformat(temiz[-1]["t"]) - dt.date.fromisoformat(p["ekim"])
                n = su.ndvi_gunluk(sorted((dt.date.fromisoformat(o["t"]), o["ndvi"]) for o in gozlem.get(d["id"], [])
                                          if o.get("ndvi") is not None and o["t"] >= d["p"]["ekim"]),
                                   dt.date.fromisoformat(d["p"]["ekim"]) + yas, pencere=6)
                if n is not None:
                    kardes.append(n)
        diger_dre = [v for k, v in dre_gun.get(temiz[-1]["t"] if temiz else "", {}).items() if k != a["id"]]
        yorumlar, uyarilar = yorum.uret(p, b, gozlem.get(a["id"], []), kardes, bugun, diger_dre)
        try:
            sz, sz_uyari, sz_ek = yorum.susuzluk(p, b, gozlem.get(a["id"], []), isil.get(a["id"], []), bugun,
                                                 eco.get(a["id"], []))
        except Exception as e:
            log.exception("Susuzluk değerlendirmesi hatası (%s): %s", a["id"], e)
            sz, sz_uyari, sz_ek = None, [], []
        if ((b.get("silaj") or {}).get("kes")):  # biçime az kala susuzluk uyarısı sulamaya yönlendirmesin
            sz_uyari = [u for u in sz_uyari if u["seviye"] != "susuzluk" and not u["anahtar"].startswith("celiski")]
        if sz and sz["karar"] != "yok":
            yorumlar.insert(0, f"{sz['baslik']}: {sz['ozet']}")
        yorumlar += sz_ek
        # Senin son toprak gözlemin (5 gün geçerli): ıslak ya da normal dediysen susuzluk uyarısı gönderilmez
        son_toprak = next((r for r in reversed(toprak_cevap) if r.get("alan") == a["id"] and r.get("secim") in ("k", "i", "n")
                           and (bugun - dt.date.fromisoformat(r["t"])).days <= 5), None)
        if son_toprak and son_toprak["secim"] in ("i", "n"):
            sz_uyari = [u for u in sz_uyari if u["seviye"] != "susuzluk" and not u["anahtar"].startswith("celiski")]
            yorumlar.insert(0, ({"i": "Senin gözlemin: toprak ıslak. Uydudaki stres büyük olasılıkla fazla sudan (kökler havasız); "
                                      "sulama gerekmez, su birikiyorsa çıkış yolu aç.",
                                 "n": "Senin gözlemin: toprak normal nemli. Uydudaki stresin sebebi su gibi görünmüyor; "
                                      "yaprakları hastalık, zararlı ve sararma için kontrol et."}[son_toprak["secim"]])
                            + f" ({dt.date.fromisoformat(son_toprak['t']).strftime('%d.%m')}; 5 gün susuzluk uyarısı gönderilmez)")
        elif son_toprak:
            yorumlar.insert(0, f"Senin gözlemin: toprak kuru ({dt.date.fromisoformat(son_toprak['t']).strftime('%d.%m')}). "
                               "Su hesabı o günden itibaren buna göre düzeltildi.")
        uyarilar += sz_uyari
        # Uydu stres gösteriyor ama su hesabı toprağı dolu diyorsa: tarlaya bakıp söylemen için sor
        if sz and b.get("durum") in ("iyi", "izle") and (b.get("doluluk") or 0) >= 60 and not son_toprak:
            isil_k = sz["kanitlar"][1] if len(sz["kanitlar"]) > 1 else {}
            uydu_var = [x for x in sz["kanitlar"][1:] if x["durum"] == "var"]
            if isil_k.get("durum") == "var" or len(uydu_var) >= 2:
                toprak_soru[a["id"]] = {"ad": a["ad"], "doluluk": b.get("doluluk"), "olay": max([x["tarih"] for x in uydu_var if x.get("tarih")] or [bugun.isoformat()]),
                                        "kanit": "; ".join(f"{x['ad']}: {x['deger']}" for x in uydu_var)}
        try:
            sezonlar, seri = sezon.bul(gecmis.get(a["id"], []), gozlem.get(a["id"], []), bugun)
            kars = sezon.karsilastir(p, sezonlar, sezon_duz.get(a["id"], {}), seri, gozlem.get(a["id"], []), bugun)
            gy, gu = yorum.gecmis_yorum(kars, bugun)
            yorumlar += gy
            uyarilar += gu
        except Exception as e:
            log.exception("Sezon karşılaştırma hatası (%s): %s", a["id"], e)
            sezonlar, kars = [], None
        gdu = durum.get("gecmis", {}).get(a["id"], {})
        for u in uyarilar:
            tum_uyari.append((a, u))
        cikti.append({
            "id": a["id"], "ad": a["ad"], "ozellik": p, "durum": b.get("durum", "eksik"),
            "su": b, "yorum": yorumlar, "uyarilar": uyarilar,
            "gozlem": gozlem.get(a["id"], []),
            "isil": isil.get(a["id"], []),
            "gozlem_l": gozlem_l.get(a["id"], []),
            "ecostress": eco.get(a["id"], [])[-40:],
            "susuzluk": sz,
            "sezonlar": sezonlar,
            "gecmis_kars": kars,
            "gecmis_durum": {"yillar": sorted(gdu.get("yillar", [])), "ilk_yil": sezon.BASLANGIC_YIL,
                             "son_yil": int(gdu.get("bitis", bugun.isoformat())[:4])},
            "saglik": [u["metin"] for u in uyarilar if u["seviye"] in ("saglik", "hava")],
            "dekar": round(a["dekar"], 1),
            "gubre": gubre_sonuc.get(a["id"]),
            "yaprak": yaprak_durum.get(a["id"], []),
        })

    # ---------- 4b. Sezon karnesi ----------
    karneler = oku(os.path.join(SONUC, "karneler.json"), {})
    karneler = {x: k for x, k in karneler.items() if k["alan"] in {a["id"] for a in alanlar}}
    hasatlar = [r for r in oku(os.path.join(VERI, "hasatlar.json"), []) + oku(os.path.join(SONUC, "tg_hasatlar.json"), []) if isinstance(r, dict)]
    yeni_karne = []
    for a, c in zip(alanlar, cikti):
        p, b = a["p"], bilanco.get(a["id"]) or {}
        try:
            if p.get("urun") not in URUNLER or not p.get("ekim") or p["ekim"] >= bugun.isoformat():
                continue
            eski = karneler.get(f"{a['id']}|{p['ekim']}")
            son = p["hasat"] if (p.get("hasat") or "") > p["ekim"] else None
            _, seri = sezon.bul(gecmis.get(a["id"], []), gozlem.get(a["id"], []), bugun)
            seri = [(dt.date.fromordinal(g).isoformat(), v) for g, v in seri]
            if not b.get("gunler_tum"):  # sezon kapandı: su hesabını hasat gününe kadar yeniden yap
                orta = shape(a["geom"]).centroid
                hv = hava_veri.get(hava.anahtar(orta.y, orta.x))
                if hv and son:
                    nokta = {**((eski or {}).get("ndvi") or {}), **dict(seri)}
                    kuru = [r["t"] for r in toprak_cevap if r.get("alan") == a["id"] and r.get("secim") == "k" and r["t"] >= p["ekim"]]
                    b = su.bilanco(p, hv, [{"t": t, "ndvi": v} for t, v in sorted(nokta.items())],
                                   [s for s in tum_sulama if s["alan"] == a["id"]], min(bugun, dt.date.fromisoformat(son)), kuru)
            yeni_karne.append(karne.hesapla(eski, a, p, a["dekar"], b, gubreler + tg_gubreler, gubre_sonuc.get(a["id"]),
                                            c["sezonlar"], seri, c["uyarilar"], bugun))
        except Exception as e:
            log.exception("Karne hatası (%s): %s", a["id"], e)
    try:
        karneler = karne.guncelle(karneler, yeni_karne, hasatlar)
    except Exception as e:
        log.exception("Karne karşılaştırma hatası: %s", e)
    for c in cikti:
        c["su"].pop("gunler_tum", None)
        c["karneler"] = [karne.sayfa(k) for k in sorted(karneler.values(), key=lambda k: k["ekim"], reverse=True)
                         if k["alan"] == c["id"] and "yorum" in k]

    # ---------- 5. Bildirim ----------
    gonderilen = durum.setdefault("gonderilen", {})
    for a in alanlar:  # su durumu düzelince eski su uyarılarını sıfırla
        if bilanco.get(a["id"], {}).get("durum") not in ("acil", "yakin"):
            for k in [k for k in gonderilen if k.startswith(a["id"] + "|su:")]:
                gonderilen.pop(k)
    bekleme = {"acil": 2, "yakin": 4}  # gün; tarihli uyarılar zaten bir kez gider
    gidecek = {}
    for a, u in tum_uyari:
        k = f"{a['id']}|{u['anahtar']}"
        son = gonderilen.get(k)
        if son and (bugun - dt.date.fromisoformat(son)).days < u.get("tekrar", bekleme.get(u["seviye"], 10 ** 6)):
            continue
        if u["seviye"] == "yakin" and gonderilen.get(f"{a['id']}|su:acil"):
            continue
        gidecek.setdefault(a["id"], (a, []))[1].append(u)
    for k in [k for k, v in gonderilen.items()
              if (bugun - dt.date.fromisoformat(v)).days > 120 or k.split("|")[0] not in canli]:
        gonderilen.pop(k)
    adres = site_adresi()
    def dene(ad, fn, *args):  # biri hata verirse diğer bildirimler yine de gitsin
        try:
            fn(*args)
        except Exception as e:
            log.exception("Telegram bildirimi gönderilemedi (%s): %s", ad, e)

    if token and chat_id:
        try:
            if gidecek and mesai:
                satirlar = [f"<b>Tarla takip</b> · {bugun.strftime('%d.%m.%Y')}"]
                for aid, (a, us) in gidecek.items():
                    p = a["p"]
                    alt = ", ".join(x for x in [URUNLER.get(p.get("urun"), {}).get("ad"), SULAMA_ADI.get(p.get("sulama"))] if x)
                    satirlar.append(f"\n<b>{telegram_kacis(a['ad'])}</b>" + (f" ({alt})" if alt else ""))
                    for u in us:
                        isaret = {"su:acil": "🔴", "su:yakin": "🟠", "don": "❄️", "sicak": "🌡",
                                  "su_birikintisi": "🌊", "susuzluk": "🥵", "celiski": "⚠️", "silaj_su": "💧", "silaj_bic": "🌾", "silaj_gec": "🌾"}.get(u["anahtar"].split(":")[0] if not u["anahtar"].startswith("su:") else u["anahtar"], "🌱")
                        satirlar.append(f"{isaret} {u['metin']}")
                    if adres:
                        satirlar.append(f'<a href="{adres}#{aid}">Haritada aç</a>')
                telegram.gonder(token, chat_id, "\n".join(satirlar))
                for aid, (a, us) in gidecek.items():  # yalnızca gerçekten gidince işaretle
                    for u in us:
                        gonderilen[f"{aid}|{u['anahtar']}"] = bugun.isoformat()
        except Exception as e:
            log.exception("Telegram'a gönderilemedi: %s", e)
        if mesai:
            havasiz = {a["id"] for a in alanlar if (bilanco.get(a["id"]) or {}).get("neden") == "hava"}
            dene("gübre", gubre_bildir, token, chat_id, alanlar, gubre_sonuc, durum, bugun, adres, havasiz)
            dene("yaprak analizi", yaprak_bildir, token, chat_id, alanlar, yaprak_durum, durum, bugun)
            dene("yağış sorusu", yagis_sor, token, chat_id, yagis_soru, yagis_cevap, durum)
            dene("toprak sorusu", toprak_sor, token, chat_id, toprak_soru, toprak_cevap, durum, bugun)
            dene("karne", karne_bildir, token, chat_id, karneler, bugun, adres)
            dene("veri kaynakları", kaynak_bildir, token, chat_id, durum, simdi)
    if gidecek and not (token and chat_id):
        log.info("Telegram ayarlı değil; %d tarla için uyarı gönderilmedi", len(gidecek))
    elif gidecek and not mesai:
        log.info("Bildirim saatleri dışında; %d tarlanın uyarısı 10:00'dan sonra gidecek", len(gidecek))

    # ---------- 6. Kaydet ----------
    for c in cikti:  # eski ısıl resimleri temizle
        for o in [o for o in c["isil"] if o.get("sinir")][:-SAKLANAN_RESIM]:
            o.pop("sinir", None)
            try:
                os.remove(os.path.join(RESIM, c["id"], f"{o['t']}_isil.png"))
            except FileNotFoundError:
                pass
    for c in cikti:  # eski resimleri temizle
        temiz = [o for o in c["gozlem"] if o.get("sinir")]
        for o in temiz[:-SAKLANAN_RESIM]:
            o.pop("sinir", None)
            for tur in ("ndvi", "ndmi", "ndre", "fark"):
                try:
                    os.remove(os.path.join(RESIM, c["id"], f"{o['t']}_{tur}.png"))
                except FileNotFoundError:
                    pass
    son_goruntu = max((o["t"] for g in gozlem.values() for o in g), default=None)
    yaz(os.path.join(SONUC, "veri.json"), {
        "guncelleme": dt.datetime.now(TZ).isoformat(timespec="minutes"),
        "bugun": bugun.isoformat(), "son_goruntu": son_goruntu,
        "telegram": bool(token and chat_id), "kaynak_sorun": kaynak_sorunlari(durum, simdi), "alanlar": cikti,
    })
    yaz(os.path.join(SONUC, "karneler.json"), karneler, 1)
    yaz(os.path.join(SONUC, "gozlem.json"), gozlem)
    yaz(os.path.join(SONUC, "isil.json"), isil)
    yaz(os.path.join(SONUC, "gecmis.json"), gecmis)
    yaz(os.path.join(SONUC, "hava_onbellek.json"), onbellek)
    yaz(os.path.join(SONUC, "ecostress.json"), eco, 1)
    yaz(os.path.join(SONUC, "durum.json"), durum, 1)
    log.info("Bitti (%.0f sn). Yeni görüntülü tarla: %d, gönderilen uyarı: %d",
             time.time() - baslama, len(yeni_goruntu), sum(len(v[1]) for v in gidecek.values()))


# Veri kaynakları: (ad, kaç saat alınamazsa haber verilsin, etkisi)
KAYNAKLAR = {
    "sentinel": ("Sentinel-2 uydu görüntüleri", 72, "bitki gelişimi ve klorofil güncellenmiyor"),
    "landsat": ("Landsat ısıl görüntüleri", 96, "su stresi kanıtı eksik"),
    "ecostress": ("ECOSTRESS (NASA)", 96, "su stresi kanıtı eksik"),
    "hava": ("Hava tahmini (Open-Meteo)", 24, "su hesabı ve gübre günleri güncellenmiyor"),
    "olasilik": ("Yağış olasılığı (çoklu tahmin)", 24, "gübre günü yalnızca tek hava modeline dayanıyor"),
    "imerg": ("NASA uydu yağışı", 96, "geçmiş yağış yalnızca hava modelinden"),
}


def kaynak_sorunlari(durum, simdi):
    out = []
    for k, (ad, saat, etki) in KAYNAKLAR.items():
        z = durum.get("kaynak", {}).get(k)
        if z and (simdi - dt.datetime.fromisoformat(z)).total_seconds() > saat * 3600:
            out.append({"k": k, "ad": ad, "son": z, "etki": etki})
    return out


def kaynak_bildir(token, chat_id, durum, simdi):
    """Bir veri kaynağı uzun süre alınamıyorsa bir kez haber ver; düzelince unut."""
    haber = durum.setdefault("kaynak_haber", {})
    sorun = {s["k"]: s for s in kaynak_sorunlari(durum, simdi)}
    for k in [k for k in haber if k not in sorun]:
        haber.pop(k)
    yeni = [s for k, s in sorun.items() if k not in haber]
    if not yeni:
        return
    telegram.gonder(token, chat_id, "🛠 <b>Veri kaynağı sorunu</b>\n" + "\n".join(
        f"• {s['ad']}: {dt.datetime.fromisoformat(s['son']).strftime('%d.%m %H:%M')} tarihinden beri alınamıyor; {s['etki']}." for s in yeni)
        + "\nBirkaç gün sürerse Claude'a haber ver.")
    for s in yeni:
        haber[s["k"]] = simdi.date().isoformat()


YAGIS_SORU_MM = 15  # model ile uydu en az bu kadar (ve 3 kat) farklıysa sor


def yagis_sor(token, chat_id, sorular, cevaplar, durum):
    """Uydu ile hava modeli bir günün yağışında çok farklıysa düğmelerle sor (her gün için bir kez)."""
    soruldu = durum.setdefault("yagis_soruldu", [])
    for t in sorted(sorular):
        if t in cevaplar or t in soruldu:
            continue
        o = {k: round(v, 1) for k, v in sorular[t].items()}
        f = lambda x: f"{x:g}".replace(".", ",")  # noqa: E731
        g = dt.date.fromisoformat(t)
        gun = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"][g.weekday()]
        metin = (f"🌧 <b>{g.strftime('%d.%m')} {gun}</b> tarlalarda ne kadar yağdı?\n"
                 f"Hava modeli ≈{f(o['pm'])} mm, NASA uydusu ≈{f(o['pu'])} mm diyor. Şu an ikisinin ortalaması "
                 f"(≈{f(round((o['pm'] + o['pu']) / 2))} mm) kullanılıyor; senin gözlemin su hesabını düzeltir.")
        kl = {"inline_keyboard": [
            [{"text": f"Çok yağdı (≈{f(max(o['pu'], o['pm']))} mm)", "callback_data": f"y:{t}:{'u' if o['pu'] > o['pm'] else 'm'}"}],
            [{"text": f"Az yağdı (≈{f(min(o['pu'], o['pm']))} mm)", "callback_data": f"y:{t}:{'m' if o['pu'] > o['pm'] else 'u'}"}],
            [{"text": "Arada bir yerde", "callback_data": f"y:{t}:o"}, {"text": "Bilmiyorum", "callback_data": f"y:{t}:b"}],
            [{"text": "✏️ Ölçtüm, mm yazacağım", "callback_data": f"y:{t}:?"}]]}
        telegram.gonder(token, chat_id, metin, kl)
        soruldu.append(t)
        del soruldu[:-60]
        break  # her çalışmada en fazla bir soru


def toprak_sor(token, chat_id, sorular, cevaplar, durum, bugun):
    """Uydu stres, su hesabı dolu derken "toprak nasıl?" diye sor. Aynı olay için bir kez;
    "bakmadım" dendiyse ertesi gün bir kez daha (en fazla 3 kez)."""
    soruldu = durum.setdefault("toprak_soruldu", {})  # "alan|olay": [sorulduğu günler]
    gonderilen = 0
    for aid, o in sorular.items():
        k = f"{aid}|{o['olay']}"
        gecmis = soruldu.get(k, [])
        cevap = [r for r in cevaplar if r.get("alan") == aid and r.get("olay") == o["olay"]]
        if cevap and cevap[-1].get("secim") != "b":
            continue
        if bugun.isoformat() in gecmis or len(gecmis) >= 3 or (gecmis and not cevap):
            continue  # cevapsız soruyu tekrar etme; "bakmadım" dendiyse ertesi gün tekrar sor
        metin = (f"🔎 <b>{telegram_kacis(o['ad'])}</b>: uydu stres gösteriyor ama su hesabına göre toprak %{o['doluluk']} dolu.\n"
                 f"{telegram_kacis(o['kanit'])}\n\nTarlaya bakıp toprağı söyler misin? Cevabın hesabı kendiliğinden düzeltir.")
        kl = {"inline_keyboard": [
            [{"text": "Toprak kuru", "callback_data": f"k:{aid}:k:{o['olay']}"},
             {"text": "Islak / su birikmiş", "callback_data": f"k:{aid}:i:{o['olay']}"}],
            [{"text": "Normal nemli", "callback_data": f"k:{aid}:n:{o['olay']}"},
             {"text": "Bakmadım", "callback_data": f"k:{aid}:b:{o['olay']}"}]]}
        telegram.gonder(token, chat_id, metin, kl)
        soruldu[k] = gecmis + [bugun.isoformat()]
        gonderilen += 1
        if gonderilen >= 2:
            break
    for k in list(soruldu)[:-100]:
        soruldu.pop(k)


def karne_bildir(token, chat_id, karneler, bugun, adres):
    """Hasat edilen tarlanın karnesi bir kez gider; ton sonradan girilirse bir kez daha."""
    for k in karneler.values():
        tur = "tonlu" if k.get("verim") else "tonsuz"
        if not (k["bitti"] and k["hasat"]) or k.get("gonderildi") in (tur, "tonlu"):
            continue
        if (bugun - dt.date.fromisoformat(k["hasat"])).days > 60 and tur == "tonsuz":
            continue
        telegram.gonder(token, chat_id, karne.metin(k, telegram_kacis)
                        + (f'\n<a href="{adres}#{k["alan"]}">Haritada aç</a>' if adres else ""))
        k["gonderildi"] = tur


def yaprak_bildir(token, chat_id, alanlar, yaprak_durum, durum, bugun):
    gd = durum.setdefault("yaprak_haber", {})
    for k in [k for k, t in gd.items() if (bugun - dt.date.fromisoformat(t)).days > 200]:
        gd.pop(k)
    liste = [(a["id"], a["ad"], a["p"].get("ekim"), yaprak_durum.get(a["id"]) or []) for a in alanlar]
    for metin, klavye, anahtarlar in yaprak.bildirim(liste, gd, bugun, telegram_kacis):
        telegram.gonder(token, chat_id, metin, klavye)
        for k in anahtarlar:  # yalnızca gerçekten gidince işaretle
            gd[k] = bugun.isoformat()


def gubre_bildir(token, chat_id, alanlar, gubre_sonuc, durum, bugun, adres, havasiz=()):
    """Haftalık gübre listesi (Pazartesi ya da ilk kez), öneri her değiştiğinde güncelleme, uygulama günü hatırlatma.

    Öneri senin kaydın yüzünden değiştiyse (gübre verdin) ayrıca mesaj atılmaz; bot zaten onaylar.
    """
    gd = durum.setdefault("gubre", {})
    son = gd.setdefault("imza", {})
    hat = gd.setdefault("hatirlatilan", {})
    hafta = f"{bugun.isocalendar()[0]}-{bugun.isocalendar()[1]:02d}"
    canli = [(a, gubre_sonuc[a["id"]]) for a in alanlar if gubre_sonuc.get(a["id"]) and a["id"] not in havasiz]
    for k in [k for k in son if k not in {a["id"] for a, _ in canli} and k not in havasiz]:  # hava alınamadıysa dokunma
        son.pop(k)
    if not canli:
        return

    def kaydet(a, g):
        son[a["id"]] = {"imza": gubre.imza(g), "kayit": len(g.get("kayitlar", [])), "t": bugun.isoformat()}

    bas = f"🧪 <b>Gübre</b> · {bugun.strftime('%d.%m.%Y')}"
    if gd.get("hafta") != hafta:
        satirlar = [bas + " · bu hafta"]
        for a, g in canli:
            satirlar.append("")
            satirlar += gubre.satir(telegram_kacis(a["ad"]), g)
        satirlar.append("\nVerdiğinde botta 🧪 Gübre kaydet düğmesine bas.")
        if adres:
            satirlar.append(f'<a href="{adres}">Haritada aç</a>')
        telegram.gonder(token, chat_id, "\n".join(satirlar))
        gd["hafta"] = hafta
        for a, g in canli:
            kaydet(a, g)
            if (g.get("bu_hafta") or {}).get("gun") == bugun.isoformat():
                hat[a["id"]] = bugun.isoformat()
        return
    degisen, bugunku = [], []
    for a, g in canli:
        h = g.get("bu_hafta") or {}
        im = gubre.imza(g)
        onceki = son.get(a["id"]) or {}
        if im != onceki.get("imza"):
            if onceki and onceki.get("kayit") != len(g.get("kayitlar", [])):
                kaydet(a, g)  # değişikliğin sebebi yeni kayıt: sessizce güncelle
                continue
            degisen.append((a, g, onceki.get("imza", "")))
        elif h.get("karar") == "uygula" and h.get("gun") == bugun.isoformat() and hat.get(a["id"]) != bugun.isoformat():
            bugunku.append((a, g))
    if not degisen and not bugunku:
        return
    satirlar = [bas]
    for a, g, eski in degisen:
        h = g["bu_hafta"]
        eski_p = eski.split("|")
        neden = "hava tahmini değişti" if eski and eski_p[2:] == gubre.imza(g).split("|")[2:] else "bitki dönemi ya da plan değişti"
        onceki_gun = f"; önceki öneri {dt.date.fromisoformat(eski_p[1]).strftime('%d.%m')}" if len(eski_p) > 1 and eski_p[1] else ""
        satirlar.append(f"\n🔄 Öneri güncellendi ({neden}{onceki_gun})")
        satirlar += gubre.satir(telegram_kacis(a["ad"]), g)
        kaydet(a, g)
        if h.get("gun") == bugun.isoformat():
            hat[a["id"]] = bugun.isoformat()
    for a, g in bugunku:
        satirlar.append("\n⏰ Bugün gübre günü")
        satirlar += gubre.satir(telegram_kacis(a["ad"]), g)
        hat[a["id"]] = bugun.isoformat()
    telegram.gonder(token, chat_id, "\n".join(satirlar))


def telegram_kacis(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


if __name__ == "__main__":
    main()
