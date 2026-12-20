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

from . import gubre, hava, landsat, sezon, su, telegram, uydu, yorum
from .gubre_ayar import TAKMA_AD, URUNLER as GUBRE_URUN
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
            return {"t": str(z["t"]), "epsg": int(z["epsg"]), "x0": float(z["x0"]), "y1": float(z["y1"]), "ndvi": z["ndvi"]}
    except (FileNotFoundError, KeyError, ValueError, OSError):
        return None


def dizi_yaz(aid, d):
    os.makedirs(_dizi_klasoru(), exist_ok=True)
    np.savez_compressed(os.path.join(_dizi_klasoru(), f"{aid}.npz"), t=d["t"], epsg=d["epsg"], x0=d["x0"], y1=d["y1"], ndvi=d["ndvi"])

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


def alan_dekar(geom):
    """Yaklaşık alan (dekar), enlem-boylamdan yerel metreye çevirerek."""
    from shapely.ops import transform
    g = shape(geom)
    c = g.centroid
    kx, ky = 111320 * np.cos(np.radians(c.y)), 110540
    return transform(lambda x, y, z=None: ((x - c.x) * kx, (y - c.y) * ky), g).area / 1000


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
    tg_gubreler = oku(os.path.join(SONUC, "tg_gubreler.json"), [])
    gubre_bekleyen, gubre_liste = [], False  # 'gübre X tamam' istekleri öneri hesaplanınca kaydedilir
    token = os.environ.get("TELEGRAM_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip() or durum.get("chat_id")
    log.info("%d tarla, bugün %s", len(alanlar), bugun)

    # ---------- 1. Telegram'dan gelen mesajlar ----------
    cevaplar, durum_istendi = [], False
    if token:
        try:
            for up in telegram.guncellemeler(token, durum.get("tg_offset", 0)):
                durum["tg_offset"] = up["update_id"] + 1
                msg = up.get("message") or {}
                cid, metin = (msg.get("chat") or {}).get("id"), msg.get("text") or ""
                if cid is None:
                    continue
                if not chat_id:
                    chat_id = cid
                    durum["chat_id"] = cid
                if str(cid) != str(chat_id):
                    continue  # yabancı mesajları yok say
                n = telegram.norm(metin)
                msj_gunu = dt.datetime.fromtimestamp(msg.get("date", time.time()), TZ).date()
                if n.startswith("/start"):
                    cevaplar.append("Merhaba! Tarla takip botu bağlandı. Sulama ve gübre uyarılarını buradan alacaksın.\n\n"
                                    "Suladığında yaz: <code>sula Tarla adı 60 dün</code> (mm ve tarih isteğe bağlı)\n"
                                    "Önerilen gübreyi verdiğinde: <code>gübre Tarla adı tamam</code>\n"
                                    "Başka gübre verdiğinde: <code>gübre Tarla adı üre 10</code> (kg/dekar)\n"
                                    "Tüm tarlaların durumu: <code>/durum</code>  •  Bu haftanın gübreleri: <code>/gubre</code>")
                elif n.startswith("/durum") or n == "durum":
                    durum_istendi = True
                elif (g := telegram.gubre_coz(metin, [(a["id"], a["ad"]) for a in alanlar], msj_gunu, TAKMA_AD)) is not None:
                    if g == "liste":
                        gubre_liste = True
                    elif isinstance(g, str):
                        cevaplar.append(g)
                    elif g["tamam"]:
                        gubre_bekleyen.append(g)
                    else:
                        tg_gubreler.append({"alan": g["alan"], "t": g["t"].isoformat(), "urun": g["urun"], "kg": g["kg"],
                                            "kaynak": "telegram"})
                        ad = next(a["ad"] for a in alanlar if a["id"] == g["alan"])
                        cevaplar.append(f"✅ Gübre kaydedildi: <b>{telegram_kacis(ad)}</b>, {g['t'].strftime('%d.%m.%Y')}, "
                                        f"{GUBRE_URUN[g['urun']]['ad']} {g['kg']:g} kg/da")
                else:
                    r = telegram.sula_coz(metin, [(a["id"], a["ad"]) for a in alanlar], msj_gunu)
                    if r is None:
                        cevaplar.append("Anlayamadım. Sulama: <code>sula Tarla adı 60 dün</code>  •  Gübre: <code>gübre Tarla adı tamam</code>"
                                        "  •  Durum: <code>/durum</code>  •  Gübre listesi: <code>/gubre</code>")
                    elif isinstance(r, str):
                        cevaplar.append(r)
                    else:
                        aid, mm, t = r
                        tg_sulamalar.append({"alan": aid, "t": t.isoformat(), "mm": mm, "kaynak": "telegram"})
                        ad = next(a["ad"] for a in alanlar if a["id"] == aid)
                        cevaplar.append(f"✅ Kaydedildi: <b>{ad}</b>, {t.strftime('%d.%m.%Y')}"
                                        + (f", {mm:g} mm" if mm else " (varsayılan miktar)"))
        except Exception as e:
            log.warning("Telegram mesajları okunamadı: %s", e)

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
            bas_t = min(dt.date.fromisoformat(a["p"]["ekim"]) for a, _ in liste)
            bas_t = min(bas_t, bugun)
            c = liste[0][1]
            hava_veri[key] = hava.gunluk(c.y, c.x, bas_t, bugun, onbellek)
        except Exception as e:
            log.warning("Hava verisi alınamadı (%s): %s", key, e)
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
            bilanco[a["id"]] = su.bilanco(p, hv or {}, gozlem.get(a["id"], []),
                                          [s for s in tum_sulama if s["alan"] == a["id"]], bugun)
        except Exception as e:
            log.exception("Su bilançosu hatası (%s): %s", a["id"], e)
            bilanco[a["id"]] = {"durum": "eksik", "neden": "hata"}

    # ---------- 3b. Gübre ----------
    gubre_sonuc = {}

    def gubre_hesapla(a):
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
        return gubre.hesapla(a, p, hv, gozlem.get(a["id"], []), bilanco.get(a["id"]), kayit, kardes, a["dekar"], bugun)

    for a in alanlar:
        a["dekar"] = alan_dekar(a["geom"])
        try:
            gubre_sonuc[a["id"]] = gubre_hesapla(a)
        except Exception as e:
            log.exception("Gübre hesabı hatası (%s): %s", a["id"], e)
            gubre_sonuc[a["id"]] = None
    for g in gubre_bekleyen:  # 'gübre X tamam': o anki öneriyi kaydet
        a = next(a for a in alanlar if a["id"] == g["alan"])
        gs = gubre_sonuc.get(a["id"])
        h = (gs or {}).get("bu_hafta") or {}
        if not h.get("kalemler"):
            cevaplar.append(f"<b>{telegram_kacis(a['ad'])}</b> için şu an önerilen gübre yok. Ne verdiysen yaz: "
                            f"<code>gübre {telegram_kacis(a['ad'])} üre 10</code>")
            continue
        for k in h["kalemler"]:
            tg_gubreler.append({"alan": a["id"], "t": g["t"].isoformat(), "urun": k["urun"], "kg": k["kg_da"], "kaynak": "telegram"})
        cevaplar.append(f"✅ Gübre kaydedildi: <b>{telegram_kacis(a['ad'])}</b>, {g['t'].strftime('%d.%m.%Y')}: "
                        + ", ".join(f"{k['ad']} {k['kg_da']:g} kg/da" for k in h["kalemler"]))
        try:
            gubre_sonuc[a["id"]] = gubre_hesapla(a)
        except Exception as e:
            log.exception("Gübre hesabı hatası (%s): %s", a["id"], e)

    # ---------- 4. Yorum ve uyarılar ----------
    cikti, tum_uyari = [], []
    for a in alanlar:
        p, b = a["p"], bilanco.get(a["id"], {"durum": "eksik"})
        temiz = [o for o in gozlem.get(a["id"], []) if o.get("ndvi") is not None]
        kardes = []
        for d in alanlar:
            if d["id"] == a["id"] or d["p"].get("urun") != p.get("urun") or not p.get("ekim") or not d["p"].get("ekim"):
                continue
            if abs((dt.date.fromisoformat(d["p"]["ekim"]) - dt.date.fromisoformat(p["ekim"])).days) > 7:
                continue
            dt_temiz = [o for o in gozlem.get(d["id"], []) if o.get("ndvi") is not None]
            if dt_temiz and temiz and abs((dt.date.fromisoformat(dt_temiz[-1]["t"]) - dt.date.fromisoformat(temiz[-1]["t"])).days) <= 6:
                kardes.append(dt_temiz[-1]["ndvi"])
        yorumlar, uyarilar = yorum.uret(p, b, gozlem.get(a["id"], []), kardes, bugun)
        try:
            sz, sz_uyari, sz_ek = yorum.susuzluk(p, b, gozlem.get(a["id"], []), isil.get(a["id"], []), bugun)
        except Exception as e:
            log.exception("Susuzluk değerlendirmesi hatası (%s): %s", a["id"], e)
            sz, sz_uyari, sz_ek = None, [], []
        if sz and sz["karar"] != "yok":
            yorumlar.insert(0, f"{sz['baslik']}: {sz['ozet']}")
        yorumlar += sz_ek
        uyarilar += sz_uyari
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
            "susuzluk": sz,
            "sezonlar": sezonlar,
            "gecmis_kars": kars,
            "gecmis_durum": {"yillar": sorted(gdu.get("yillar", [])), "ilk_yil": sezon.BASLANGIC_YIL,
                             "son_yil": int(gdu.get("bitis", bugun.isoformat())[:4])},
            "saglik": [u["metin"] for u in uyarilar if u["seviye"] in ("saglik", "hava")],
            "dekar": round(a["dekar"], 1),
            "gubre": gubre_sonuc.get(a["id"]),
        })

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
    if token and chat_id:
        try:
            for c in cevaplar:
                telegram.gonder(token, chat_id, c)
            if gidecek:
                satirlar = [f"<b>Tarla takip</b> · {bugun.strftime('%d.%m.%Y')}"]
                for aid, (a, us) in gidecek.items():
                    p = a["p"]
                    alt = ", ".join(x for x in [URUNLER.get(p.get("urun"), {}).get("ad"), SULAMA_ADI.get(p.get("sulama"))] if x)
                    satirlar.append(f"\n<b>{telegram_kacis(a['ad'])}</b>" + (f" ({alt})" if alt else ""))
                    for u in us:
                        isaret = {"su:acil": "🔴", "su:yakin": "🟠", "don": "❄️", "sicak": "🌡",
                                  "su_birikintisi": "🌊", "susuzluk": "🥵", "celiski": "⚠️"}.get(u["anahtar"].split(":")[0] if not u["anahtar"].startswith("su:") else u["anahtar"], "🌱")
                        satirlar.append(f"{isaret} {u['metin']}")
                    if adres:
                        satirlar.append(f'<a href="{adres}#{aid}">Haritada aç</a>')
                telegram.gonder(token, chat_id, "\n".join(satirlar))
                for aid, (a, us) in gidecek.items():  # yalnızca gerçekten gidince işaretle
                    for u in us:
                        gonderilen[f"{aid}|{u['anahtar']}"] = bugun.isoformat()
            if durum_istendi:
                satirlar = [f"<b>Tüm tarlalar</b> · {bugun.strftime('%d.%m.%Y')}"]
                sira = {"acil": 0, "yakin": 1, "izle": 2, "iyi": 3, "eksik": 4, "sezon_disi": 5}
                for c in sorted(cikti, key=lambda c: sira.get(c["durum"], 9)):
                    ek = ""
                    if c["durum"] in ("yakin", "izle"):
                        ek = f" ({c['su']['gun_kaldi']} gün)"
                    temiz = [o for o in c["gozlem"] if o.get("ndvi") is not None]
                    nd = f" · NDVI {temiz[-1]['ndvi']:.2f}" if temiz else ""
                    satirlar.append(f"{DURUM_ADI.get(c['durum'], c['durum'])}{ek} — {telegram_kacis(c['ad'])}{nd}")
                if adres:
                    satirlar.append(f'\n<a href="{adres}">Haritayı aç</a>')
                telegram.gonder(token, chat_id, "\n".join(satirlar))
            gubre_bildir(token, chat_id, alanlar, gubre_sonuc, durum, bugun, gubre_liste, adres)
        except Exception as e:
            log.warning("Telegram'a gönderilemedi: %s", e)
    elif gidecek:
        log.info("Telegram ayarlı değil; %d tarla için uyarı gönderilmedi", len(gidecek))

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
        "telegram": bool(token and chat_id), "alanlar": cikti,
    })
    yaz(os.path.join(SONUC, "gozlem.json"), gozlem)
    yaz(os.path.join(SONUC, "isil.json"), isil)
    yaz(os.path.join(SONUC, "gecmis.json"), gecmis)
    yaz(os.path.join(SONUC, "hava_onbellek.json"), onbellek)
    yaz(os.path.join(SONUC, "tg_sulamalar.json"), tg_sulamalar, 1)
    yaz(os.path.join(SONUC, "tg_gubreler.json"), tg_gubreler, 1)
    yaz(os.path.join(SONUC, "durum.json"), durum, 1)
    log.info("Bitti (%.0f sn). Yeni görüntülü tarla: %d, gönderilen uyarı: %d",
             time.time() - baslama, len(yeni_goruntu), sum(len(v[1]) for v in gidecek.values()))


def gubre_bildir(token, chat_id, alanlar, gubre_sonuc, durum, bugun, istendi, adres):
    """Haftalık gübre listesi (Pazartesi ya da ilk kez), öneri değişince güncelleme, uygulama günü hatırlatma."""
    gd = durum.setdefault("gubre", {})
    son = gd.setdefault("imza", {})
    hafta = f"{bugun.isocalendar()[0]}-{bugun.isocalendar()[1]:02d}"
    canli = [(a, gubre_sonuc[a["id"]]) for a in alanlar if gubre_sonuc.get(a["id"])]
    for k in [k for k in son if k not in {a["id"] for a, _ in canli}]:
        son.pop(k)
    if not canli:
        if istendi:
            telegram.gonder(token, chat_id, "Şu an gübre planı olan ekili tarla yok.")
        return
    bas = f"🧪 <b>Gübre</b> · {bugun.strftime('%d.%m.%Y')}"
    if istendi or gd.get("hafta") != hafta:
        satirlar = [bas + " · bu hafta"]
        for a, g in canli:
            satirlar.append("")
            satirlar += gubre.satir(telegram_kacis(a["ad"]), g)
        satirlar.append("\nVerdiğinde yaz: <code>gübre Tarla adı tamam</code>")
        if adres:
            satirlar.append(f'<a href="{adres}">Haritada aç</a>')
        telegram.gonder(token, chat_id, "\n".join(satirlar))
        gd["hafta"] = hafta
        for a, g in canli:
            son[a["id"]] = {"imza": gubre.imza(g), "t": bugun.isoformat()}
            if (g.get("bu_hafta") or {}).get("gun") == bugun.isoformat():
                gd.setdefault("hatirlatilan", {})[a["id"]] = bugun.isoformat()
        return
    degisen, bugunku = [], []
    hat = gd.setdefault("hatirlatilan", {})
    for a, g in canli:
        h = g.get("bu_hafta") or {}
        im = gubre.imza(g)
        onceki = son.get(a["id"]) or {}
        if im != onceki.get("imza") and onceki.get("t") != bugun.isoformat():
            degisen.append((a, g, onceki.get("imza", "")))
        elif h.get("karar") == "uygula" and h.get("gun") == bugun.isoformat() and hat.get(a["id"]) != bugun.isoformat():
            bugunku.append((a, g))
    if not degisen and not bugunku:
        return
    satirlar = [bas]
    for a, g, eski in degisen:
        h = g["bu_hafta"]
        eski_gun = eski.split("|")[1] if eski.count("|") >= 2 else ""
        neden = "hava tahmini değişti" if eski.split("|")[2:] == gubre.imza(g).split("|")[2:] and eski else "plan/kayıt değişti"
        satirlar.append(f"\n🔄 Öneri güncellendi ({neden})" + (f"; önceki gün {dt.date.fromisoformat(eski_gun).strftime('%d.%m')}" if eski_gun else ""))
        satirlar += gubre.satir(telegram_kacis(a["ad"]), g)
        son[a["id"]] = {"imza": gubre.imza(g), "t": bugun.isoformat()}
        if h.get("gun") == bugun.isoformat():
            hat[a["id"]] = bugun.isoformat()
    for a, g in bugunku:
        satirlar.append("\n⏰ Bugün gübre günü")
        satirlar += gubre.satir(telegram_kacis(a["ad"]), g)
        hat[a["id"]] = bugun.isoformat()
    satirlar.append("\nVerdiğinde yaz: <code>gübre Tarla adı tamam</code>")
    telegram.gonder(token, chat_id, "\n".join(satirlar))


def telegram_kacis(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


if __name__ == "__main__":
    main()
