"""Gübre önerisi.

Her tarla için: plan (toprak analizi varsa rapordaki program, yoksa yalnızca azot) →
bitki dönemi (ekimden beri sıcaklık toplamı, uydu ile çıkış düzeltmesi) → yapılan kayıtlar düşülür →
bu hafta ne, ne kadar, hangi gün (yağış, rüzgar, toprak doluluğu, sulama zamanına göre).
"""
import datetime as dt
import math
import statistics

from . import gubre_karisim as karisim, yaprak
from .gubre_ayar import (AYLIK_ORTALAMA, AZOTLU, DAMLA_BOLUM, EVRE_ADI, MISIR_EVRE, PLANLAR, SU_ANALIZI_VAR,
                         TAHIL_EVRE, TARLA_ANALIZ, TORBA, URUNLER, ARPA_ORANI)

GUN = dt.timedelta(days=1)
SIRA = {"tahil": ["ekim", "cikis", "y3", "z30", "sapa_sonu"], "misir": ["ekim", "VE", "V4", "V8", "VT", "R1", "R3"]}
DONEM_ADI = {
    "ekim": "Çimlenme", "cikis": "Çıkış–3 yaprak", "y3": "Kardeşlenme", "z30": "Sapa kalkma",
    "sapa_sonu": "Başaklanma ve sonrası",
    "VE": "Çıkış–4 yaprak", "V4": "4–8 yaprak", "V8": "8 yaprak–tepe püskülü", "VT": "Tepe püskülü–çiçeklenme",
    "R1": "Koçan ve dane dolumu", "R3": "Süt olum sonrası",
}
NDVI_GORUNUR = 200   # uyduda çıkışın görüldüğü sıcaklık toplamı (geçmiş sezonlarda ekim→görünür ≈ 18–20 gün)
UYDU_KAYMA_SINIR = 80
RUZGAR_SINIR = 15    # km/sa, 10 m'de saatlik rüzgar; dronla serpmede (≈4 m/sn) üstü dağılımı bozar
HAMLE_SINIR = 25     # km/sa, saatlik en yüksek hamle
RUZGAR_GUNLUK = 20   # km/sa; saatlik veri yoksa günlük en yüksek rüzgar sınırı
UCUS_BAS, UCUS_SON = 7, 18   # gündüz uçuş saatleri
UCUS_EN_AZ = 2       # en az bu kadar saat kesintisiz uygun hava
YAGIS_IYI = 10       # mm; tek günde bu kadar yağış üreyi toprağa indirir
YAGIS_SOGUK = 6      # mm; soğukta (ort. max < 12 °C) kayıp az olduğundan yeterli
YAGIS_SEL = 35       # mm; bu kadar yağışta yüzey akışla gübre kaçar
OLASILIK_ESIK = 0.5  # çoklu tahminde iki günlük toplam yağışın eşiği geçme olasılığı en az bu kadar olmalı
OLASILIK_KORU = 0.4  # daha önce verilmiş "uygula" önerisi ancak olasılık bunun altına inince geri alınır (gidip gelmesin)


def tur_of(urun):
    return "misir" if urun == "misir" else "tahil"


def _gdd(urun, tmin, tmax):
    if urun == "misir":
        return max(0.0, (min(tmax, 30.0) + min(max(tmin, 10.0), 30.0)) / 2 - 10.0)
    return max(0.0, (tmin + tmax) / 2)


def _iklim(urun, ay):
    m = AYLIK_ORTALAMA[ay]
    return max(0.0, m - 10.0) if urun == "misir" else m


def ndvi_cikis(gozlem, ekim):
    """Uyduda bitkinin ilk görüldüğü tarih (ekim sonrası en düşük değerin 0,08 üstüne çıkıp kalması)."""
    obs = [o for o in gozlem if o.get("ndvi") is not None and o["t"] >= ekim.isoformat()]
    ilk = [o["ndvi"] for o in obs if o["t"] <= (ekim + dt.timedelta(days=25)).isoformat()]
    if not ilk or len(obs) < 3:
        return None
    taban = min(ilk)
    for i, o in enumerate(obs):
        if o["ndvi"] < taban + 0.08:
            continue
        if i + 1 < len(obs) and obs[i + 1]["ndvi"] < taban + 0.08:
            continue
        if i + 1 == len(obs) and o["ndvi"] < taban + 0.10:
            continue
        onceki = obs[i - 1]["t"] if i else ekim.isoformat()
        if (dt.date.fromisoformat(o["t"]) - dt.date.fromisoformat(onceki)).days > 12:
            return None  # arada uzun boşluk: tarih belirsiz
        return dt.date.fromisoformat(o["t"])
    return None


def takvim(urun, ekim, hava, gozlem, bugun):
    """Dönem tarihleri. Dönüş: {'evre': {ad: tarih}, 'gdd': bugüne kadar, 'kayma', 'uydu_cikis', 'iklim_gun'}."""
    esik = dict(TAHIL_EVRE.get(urun) or TAHIL_EVRE["bugday"]) if urun != "misir" else dict(MISIR_EVRE)
    seri, top, t, iklim_gun = [], 0.0, ekim, 0
    while t <= ekim + dt.timedelta(days=300):
        w = hava.get(t.isoformat()) or {}
        if w.get("tmin") is not None and w.get("tmax") is not None:
            g = _gdd(urun, w["tmin"], w["tmax"])
        else:
            g = _iklim(urun, t.month)
            if t <= bugun:
                iklim_gun += 1
        top += g
        seri.append((t, top))
        if top > 2500:
            break
        t += GUN
    gdd_bugun = next((c for d, c in reversed(seri) if d <= bugun), 0.0)

    kayma, uc = 0.0, ndvi_cikis(gozlem, ekim)
    if uc:
        g_uc = next((c for d, c in seri if d >= uc), None)
        if g_uc is not None:
            kayma = max(-UYDU_KAYMA_SINIR, min(UYDU_KAYMA_SINIR, NDVI_GORUNUR - g_uc))

    def tarih(esik_deger):
        return next((d for d, c in seri if c + kayma >= esik_deger), None)

    evre = {"ekim": ekim}
    if urun == "misir":
        for k in ("VE", "V4", "V8", "VT", "R1", "R3"):
            evre[k] = tarih(esik[k])
    else:
        evre["cikis"] = tarih(esik["cikis"])
        evre["y3"] = tarih(esik["y3"])
        z = tarih(esik["z30"])
        yil = ekim.year + (1 if ekim.month >= 8 else 0)
        en_erken = dt.date(yil, *esik["z30_en_erken"])
        if z and z < en_erken:
            z = en_erken
        evre["z30"] = z
        if z:
            cz = next((c for d, c in seri if d >= z), None)
            evre["sapa_sonu"] = next((d for d, c in seri if c >= cz + esik["sapa_sonu"]), None) if cz is not None else None
        else:
            evre["sapa_sonu"] = None
    return {"evre": evre, "gdd": round(gdd_bugun + kayma), "kayma": round(kayma), "uydu_cikis": uc.isoformat() if uc else None,
            "iklim_gun": iklim_gun}


def simdiki_donem(urun, evre, bugun):
    son = "ekim"
    for k in SIRA[tur_of(urun)]:
        if evre.get(k) and evre[k] <= bugun:
            son = k
    return son


def plan_sec(p, ad):
    urun = p.get("urun")
    analiz = p.get("analiz") or TARLA_ANALIZ.get(ad)
    if (analiz, urun) in PLANLAR:
        return PLANLAR[(analiz, urun)], "analiz", analiz
    if urun == "arpa":
        plan = []
        for a in PLANLAR[("analizsiz", "bugday")]:
            plan.append({**a, "urunler": [[u, round(kg * ARPA_ORANI, 1)] for u, kg in a["urunler"]]})
        return plan, "azot", None
    if ("analizsiz", urun) in PLANLAR:
        return PLANLAR[("analizsiz", urun)], "azot", None
    return None, None, None


def _n(urun, kg):
    return kg * URUNLER[urun].get("N", 0) / 100


def _yuvarla(x, adim=0.5):
    return round(round(x / adim) * adim, 1)


def adimlari_kur(plan, evre, kayitlar, bugun, ayar, yontem="serpme", tasima_yok=()):
    """Plan adımlarına tarihleri, yapılanları ve kalanları ekler.

    ayar: {adim_indeksi: (oran, neden)} uydu ya da yaprak analizi ayarı (yalnızca azot).
    tasima_yok: dozu yaprak analizinden gelen adımlar; önceki eksik azot bitkideki orana zaten yansıdığı için eklenmez.
    """
    adimlar = []
    for i, a in enumerate(plan):
        bas = evre.get(a["pencere"][0])
        son = evre.get(a["pencere"][1])
        oran, neden = ayar.get(i, (1.0, None))
        kalemler = []
        for u, kg in a["urunler"]:
            plan_kg = kg * oran if u in AZOTLU else kg
            kalemler.append({"urun": u, "ad": URUNLER[u]["ad"], "plan": round(plan_kg, 1), "verilen": 0.0,
                             "engel": "su_analizi" if (u == "map" and not SU_ANALIZI_VAR) else None})
        not_ = a.get("not")
        if isinstance(not_, dict):
            not_ = not_.get(yontem)
        adimlar.append({"ad": a["ad"], "bas": bas, "son": son, "not": not_, "kalemler": kalemler,
                        "n_plan": sum(_n(k["urun"], k["plan"]) for k in kalemler if k["urun"] in AZOTLU),
                        "n_verilen": 0.0, "ayar": neden, "ayar_oran": oran, "tasinan_n": 0.0})

    # Kayıtları adımlara dağıt
    for r in sorted(kayitlar, key=lambda r: r["t"]):
        u, kg, t = r["urun"], float(r["kg"]), dt.date.fromisoformat(r["t"])
        if u not in URUNLER or kg <= 0:
            continue
        azot = u in AZOTLU

        def uygun(a):
            if azot:
                return a["n_plan"] > 0
            return any(k["urun"] == u for k in a["kalemler"])

        aday = [a for a in adimlar if uygun(a) and (a["bas"] is None or a["bas"] - dt.timedelta(days=15) <= t)]
        if not aday:
            aday = [a for a in adimlar if uygun(a)][:1]
        if not aday:
            continue

        def kalan(a):
            if azot:
                return a["n_plan"] + a["tasinan_n"] - a["n_verilen"]
            return sum(k["plan"] - k["verilen"] for k in a["kalemler"] if k["urun"] == u)

        icinde = [a for a in aday if kalan(a) > 0.05 and a["bas"] and a["bas"] <= t and (a["son"] is None or t <= a["son"])]
        sec = icinde[0] if icinde else next(
            (a for a in aday if kalan(a) > 0.05 and (a["son"] is None or a["son"] + dt.timedelta(days=10) >= t)), aday[-1])
        if azot:
            sec["n_verilen"] += _n(u, kg)
            sec.setdefault("kayit", []).append(r)
        else:
            k = next(k for k in sec["kalemler"] if k["urun"] == u)
            k["verilen"] += kg
            sec.setdefault("kayit", []).append(r)

    # Fazlayı bir sonrakine aktar, kaçırılanı (penceresi 7 günden fazla önce kapanmış) sonrakine ekle
    for i, a in enumerate(adimlar):
        sonraki = next((b for b in adimlar[i + 1:] if b["n_plan"] > 0), None)
        fazla = a["n_verilen"] - (a["n_plan"] + a["tasinan_n"])
        if fazla > 0.05 and sonraki:
            sonraki["n_verilen"] += fazla
            a["n_verilen"] -= fazla
        eksik = a["n_plan"] + a["tasinan_n"] - a["n_verilen"]
        a["kacti"] = bool(a["son"] and a["son"] < bugun - dt.timedelta(days=7))
        if a["kacti"] and eksik > 0.3 and sonraki and adimlar.index(sonraki) not in tasima_yok:
            tasi = min(eksik, 0.5 * sonraki["n_plan"])
            sonraki["tasinan_n"] += tasi
            a["tasindi"] = round(tasi, 1)

    # Kalan miktarlar
    for a in adimlar:
        n_kalan = max(0.0, a["n_plan"] + a["tasinan_n"] - a["n_verilen"])
        n_urunler = [k for k in a["kalemler"] if k["urun"] in AZOTLU]
        for k in a["kalemler"]:
            if k["urun"] in AZOTLU:
                pay = _n(k["urun"], k["plan"]) / a["n_plan"] if a["n_plan"] else 1 / len(n_urunler)
                k["kalan"] = _yuvarla(n_kalan * pay / (URUNLER[k["urun"]]["N"] / 100))
                k["verilen"] = round(k["plan"] + (a["tasinan_n"] * pay / (URUNLER[k["urun"]]["N"] / 100)) - k["kalan"], 1)
            else:
                k["kalan"] = _yuvarla(max(0.0, k["plan"] - k["verilen"]), 0.1)
        a["n_kalan"] = round(n_kalan, 2)
        bitti = all(k["kalan"] <= 0.25 or k["engel"] for k in a["kalemler"])
        if bitti and any(k["verilen"] > 0 for k in a["kalemler"]):
            a["durum"] = "yapildi"
        elif bitti:
            a["durum"] = "beklemede"  # yalnızca engelli kalemler var
        elif a["kacti"]:
            a["durum"] = "kacti"
        elif a["bas"] and a["bas"] <= bugun:
            a["durum"] = "simdi" if not any(k["verilen"] > 0 for k in a["kalemler"]) else "kismen"
        else:
            a["durum"] = "sonra"
    return adimlar


def uydu_ayari(urun, amac, plan, evre, gozlem, kardes, bugun):
    """Uydu ölçümüyle azot dozunda en fazla ±%20 ayar. Dönüş: {adim_indeksi: (oran, neden)}"""
    ayar = {}
    temiz = [o for o in gozlem if o.get("ndvi") is not None]
    if not temiz:
        return ayar
    son = temiz[-1]
    if (bugun - dt.date.fromisoformat(son["t"])).days > 12:
        return ayar
    for i, a in enumerate(plan):
        bas, bit = evre.get(a["pencere"][0]), evre.get(a["pencere"][1])
        if not bas or bas > bugun + dt.timedelta(days=14) or (bit and bit < bugun):
            continue
        if not any(u in AZOTLU for u, _ in a["urunler"]):
            continue
        oran, neden = 1.0, None
        k_ndre = [k["ndre"] for k in kardes if k.get("ndre") is not None]
        k_ndvi = [k["ndvi"] for k in kardes if k.get("ndvi") is not None]
        if (len(k_ndre) >= 2 and son.get("ndre") is not None and son["ndvi"] >= 0.3
                and son["ndre"] < statistics.median(k_ndre) - 0.04 and son["ndvi"] >= statistics.median(k_ndvi) - 0.05):
            oran, neden = 1.15, (f"Uyduda klorofil (NDRE {son['ndre']:.2f}) aynı dönemdeki komşu tarlalardan "
                                 f"({statistics.median(k_ndre):.2f}) düşük, yeşillik benzer: azot %15 artırıldı.")
        if urun == "arpa" and amac == "dane" and a["pencere"][0] == "z30" and son["ndvi"] >= 0.80:
            oran, neden = 0.8, f"Bitki çok sık (NDVI {son['ndvi']:.2f}); danelik arpada yatma riski: azot %20 azaltıldı."
        if neden:
            ayar[i] = (oran, neden)
    return ayar


def _gunler(bas, son):
    t = bas
    while t <= son:
        yield t
        t += GUN


def _yagis(hava, t):
    return (hava.get(t.isoformat()) or {}).get("p") or 0.0


def ucus_penceresi(w, once_saat=None, bas_saat=None):
    """Dronla gübre atılabilecek en uzun kesintisiz saat aralığı (gündüz 07–18).

    Uçulabilir saat: rüzgar ≤ RUZGAR_SINIR, hamle ≤ HAMLE_SINIR, yağış yok.
    once_saat verilirse pencere o saatten önce bitmeli (yağıştan önce atmak için).
    Dönüş: (baş, son) saat ya da None. Saatlik veri yoksa günlük en yüksek rüzgara bakar.
    """
    saat = w.get("saat")
    if not saat:
        r = w.get("ruzgar")
        if (r is None or r <= RUZGAR_GUNLUK) and max(UCUS_BAS, bas_saat or 0) + UCUS_EN_AZ <= UCUS_SON:
            return (max(UCUS_BAS, bas_saat or 0), UCUS_SON)
        return None
    en_iyi, bas = None, None
    son_saat = min(UCUS_SON, once_saat if once_saat is not None else UCUS_SON)
    for h in range(max(UCUS_BAS, bas_saat or 0), son_saat + 1):
        x = saat[h] if h < son_saat else None
        iyi = bool(x and x[0] is not None and x[0] <= RUZGAR_SINIR and (x[1] is None or x[1] <= HAMLE_SINIR) and x[2] < 0.2)
        if iyi and bas is None:
            bas = h
        if not iyi and bas is not None:
            if h - bas >= UCUS_EN_AZ and (en_iyi is None or h - bas > en_iyi[1] - en_iyi[0]):
                en_iyi = (bas, h)
            bas = None
    return en_iyi


def _ilk_yagis_saati(w):
    for h, x in enumerate(w.get("saat") or []):
        if x and x[2] >= 0.5:
            return h
    return None


def _pencere_metni(p):
    return f"{p[0]:02d}:00–{p[1]:02d}:00"


def _gun_sec(yontem, kalemler, aralik, hava, su, sulama, toprak, bugun, simdi_saat=None, mesgul=(), ol_esik=OLASILIK_ESIK):
    """Uygulama günü. Dönüş: (gün, neden, uçuş penceresi) ya da (None, neden, None)"""
    doluluk = {}
    for g in (su or {}).get("gunler", []):
        if g.get("taw"):
            doluluk[g["t"]] = 100 * (1 - g["dr"] / g["taw"])
    sula_gun = None
    if su and su.get("gun_kaldi") is not None and su.get("durum") in ("acil", "yakin", "izle"):
        sula_gun = bugun + dt.timedelta(days=su["gun_kaldi"])
    ure = any(k["urun"] == "ure" for k in kalemler)
    elenen = {}

    def not_et(t, neden):
        elenen.setdefault(neden, []).append(t)

    adaylar, pencere = [], {}
    for t in aralik:
        w = hava.get(t.isoformat()) or {}
        if not w:
            continue
        p0 = w.get("p") or 0.0
        if w.get("tmax") is not None and w["tmax"] < 3:
            not_et(t, "don")
            continue
        if yontem == "serpme":  # dronla serpme: tarlaya girmek gerekmez, rüzgar ve yağışsız saat önemli
            if max(p0, _yagis(hava, t + GUN)) >= YAGIS_SEL:
                not_et(t, "sağanak")
                continue
            pc = ucus_penceresi(w, bas_saat=simdi_saat + 1 if (t == bugun and simdi_saat is not None) else None)
            if not pc:
                not_et(t, "rüzgar ya da yağış nedeniyle uçuşa uygun saat yok")
                continue
            pencere[t] = pc
        else:  # damla: gübreyi kısa bir sulamayla ver
            if t.isoformat() in mesgul:
                not_et(t, "tanklar o gün diğer damla tarlada")
                continue
            if p0 >= 10 or _yagis(hava, t + GUN) >= 15:
                not_et(t, "yağış")
                continue
            if toprak == "killi" and max(_yagis(hava, t - GUN), _yagis(hava, t - 2 * GUN)) >= 20:
                not_et(t, "killi toprak ıslak")
                continue
            if doluluk.get(t.isoformat(), 0) >= 97 and _yagis(hava, t + GUN) >= 5:
                not_et(t, "toprak dolu")
                continue
        adaylar.append(t)
    if not adaylar:
        nedenler = ", ".join(sorted(elenen)) or "hava verisi yok"
        return None, f"Uygun gün yok ({nedenler}).", None

    if yontem == "damla":
        if sula_gun and sula_gun in adaylar:
            return sula_gun, "Sulama zamanı da bu gün geliyor; gübreyi o sulamayla verin.", None
        return adaylar[0], "Yağış ve toprak durumu uygun; gübreyi kısa bir sulamayla verin.", None

    # dronla serpme
    soguk = statistics.mean([(hava.get(x.isoformat()) or {}).get("tmax") or 15 for x in adaylar]) < 12
    esik = YAGIS_SOGUK if soguk else YAGIS_IYI
    if sulama == "salma" and sula_gun and sula_gun in adaylar:
        return sula_gun, "Salma sulama zamanı geliyor; gübreyi sulamadan hemen önce atın, su toprağa indirir.", pencere[sula_gun]
    # Yağışlı günü bul, ondan önceki en yakın uygun güne at (en fazla 2 gün önce); yağış öğleden sonraysa aynı gün sabah.
    # Yağış: çoklu tahminde (4 model) o gün + ertesi gün toplamının eşiği geçme olasılığı ≥ %50. Üreyi toprağa indiren
    # birkaç gün içindeki toplam yağıştır, tek gün şart değil. Çoklu tahmin yoksa tek tahmin en az 1,5 kat olmalı.
    def yagis_olasi(w):
        o = w.get("olas")
        px = w.get("p") or 0.0
        if o:
            ol = o.get("p10_2", o["p10"]) if esik >= 10 else o.get("p6_2", o["p6"])
            if "p6_2" in o and (o.get("med") or 0) < 2 and o["p6"] < 0.3:
                ol = 0.0  # o gün kuru; yağış ertesi gün başlıyor: pencere o günden sayılır, bir gün erken atılmaz
            return ol >= ol_esik, ol, o.get("med_2", o.get("med") or 0)
        return px >= 1.5 * esik, None, px

    def yagis_metni(x, px, ol):
        if ol is None:
            return f"{x.strftime('%d.%m')} {_gun_adi(x)} günü ≈{_sayi(px)} mm yağış bekleniyor (yalnızca tek hava modeline göre)"
        return (f"{x.strftime('%d.%m')} {_gun_adi(x)} ve ertesi gün toplam ≈{_sayi(px)} mm yağış bekleniyor "
                f"(≥{esik} mm olasılığı %{round(ol * 100)})")

    son_gun = max(adaylar) + 3 * GUN
    en_yuksek, gec = None, None  # gec: yağış geliyor ama öncesinde atılabilecek gün/saat yok
    for x in _gunler(min(adaylar), son_gun):
        wx = hava.get(x.isoformat()) or {}
        tamam, ol, px = yagis_olasi(wx)
        if ol is not None and any(t < x for t in adaylar) and (en_yuksek is None or ol > en_yuksek[1]):
            en_yuksek = (x, ol)
        if not tamam:
            continue
        if px < YAGIS_SEL:
            ilk = _ilk_yagis_saati(wx)
            pc = ucus_penceresi(wx, once_saat=ilk, bas_saat=simdi_saat + 1 if (x == bugun and simdi_saat is not None) else None) \
                if ilk is not None and ilk >= UCUS_BAS + UCUS_EN_AZ else None
            once = [t for t in adaylar if x - 2 * GUN <= t < x]
            if pc and not once:
                return x, yagis_metni(x, px, ol) + f", yaklaşık {ilk:02d}:00'te başlıyor; gübreyi yağıştan önce atın.", pc
        once = [t for t in adaylar if x - 2 * GUN <= t < x]
        if once:
            t = once[-1]
            return t, yagis_metni(x, px, ol) + "; gübreyi yağıştan önce atın, yağış toprağa indirir.", pencere[t]
        gec = gec or x
    if not ure:
        t = adaylar[0]
        return t, "Bu gübre buharlaşmaya duyarlı değil; yağış beklemek gerekmez.", pencere[t]
    ek = ""
    if en_yuksek and en_yuksek[1] >= 0.15:
        ek = f" En olası gün {en_yuksek[0].strftime('%d.%m')} {_gun_adi(en_yuksek[0])}, ertesi günle birlikte olasılık %{round(en_yuksek[1] * 100)}."
    if gec:
        ne = "Bugün" if gec == bugun else f"{gec.strftime('%d.%m')} {_gun_adi(gec)} günü"
        return None, (f"{ne} yağış bekleniyor ama üreyi ondan önce atacak uygun zaman kalmadı. Sonraki günlerde üreyi toprağa indirecek "
                      f"yeni yağış (iki günde toplam ≥{esik} mm) henüz yeterince olası görünmüyor.{ek}"), None
    return None, (f"Önümüzdeki günlerde üreyi toprağa indirecek yağış (iki günde toplam ≥{esik} mm) yeterince olası görünmüyor.{ek}"), None


def haftalik(adimlar, hava, p, su, alan_da, bugun, simdi_saat=None, mesgul=(), ol_esik=OLASILIK_ESIK):
    yontem = "damla" if p.get("sulama") == "damla" else "serpme"
    son_tahmin = max((dt.date.fromisoformat(t) for t, w in hava.items() if w.get("tahmin")), default=bugun)
    hafta_son = min(bugun + dt.timedelta(days=6), son_tahmin)
    aktif = None
    for a in adimlar:
        if a["durum"] in ("yapildi", "beklemede", "kacti"):
            continue
        aktif = a
        break
    if not aktif:
        engelli = [a for a in adimlar if a["durum"] == "beklemede"]
        return {"karar": "tamam", "metin": "Bu sezonun planındaki gübrelerin hepsi verildi."
                + (" (Fosfor su analizi bekliyor.)" if engelli else "")}
    if aktif["bas"] is None or aktif["bas"] > hafta_son:
        ne_zaman = aktif["bas"].strftime("%d.%m.%Y") if aktif["bas"] else "ileride"
        return {"karar": "yok", "adim": aktif["ad"], "sonraki": aktif["bas"].isoformat() if aktif["bas"] else None,
                "metin": f"Bu hafta gübre yok. Sıradaki: {aktif['ad']}, tahminen {ne_zaman}."}

    kalemler = [k for k in aktif["kalemler"] if k["kalan"] > 0.25 and not k["engel"]]
    doz = []
    kapanis = aktif["son"]
    for k in kalemler:
        kg = k["kalan"]
        if yontem == "damla" and DAMLA_BOLUM > 1:
            parca = k["plan"] / DAMLA_BOLUM
            if kg > parca * 1.25 and not (kapanis and kapanis <= bugun + dt.timedelta(days=10)):
                kg = parca
        doz.append({**k, "kg": _yuvarla(kg, 0.5 if kg >= 2 else 0.1)})

    bas = max(bugun, aktif["bas"])
    if yontem == "damla" and aktif.get("kayit"):
        son_kayit = max(dt.date.fromisoformat(r["t"]) for r in aktif["kayit"])
        hic = [d for d in doz if d.get("verilen", 0) <= 0.05]
        if hic:  # bu dönemde hiç verilmemiş gübre (örn. ayrı depoda verilecek olan): ertesi günden itibaren
            doz = hic
            bas = max(bas, son_kayit + GUN)
        else:  # aynı gübrenin kalanı: en az 4 gün sonra
            bas = max(bas, son_kayit + dt.timedelta(days=4))
        if bas > hafta_son:
            return {"karar": "yok", "adim": aktif["ad"], "sonraki": bas.isoformat(),
                    "metin": f"Bu hafta gübre yok. {aktif['ad']} döneminin kalanı {bas.strftime('%d.%m.%Y')} sonrası verilecek."}
    son = hafta_son if not kapanis else min(hafta_son, kapanis + dt.timedelta(days=3))
    if son < bas:
        son = bas
    ayri = []
    if yontem == "damla":  # aynı depoda karışabilenler birlikte, karışmayanlar ayrı sulamada
        gruplar = karisim.grupla([d["urun"] for d in doz])
        ayri = [[d for d in doz if d["urun"] in g] for g in gruplar[1:]]
        doz = [d for d in doz if d["urun"] in gruplar[0]]
        # 1 tonluk tanklar: bir sulamada her tank en fazla bir dolum; fazlası sonraki sulamaya
        if alan_da:
            soguk = bas.month in (11, 12, 1, 2, 3)
            carpan = karisim.tank_siniri([(d["urun"], d["kg"] * alan_da) for d in doz], soguk)
            for d in doz:
                f = carpan.get(d["urun"], 1.0)
                if f < 1:
                    d["kg"] = max(0.1, math.floor(d["kg"] * f / 0.1) * 0.1)
                    d["bolundu"] = True
    gun, neden, saat = _gun_sec(yontem, doz, list(_gunler(bas, son)), hava, su, p.get("sulama"), p.get("toprak"), bugun, simdi_saat, mesgul, ol_esik)
    alternatif = None
    if gun is None and yontem == "serpme" and any(d["urun"] == "ure" for d in doz):
        kapaniyor = kapanis and kapanis <= bugun + dt.timedelta(days=10)
        an = []
        for d in doz:
            if d["urun"] == "ure":
                kg = _yuvarla(d["kg"] * 46 / 33)
                an.append({**d, "urun": "amonyum_nitrat", "ad": URUNLER["amonyum_nitrat"]["ad"], "kg": kg})
            else:
                an.append(d)
        gun2, neden2, saat2 = _gun_sec(yontem, an, list(_gunler(bas, son)), hava, su, p.get("sulama"), p.get("toprak"), bugun, simdi_saat, mesgul, ol_esik)
        if kapaniyor and gun2:
            doz, gun, saat = an, gun2, saat2
            neden = (neden + " Dönem kapanmak üzere olduğu için üre yerine aynı azotu veren amonyum nitrat önerildi "
                     "(buharlaşma kaybı çok daha az). " + neden2)
        elif gun2:
            pencere = f"{kapanis.strftime('%d.%m')} tarihine kadar" if kapanis else "bir süre daha"
            neden += f" Dönem {pencere} açık; yağışı beklemek kayıpsız olur."
            alternatif = {"gun": gun2.isoformat(), "kalemler": [_cikti_kalem(d, alan_da) for d in an],
                          "metin": f"Beklemek istemezsen: {gun2.strftime('%d.%m')} günü" + (f" {_pencere_metni(saat2)} arası" if saat2 else "")
                          + " " + ", ".join(f"{_cikti_kalem(d, alan_da)['ad']} {_sayi(d['kg'])} kg/da" for d in an) + " (yağış gerekmez)."}
    if aktif["tasinan_n"] > 0.3:
        neden += (f" Önceki dönemde kaydı olmayan azottan {_sayi(round(aktif['tasinan_n'], 1))} kg/da (saf) bu uygulamaya eklendi; "
                  "o dönemde gübre verdiysen kaydet, öneri düşer.")
    sonuc = {"adim": aktif["ad"], "yontem": yontem, "kalemler": [_cikti_kalem(d, alan_da) for d in doz],
             "neden": neden, "alternatif": alternatif, "not": aktif.get("not"),
             "son": kapanis.isoformat() if kapanis else None}
    if gun:
        sonuc.update({"karar": "uygula", "gun": gun.isoformat()})
        if saat:
            sonuc["saat"] = _pencere_metni(saat)
    else:
        sonuc.update({"karar": "bekle"})
    engel = [k for k in aktif["kalemler"] if k["engel"] == "su_analizi" and k["kalan"] > 0]
    if engel:
        sonuc["engel"] = (", ".join(k["ad"] for k in engel) + " sulama suyu analizi gelene kadar verilmiyor "
                          "(sudaki kalsiyum/magnezyum ile çökelip damlatıcıları tıkayabilir).")
    if yontem == "damla":
        sonuc["uygulama"] = ("Önce 15–20 dakika yalnızca su verin, gübreyi sulamanın ortasında verin, "
                             "en son 20–30 dakika temiz su ile boruları yıkayın.")
        sonuc["karisim"] = _karisim_bilgisi(doz, ayri, gun or bas, alan_da, p)
        bol = [d for d in doz if d.get("bolundu")]
        if bol:
            sonuc["karisim"]["bolundu"] = (", ".join(_urun_adi(d["urun"]) for d in bol)
                                           + " 1 tonluk tanka tek dolumda sığmadığı için bu sulamada bir kısmı veriliyor; "
                                           "kalanı 4 gün sonraki sulamada önerilecek.")
        if gun and mesgul:
            sonuc["karisim"]["ortak"] = "Tanklar diğer damla tarlayla ortak; günler çakışmayacak şekilde seçildi."
        if ayri and gun:
            sonraki = gun
            for g in ayri:
                aralik = list(_gunler(sonraki + GUN, max(son, sonraki + GUN)))
                g_gun, _, _ = _gun_sec(yontem, g, aralik, hava, su, p.get("sulama"), p.get("toprak"), bugun, simdi_saat, mesgul, ol_esik)
                sonuc["karisim"]["ayri"].append({
                    "gun": g_gun.isoformat() if g_gun else None, "kalemler": [_cikti_kalem(d, alan_da) for d in g],
                    "neden": karisim.ayri_neden(g[0]["urun"], [d["urun"] for d in doz], _urun_adi)})
                sonraki = g_gun or sonraki + GUN
    return sonuc


def _urun_adi(u):
    return URUNLER[u]["ad"].split(" (")[0]


def _karisim_bilgisi(doz, ayri, gun, alan_da, p):
    urunler = [d["urun"] for d in doz]
    soguk = gun.month in (11, 12, 1, 2, 3)
    nedenler = karisim.nedenler(urunler, _urun_adi)
    toplam = [(d["urun"], d["kg"] * alan_da) for d in doz] if alan_da else []
    tanklar = karisim.tank_plani(toplam, soguk) if toplam else []
    for t in tanklar:
        t["sira"] = karisim.cozme_sirasi([u for u, _ in t["kalemler"]], _urun_adi)
        t["kalemler"] = [{"urun": u, "ad": _urun_adi(u), "kg": kg} for u, kg in t["kalemler"]]
        t["dolum_kalemler"] = [{"urun": u, "ad": _urun_adi(u), "kg": kg} for u, kg in t["dolum_kalemler"]]
    return {
        "tanklar": tanklar, "ayar": karisim.ayarlar(tanklar, alan_da, p) if tanklar else None,
        "birlikte": len(urunler) > 1, "urunler": urunler, "nedenler": nedenler,
        "kural": karisim.KURAL if (len(urunler) > 1 or ayri) else None,
        "su_l": karisim.su_litre(toplam, soguk) if toplam else None, "soguk": soguk,
        "sira": karisim.cozme_sirasi(urunler, _urun_adi),
        "kavanoz": ("İlk kez karıştırırken bir kavanozda sulama suyuyla aynı oranda deneyin, 1–2 saat bekleyin; "
                    "bulanıklık ya da çökelek olursa birlikte vermeyin.") if len(urunler) > 1 else None,
        "ayri": [],
    }


def _cikti_kalem(d, alan_da):
    torba = TORBA.get(d["urun"], 50)
    toplam = d["kg"] * alan_da if alan_da else None
    return {"urun": d["urun"], "ad": URUNLER[d["urun"]]["ad"], "kg_da": d["kg"],
            "toplam": round(toplam / 5) * 5 if toplam else None,
            "torba": round(toplam / torba, 1) if toplam else None, "torba_kg": torba,
            "n": round(_n(d["urun"], d["kg"]), 2)}


def sezon_toplam(adimlar):
    def besin(anahtar, alan):
        return round(sum(k[alan] * URUNLER[k["urun"]].get(anahtar, 0) / 100 for a in adimlar for k in a["kalemler"]), 1)
    return {b: {"plan": besin(b, "plan"), "verilen": besin(b, "verilen")} for b in ("N", "P", "K")}


def hesapla(alan, p, hava, gozlem, su, kayitlar, kardes, alan_da, bugun, simdi_saat=None, mesgul=(), onceki_imza="", yaprak_kayit=()):
    """Bir tarlanın gübre durumu (veri.json'a yazılır) ya da None."""
    urun = p.get("urun")
    if urun not in ("bugday", "arpa", "misir") or not p.get("ekim") or (p.get("hasat") or "") > p["ekim"]:
        return None
    ekim = dt.date.fromisoformat(p["ekim"])
    if ekim > bugun + dt.timedelta(days=30):
        return None
    plan, tur, analiz = plan_sec(p, alan["ad"])
    if not plan:
        return None
    amac = p.get("amac") or ("dane" if urun == "arpa" else "silaj")
    tk = takvim(urun, ekim, hava, gozlem, bugun)
    evre = tk["evre"]
    ayar = uydu_ayari(urun, amac, plan, evre, gozlem, kardes, bugun)
    kayit = [r for r in kayitlar if r["t"] >= (ekim - dt.timedelta(days=20)).isoformat()]
    yk, y_ayar, y_adim = yaprak.sezon_kayitlari(yaprak_kayit, alan.get("id"), p), None, None
    if urun != "misir":  # sapa kalkma azotu: laboratuvar sonucu varsa uydu ayarının yerine geçer
        y_adim = next((i for i, a in enumerate(plan) if a["pencere"][0] == "z30"), None)
        if y_adim is not None:
            y_ayar = yaprak.azot_ayari(urun, amac, sum(_n(u, kg) for u, kg in plan[y_adim]["urunler"] if u in AZOTLU), evre.get("z30"), yk)
            if y_ayar:
                ayar[y_adim] = y_ayar
    adimlar = adimlari_kur(plan, evre, kayit, bugun, ayar, "damla" if p.get("sulama") == "damla" else "serpme",
                           (y_adim,) if y_ayar else ())
    onceki = (onceki_imza or "").split("|")  # telefona gitmiş son öneri: "uygula|2026-12-24|ure:13.0"
    korunan = onceki[0] == "uygula" and len(onceki) > 1 and onceki[1] >= bugun.isoformat()
    hafta = haftalik(adimlar, hava, p, su, alan_da, bugun, simdi_saat, mesgul, OLASILIK_KORU if korunan else OLASILIK_ESIK)
    if y_adim is not None and hafta.get("neden") and hafta.get("adim") == plan[y_adim]["ad"]:
        ornek = next((r for r in reversed(yk) if r.get("donem") == "sapa" and r.get("secim") == "alindi"), None)
        if y_ayar:
            hafta["neden"] += " " + y_ayar[1]
        elif ornek and not any(r.get("donem") == "sapa" and yaprak.sonuc_mu(r) for r in yk):
            son_bekle = min(dt.date.fromisoformat(ornek["t"]) + dt.timedelta(days=12), (evre.get("sapa_sonu") or bugun) - dt.timedelta(days=7))
            if son_bekle > bugun:
                hafta["neden"] += f" Yaprak analizi sonucu bekleniyor: {son_bekle.strftime('%d.%m')} tarihine kadar beklersen doz sonuca göre ayarlanır."
    donem = simdiki_donem(urun, evre, bugun)
    notlar = []
    if tk["uydu_cikis"]:
        if abs(tk["kayma"]) >= 20:
            notlar.append(f"Uyduda çıkış {dt.date.fromisoformat(tk['uydu_cikis']).strftime('%d.%m')} görüldü; dönem tarihleri "
                          f"buna göre {abs(tk['kayma'])} °C·gün {'öne' if tk['kayma'] > 0 else 'geriye'} alındı.")
        else:
            notlar.append(f"Uyduda çıkış {dt.date.fromisoformat(tk['uydu_cikis']).strftime('%d.%m')} görüldü; sıcaklık hesabıyla uyumlu.")
    if tk["iklim_gun"] > 5:
        notlar.append(f"{tk['iklim_gun']} günün sıcaklığı eksikti; o günler için bölge ortalaması kullanıldı.")
    if tur == "azot":
        notlar.append("Bu tarlanın toprak analizi yok: yalnızca azot öneriliyor.")
        if amac == "silaj" and urun != "misir":
            notlar.append("Silajda sap da tarladan gittiği için potasyum kaybı daneye göre çok daha fazladır; biçimden sonra, mısırdan önce toprak analizi yaptır.")
    return {
        "plan_turu": tur, "analiz": analiz, "amac": amac, "yontem": "damla" if p.get("sulama") == "damla" else "serpme",
        "gdd": tk["gdd"], "gdd_taban": 10 if urun == "misir" else 0, "donem": donem, "donem_adi": DONEM_ADI.get(donem, donem),
        "evreler": [{"k": k, "ad": EVRE_ADI.get(k, k), "t": evre[k].isoformat() if evre.get(k) else None,
                     "gecti": bool(evre.get(k) and evre[k] <= bugun)} for k in SIRA[tur_of(urun)]],
        "uydu_cikis": tk["uydu_cikis"], "kayma": tk["kayma"],
        "adimlar": [{
            "ad": a["ad"], "bas": a["bas"].isoformat() if a["bas"] else None, "son": a["son"].isoformat() if a["son"] else None,
            "durum": a["durum"], "not": a["not"], "ayar": a["ayar"], "tasindi": a.get("tasindi"),
            "n_plan": round(a["n_plan"] + a["tasinan_n"], 1), "n_kalan": round(a["n_kalan"], 1),
            "kalemler": [{"urun": k["urun"], "ad": k["ad"], "plan": k["plan"], "verilen": max(0.0, k["verilen"]),
                          "kalan": k["kalan"], "engel": k["engel"]} for k in a["kalemler"]],
        } for a in adimlar],
        "bu_hafta": hafta, "sezon": sezon_toplam(adimlar), "notlar": notlar,
        "kayitlar": sorted(kayit, key=lambda r: r["t"]),
    }


def imza(g):
    """Önerinin değişip değişmediğini anlamak için kısa özet."""
    h = (g or {}).get("bu_hafta") or {}
    return "|".join([h.get("karar", ""), h.get("gun", ""), ",".join(f"{k['urun']}:{k['kg_da']}" for k in h.get("kalemler", []))])


def satir(ad, g, adres=None):
    """Telegram için bir tarlanın haftalık gübre satırları."""
    h = g["bu_hafta"]
    out = [f"<b>{ad}</b> · {g['donem_adi']}"]
    if h["karar"] == "uygula":
        gun = dt.date.fromisoformat(h["gun"])
        out.append(f"🧪 <b>{_gun_adi(gun)} {gun.strftime('%d.%m')}</b>" + (f" {h['saat']}" if h.get("saat") else "")
                   + f" ({h['adim']}): " + ", ".join(
            f"{k['ad']} <b>{_sayi(k['kg_da'])} kg/da</b>"
            + (f" (tarlaya ≈{_sayi(k['toplam'])} kg, {_sayi(k['torba'])} torba)" if k.get("toplam") else "")
            for k in h["kalemler"]))
        out.append(h["neden"])
        k = h.get("karisim")
        if k:
            if k["birlikte"]:
                out.append("✅ <b>Bunlar aynı depoda karıştırılabilir:</b>")
                out += ["• " + n for n in k["nedenler"]]
            if k.get("kural"):
                out.append("<i>" + k["kural"] + "</i>")
            for t in k.get("tanklar", []):
                icerik = " + ".join(f"{x['kg']} kg {karisim._kucuk(x['ad'])}" for x in t["dolum_kalemler"])
                out.append(f"🛢 <b>Tank {t['no']}</b> ({t['ad']}): {icerik} + {t['su_l']} L su"
                           + (f" — {t['dolum']} kez doldurun (toplam " + " + ".join(f"{x['kg']} kg {karisim._kucuk(x['ad'])}" for x in t["kalemler"]) + ")"
                              if t["dolum"] > 1 else "") + ". " + t["sira"])
            if k.get("bolundu"):
                out.append("ℹ️ " + k["bolundu"])
            if k.get("tanklar") and k["soguk"]:
                out.append("Su miktarları kış (soğuk su) için hesaplandı; soğuk su gübreyi daha az çözer.")
            for s_ in (k.get("ayar") or {}).get("satirlar", []):
                out.append("⚙️ " + s_)
            if (k.get("ayar") or {}).get("eksik"):
                out.append("⚙️ Enjeksiyon süresi için " + " ve ".join(k["ayar"]["eksik"]) + " gerekli. " + karisim.OLCUM)
            if k.get("kavanoz"):
                out.append(k["kavanoz"])
            for a in k.get("ayri", []):
                gun_a = dt.date.fromisoformat(a["gun"]).strftime("%d.%m") if a.get("gun") else "sonraki uygun gün"
                out.append(f"⚠️ <b>Ayrı sulamada ({gun_a}):</b> " + ", ".join(
                    f"{x['ad']} {_sayi(x['kg_da'])} kg/da" for x in a["kalemler"]) + ". Neden: " + (a["neden"] or ""))
    elif h["karar"] == "bekle":
        out.append("⏸ Bekle: " + h["neden"])
        if h.get("alternatif"):
            out.append(h["alternatif"]["metin"])
    else:
        out.append(h["metin"])
    if h.get("engel"):
        out.append("ℹ️ " + h["engel"])
    return out


def _sayi(x):
    return f"{x:g}".replace(".", ",")


GUN_ADI = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]


def _gun_adi(t):
    return GUN_ADI[t.weekday()]
