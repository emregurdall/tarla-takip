"""Sezon karnesi: her tarla ve ekim için verim, su, gübre ve uydu gelişimi tek yerde; öteki tarlalarla ve geçmişle karşılaştırma.

Karne ekimden itibaren her hesaplamada güncellenir (ara karne) ve docs/sonuc/karneler.json'da saklanır. Hasat kaydedilince
kesinleşir; tarlaya yeni ürün ekilse de eski karne kalır. Sayılar kayıtlara dayanır: girilmeyen sulama ya da gübre karnede
yoktur. Karşılaştırma ipucu verir, sebep kanıtlamaz.
"""
import datetime as dt
import statistics

from .ayarlar import URUNLER
from .gubre import URUNLER as GUBRELER

TAHIL = ("bugday", "arpa")
YESIL = 0.7         # bu NDVI ve üstü "tam yeşil" gün sayılır
KARS_GUN = 60       # gelişim karşılaştırması ekimden bu kadar gün sonra başlar (daha erken yanıltır)
BOSLUK = 40         # iki görüntü arası bundan uzunsa arası doldurulmaz
UYARI_ADI = {"ndvi": "gelişme gerilemesi", "klorofil": "klorofil düşüşü", "klorofil_bolge": "klorofil düşüşü (bölge)",
             "gerileme": "bölgesel gerileme", "su_birikintisi": "su birikintisi", "don": "don", "sicak": "aşırı sıcak",
             "geride": "öteki tarlalardan geride", "susuzluk": "susuzluk belirtisi"}


def _t(s):
    return dt.date.fromisoformat(s)


def _s(x, b=1):
    return f"{round(x, b):g}".replace(".", ",")


def donem(urun, ekim):
    """(anahtar, ad): aynı dönemde ekilen ürünler birbiriyle karşılaştırılır."""
    e = _t(ekim)
    if urun in TAHIL:
        yil = e.year + (1 if e.month >= 8 else 0)
        return f"{yil}-kis", f"{yil} kışlık"
    return f"{e.year}-yaz", f"{e.year} mısır"


def gelisim(noktalar, ekim, son_gun):
    """Ekimden son_gun'a kadar günlük NDVI'nın ortalaması, tepe ve tam yeşil gün sayısı; görüntü yetersizse None."""
    e = _t(ekim)
    s = sorted(((_t(t) - e).days, v) for t, v in noktalar if v is not None and 0 <= (_t(t) - e).days <= son_gun + 5)
    if len(s) < 4 or s[0][0] > BOSLUK or son_gun - s[-1][0] > 25 or any(b[0] - a[0] > BOSLUK for a, b in zip(s, s[1:])):
        return None
    gunluk = []
    for g in range(s[0][0], min(son_gun, s[-1][0]) + 1):
        i = next(k for k, (x, _) in enumerate(s) if x >= g)
        if s[i][0] == g:
            gunluk.append(s[i][1])
        else:
            (x0, y0), (x1, y1) = s[i - 1], s[i]
            gunluk.append(y0 + (y1 - y0) * (g - x0) / (x1 - x0))
    tepe = max(s, key=lambda x: x[1])
    return {"ort": round(sum(gunluk) / len(gunluk), 3), "tepe": round(tepe[1], 2),
            "tepe_t": (e + dt.timedelta(days=tepe[0])).isoformat(), "yesil_gun": sum(v >= YESIL for v in gunluk)}


def hasat_toplam(kayitlar, alan, urun, ekim, hasat):
    """Bu sezona ait hasat kayıtları: aynı ekim yazılıysa o; yazılmamışsa ürünü uyan ve tarihi sezona düşen."""
    son = (_t(hasat) + dt.timedelta(days=15)).isoformat() if hasat else "9999"
    k = [r for r in kayitlar if r.get("alan") == alan and r.get("t")
         and (r.get("ekim") == ekim or (not r.get("ekim") and r.get("urun") in (None, urun) and ekim < r["t"] <= son))]
    ton = sum(float(r["ton"]) for r in k if r.get("ton"))
    return (round(ton, 1) or None), [r["not"] for r in k if r.get("not")]


def hesapla(eski, alan, p, dekar, su_sonuc, gubreler, gubre_sonuc, sezonlar, seri, uyarilar, bugun):
    """Bir tarlanın sürmekte olan (ya da yeni biten) sezonunun karnesi. eski: önceki hesaplamadaki hâli."""
    urun, ekim = p["urun"], p["ekim"]
    hasat = p["hasat"] if p.get("hasat") and p["hasat"] > ekim else None
    son = min(_t(hasat), bugun) if hasat else bugun
    gun = (son - _t(ekim)).days
    k = dict(eski or {})
    k.update({"alan": alan["id"], "ad": alan["ad"], "urun": urun, "amac": p.get("amac") or ("dane" if urun == "arpa" else "silaj"),
              "ekim": ekim, "hasat": hasat, "bitti": bool(hasat and hasat <= bugun.isoformat()), "gun": gun, "dekar": round(dekar, 1),
              "sulama": p.get("sulama"), "donem": donem(urun, ekim)[0], "donem_ad": donem(urun, ekim)[1]})
    # uydu: noktalar karnede birikir (gözlem dosyası yalnızca son ayları tutar)
    n = {t: v for t, v in (k.get("ndvi") or {}).items() if t >= ekim}
    n.update({t: v for t, v in seri if ekim <= t <= son.isoformat() and v is not None})
    k["ndvi"] = n
    k["gelisim"] = gelisim(n.items(), ekim, gun)
    # aynı uzunluktaki geçmiş sezonlar (bu tarla, aynı grup)
    gecmis = []
    for s in sezonlar:
        if s.get("urun") == "yok" or s["tur"] != ("kis" if urun in TAHIL else "yaz") or s.get("guven") != "iyi" and not s.get("ekim"):
            continue
        if s.get("urun") and (s["urun"] in TAHIL) != (urun in TAHIL):
            continue
        e = s.get("ekim") or s.get("tahmini_ekim")
        if not e or abs((_t(e) - _t(ekim)).days) < 60:
            continue
        g = gelisim(seri, e, gun)
        if g:
            gecmis.append(g["ort"])
    k["gecmis_ndvi"] = {"n": len(gecmis), "ort": round(statistics.mean(gecmis), 3)} if len(gecmis) >= 2 else None
    # su
    if su_sonuc and su_sonuc.get("gunler_tum"):
        g = [d for d in su_sonuc["gunler_tum"] if not d["tahmin"] and d["t"] <= son.isoformat()]
        stres = [d["t"] for d in g if d["dr"] > d["raw"]]
        k["su"] = {"yagis": round(sum(d["p"] for d in g)), "sulama": round(sum(d["i"] for d in g)),
                   "sulama_n": sum(d["i"] > 0 for d in g), "tuketim": round(sum(d["et"] for d in g)),
                   "stres_gun": len(stres), "stres_ilk": stres[0] if stres else None}
    # gübre
    bas = (_t(ekim) - dt.timedelta(days=20)).isoformat()
    kay = [r for r in gubreler if r.get("alan") == alan["id"] and r.get("t") and bas <= r["t"] <= son.isoformat() and r.get("kg")]
    k["gubre"] = {b: round(sum(float(r["kg"]) * GUBRELER.get(r["urun"], {}).get(b, 0) / 100 for r in kay), 1) for b in ("N", "P", "K")}
    k["gubre"]["kayit"] = len({(r["t"], r["urun"]) for r in kay})
    plan = ((gubre_sonuc or {}).get("sezon") or {}).get("N", {}).get("plan")
    k["gubre"]["plan_N"] = plan if plan is not None else ((eski or {}).get("gubre") or {}).get("plan_N")
    # sağlık uyarıları (tür başına ilk tarih)
    if not k["bitti"]:
        u = dict(k.get("uyari") or {})
        for x in uyarilar:
            tur = x["anahtar"].split(":")[0]
            if tur in UYARI_ADI:
                u.setdefault(tur, bugun.isoformat())
        k["uyari"] = u
    return k


def guncelle(karneler, yeni, hasatlar):
    """Saklanan karneleri tazele: yenileri yaz, düzeltilen ekimi temizle, hasat miktarını ve karşılaştırmaları işle."""
    for k in yeni:
        for x in [x for x, e in karneler.items() if e["alan"] == k["alan"] and e["ekim"] != k["ekim"] and not e["bitti"]]:
            if abs((_t(karneler[x]["ekim"]) - _t(k["ekim"])).days) <= 60:
                karneler.pop(x)  # ekim tarihi düzeltilmiş
            else:
                karneler[x]["bitti"] = True  # yeni ürün ekilmiş, hasat kaydedilmemiş
        karneler[f"{k['alan']}|{k['ekim']}"] = k
    for k in karneler.values():
        ton, notlar = hasat_toplam(hasatlar, k["alan"], k["urun"], k["ekim"], k["hasat"])
        k["ton"], k["notlar"] = ton, notlar
        k["verim"] = round(ton / k["dekar"], 3) if ton and k["dekar"] else None
        s = k.get("su") or {}
        mm = s.get("yagis", 0) + s.get("sulama", 0)
        k["su_verimi"] = round(k["verim"] * 1000 / mm, 1) if k["verim"] and mm and k["bitti"] else None  # kg ürün / m³ su
    for k in karneler.values():
        k["kars"], k["yorum"] = karsilastir(k, list(karneler.values()))
    return karneler


def ayni_urun(k, hepsi):
    return [x for x in hepsi if x is not k and x["donem"] == k["donem"] and x["urun"] == k["urun"] and x["amac"] == k["amac"]]


def karsilastir(k, hepsi):
    """Öteki tarlaların ortancası, kendi geçmişi ve sade değerlendirme cümleleri."""
    es = ayni_urun(k, hepsi)
    y, kars = [], {}
    g = k.get("gelisim")

    verimler = sorted([x["verim"] for x in es if x["verim"]] + ([k["verim"]] if k["verim"] else []), reverse=True)
    if k["verim"] and len(verimler) >= 2:
        kars["sira"], kars["sayi"] = verimler.index(k["verim"]) + 1, len(verimler)
        ort = statistics.median([x["verim"] for x in es if x["verim"]])
        kars["verim"] = round(ort, 2)
        f = round(100 * (k["verim"] / ort - 1))
        y.append(f"Verim {_s(k['verim'], 2)} ton/da; aynı ürünlü öteki tarlaların ortancası {_s(ort, 2)} ton/da"
                 + (f" (%{abs(f)} {'yüksek' if f > 0 else 'düşük'})." if abs(f) >= 3 else " (benzer)."))
    onceki = sorted([x for x in hepsi if x["alan"] == k["alan"] and x["urun"] == k["urun"] and x["amac"] == k["amac"]
                     and x["ekim"] < k["ekim"] and x["verim"]], key=lambda x: x["ekim"])
    if k["verim"] and onceki:
        kars["onceki"] = {"donem": onceki[-1]["donem_ad"], "verim": onceki[-1]["verim"]}
        y.append(f"Bu tarlanın önceki verimi: {onceki[-1]['donem_ad']} {_s(onceki[-1]['verim'], 2)} ton/da.")

    # gelişim: aynı gün sayısına kadar (±10 gün) gelmiş tarlalarla
    esg = [x["gelisim"]["ort"] for x in es if x.get("gelisim") and abs(x["gun"] - k["gun"]) <= 10]
    if g and esg and k["gun"] >= KARS_GUN:
        kars["ndvi"] = round(statistics.median(esg), 3)
        f = g["ort"] - kars["ndvi"]
        if abs(f) >= 0.05:
            y.append(f"Uydu gelişimi öteki tarlalardan {'güçlü' if f > 0 else 'zayıf'} (ortalama NDVI {_s(g['ort'], 2)}, onlarda {_s(kars['ndvi'], 2)}).")
    gn = k.get("gecmis_ndvi")
    if g and gn and k["gun"] >= KARS_GUN:
        f = g["ort"] - gn["ort"]
        if abs(f) >= 0.05:
            y.append(f"Bu tarlanın geçmiş {gn['n']} sezonuna göre gelişim {'daha iyi' if f > 0 else 'daha zayıf'} "
                     f"(ortalama NDVI {_s(g['ort'], 2)}, geçmişte {_s(gn['ort'], 2)}).")

    s = k.get("su") or {}
    if s:
        if s["stres_gun"] >= 3:
            y.append(f"Su hesabına göre {s['stres_gun']} gün sulama sınırının altında kaldı (ilk: {_t(s['stres_ilk']).strftime('%d.%m')}); "
                     + ("sulama aralığını kısaltmak düşünülebilir." if s["sulama_n"] else "kayıtlı sulama yok, suladıysan kaydet; yoksa bu sayı yanlış çıkar."))
        elif k["urun"] == "misir" and not s["sulama_n"] and k["gun"] >= 40:
            y.append("Kayıtlı sulama yok; suladıysan kaydet, yoksa su bölümü eksik kalır.")
    gb = k["gubre"]
    if gb.get("plan_N") and k["bitti"]:
        if not gb["kayit"]:
            y.append(f"Kayıtlı gübre yok (öneri dekara {_s(gb['plan_N'])} kg saf azottu).")
        elif gb["N"] < 0.8 * gb["plan_N"]:
            y.append(f"Verilen azot önerinin altında: dekara {_s(gb['N'])} kg, öneri {_s(gb['plan_N'])} kg.")
        elif gb["N"] > 1.2 * gb["plan_N"]:
            y.append(f"Verilen azot önerinin üstünde: dekara {_s(gb['N'])} kg, öneri {_s(gb['plan_N'])} kg.")
    if k.get("uyari"):
        y.append("Sezon içi uyarılar: " + ", ".join(f"{UYARI_ADI[a]} ({_t(t).strftime('%d.%m')})" for a, t in sorted(k["uyari"].items(), key=lambda z: z[1])) + ".")
    if k["bitti"] and not k["verim"]:
        y.insert(0, "Hasat miktarı girilmedi; girince verim karşılaştırması da çıkar." if k["hasat"]
                 else "Hasat kaydı yok; tarihi ve miktarı girersen verim karşılaştırması da çıkar.")
    return kars, y


def sayfa(k):
    """veri.json'a giden hâli (uydu noktaları ve iç bilgiler hariç)."""
    return {a: b for a, b in k.items() if a not in ("ndvi", "gonderildi")}


def metin(k, kacis=lambda s: s):
    """Tek tarlanın karnesi (Telegram)."""
    g, s, gb = k.get("gelisim"), k.get("su"), k["gubre"]
    urun = URUNLER[k["urun"]]["ad"] + (" (dane)" if k["amac"] == "dane" else " (silaj)")
    r = [f"📊 <b>{kacis(k['ad'])}</b> · {k['donem_ad']} · {urun}" + ("" if k["bitti"] else " · ara karne"),
         f"Ekim {_t(k['ekim']).strftime('%d.%m.%Y')}" + (f", hasat {_t(k['hasat']).strftime('%d.%m.%Y')}" if k["hasat"] else "") + f" ({k['gun']} gün)"]
    if k["verim"]:
        r.append(f"🌾 {_s(k['ton'])} ton, <b>{_s(k['verim'], 2)} ton/da</b>" + (f" ({k['kars']['sayi']} tarlada {k['kars']['sira']}.)" if k["kars"].get("sira") else ""))
    if g:
        r.append(f"🌱 Uydu: tepe NDVI {_s(g['tepe'], 2)}, {g['yesil_gun']} gün tam yeşil")
    if s:
        r.append(f"💧 Yağış {s['yagis']} mm, sulama {s['sulama']} mm ({s['sulama_n']} kez), sulama sınırı altında {s['stres_gun']} gün"
                 + (f"; 1 ton suya {_s(k['su_verimi'])} kg ürün" if k.get("su_verimi") else ""))
    r.append(f"🧪 Verilen saf N-P-K: {_s(gb['N'])}-{_s(gb['P'])}-{_s(gb['K'])} kg/da" + (f" (azot önerisi {_s(gb['plan_N'])})" if gb.get("plan_N") else ""))
    return "\n".join(r + [f"• {kacis(x)}" for x in k["yorum"]])


def ozet(karneler, kacis=lambda s: s):
    """En son dönemin bütün tarlaları kısa karşılaştırma olarak (Telegram)."""
    if not karneler:
        return "Henüz karne yok; tarlalara ürün ve ekim tarihi girince oluşur."
    son = max(karneler, key=lambda k: k["ekim"])["donem"]
    r = []
    for d in dict.fromkeys([son] + [k["donem"] for k in karneler if not k["bitti"]]):
        liste = sorted([k for k in karneler if k["donem"] == d],
                       key=lambda k: (k["urun"], -(k["verim"] or 0), -((k.get("gelisim") or {}).get("ort") or 0)))
        r.append(f"📊 <b>{liste[0]['donem_ad']} karnesi</b>" + ("" if all(k["bitti"] for k in liste) else " (sezon sürüyor)"))
        for k in liste:
            s, g = k.get("su") or {}, k.get("gelisim")
            r.append(f"\n<b>{kacis(k['ad'])}</b> · {URUNLER[k['urun']]['ad']} · {k['gun']}. gün" + (" · hasat edildi" if k["bitti"] else ""))
            r.append((f"Verim <b>{_s(k['verim'], 2)} ton/da</b> · " if k["verim"] else "") + (f"NDVI ort. {_s(g['ort'], 2)} · " if g else "")
                     + f"yağış+sulama {s.get('yagis', 0)}+{s.get('sulama', 0)} mm · azot {_s(k['gubre']['N'])} kg/da")
    return "\n".join(r)
