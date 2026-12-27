"""Yaprak (bitki) analizi: örnek alma zamanı, sonucun yorumu ve azot dozuna etkisi.

Zamanlama: buğday/arpada sapa kalkma başı (Zadoks 30) — örnek erken alınırsa azot yüksek, geç alınırsa düşük çıkar
(Virginia Coop. Ext. 424-026). Mısırda 4–6 yaprak (bitki 30 cm'den kısa) ve koçan püskülü (koçan yaprağı).

Yeterlik sınırları: tahıl — Arkansas Üniv. MP404 Tablo 5-10 (fosfor alt sınırı sapa kalkma için metindeki %0,30),
arpa azotu — Virginia Tech kışlık arpa kılavuzu; mısır — Kansas State eUpdate 1110 (Temmuz 2026).
Azot dozu: buğday — Rutgers FS1188 (sapa kalkmada bitki azotu → azot), arpa — Virginia Tech
(%3,5'te 0, %2,7'de 70 lb/acre). Mısır için azot oranından doz veren kaynak kullanılmadığından doz değişmez.
"""
import datetime as dt

GUN = dt.timedelta(days=1)
LB_ACRE = 0.1121  # lb/acre → kg/da

ONCE = 5         # örnek penceresi dönem başından bu kadar gün önce açılır
SONRA = 5        # ve bu kadar gün sonra kapanır (tahıl)
HAZIRLIK = 12    # pencere açılmadan bu kadar gün önce ilk haber: laboratuvar ayarlansın
DOZ_ARALIK = 10  # örnek, sapa kalkma başından en fazla bu kadar gün uzaksa doza çevrilir
SONUC_BEKLE = 10 # örnekten bu kadar gün sonra sonuç girilmediyse bir kez hatırlat

BESIN = {"N": ("Azot", "%"), "P": ("Fosfor", "%"), "K": ("Potasyum", "%"), "S": ("Kükürt", "%"), "Ca": ("Kalsiyum", "%"),
         "Mg": ("Magnezyum", "%"), "Zn": ("Çinko", "ppm"), "Mn": ("Mangan", "ppm"), "Fe": ("Demir", "ppm"),
         "Cu": ("Bakır", "ppm"), "B": ("Bor", "ppm")}

# (kritik, yeterli alt, yeterli üst); kritik None: kaynakta yok
_TAHIL = {"N": (3.0, 4.0, 5.0), "P": (0.15, 0.30, 0.50), "K": (2.0, 2.5, 5.0), "S": (0.10, 0.15, 0.65), "Ca": (0.15, 0.2, 1.0),
          "Mg": (0.10, 0.14, 1.0), "Zn": (15, 18, 70), "Mn": (15, 20, 150), "Fe": (25, 30, 200), "Cu": (3.0, 4.5, 15), "B": (1.0, 1.5, 4.0)}
SINIR = {
    ("bugday", "sapa"): _TAHIL,
    ("arpa", "sapa"): {**_TAHIL, "N": (2.7, 3.5, 5.0)},
    ("misir", "genc"): {"N": (None, 3.5, 5.0), "P": (None, 0.3, 0.5), "K": (None, 2.5, 4.0), "S": (None, 0.2, 0.5), "Ca": (None, 0.3, 0.7),
                        "Mg": (None, 0.15, 0.45), "Zn": (None, 20, 60), "Mn": (None, 20, 150), "Fe": (None, 50, 250), "Cu": (None, 5, 20), "B": (None, 5, 25)},
    ("misir", "kocan"): {"N": (None, 2.75, 3.5), "P": (None, 0.25, 0.45), "K": (None, 1.75, 2.25), "S": (None, 0.15, 0.5), "Ca": (None, 0.25, 0.5),
                         "Mg": (None, 0.16, 0.6), "Zn": (None, 15, 70), "Mn": (None, 20, 150), "Fe": (None, 20, 200), "Cu": (None, 5, 25), "B": (None, 4, 25)},
}
DONEM_ADI = {"sapa": "Sapa kalkma başı", "genc": "4–6 yaprak (bitki 30 cm'den kısa)", "kocan": "Koçan püskülü"}
_KAGIT = "Kağıt torbaya koy, naylon kullanma (terler, çürür). Aynı gün laboratuvara ver; 24 saati geçecekse gölgede kurut."
NASIL = {
    "sapa": ["Önce dönemi doğrula: yaprak kınları dikleşmiş olmalı; bir sapı boyuna yar, dipte yaklaşık 1 cm içi boş bölüm görünmeli. "
             "Görünmüyorsa birkaç gün sonra tekrar bak.",
             "Tarlanın 20–30 ayrı yerinden birer avuç bitkiyi topraktan 1 cm yukarıdan kes. Yol kenarı, su biriken ve farklı görünen yerlerden alma.",
             "Toprağı silkele, kuru yaprakları ayıkla, hepsini karıştır; karışımdan üç avuç yeter.", _KAGIT],
    "genc": ["Bitkiler 30 cm'yi geçmeden, tarlanın her yanından 15–20 bitkiyi topraktan 1 cm yukarıdan kes.",
             "Toprağı silkele, kökü katma. Yol kenarından ve farklı görünen yerlerden alma.", _KAGIT],
    "kocan": ["Püskül yeni çıktığında (kahverengiye dönmeden), tarlanın her yanından 15–20 bitkinin üst koçanının hemen altındaki yaprağı al.",
              "Susuz kalmış ya da hastalıklı bitkiden alma.", _KAGIT],
}


def _sayi(x):
    return f"{x:g}".replace(".", ",")


def _g(t):
    return t.strftime("%d.%m")


def pencereler(urun, evre):
    """evre: {anahtar: tarih}. Dönüş: [(dönem, baş, son)]"""
    if urun in ("bugday", "arpa"):
        z = evre.get("z30")
        return [("sapa", z - ONCE * GUN, z + SONRA * GUN)] if z else []
    if urun == "misir":
        out = []
        if evre.get("V4"):
            son = evre["V4"] + 6 * GUN
            if evre.get("V8"):
                son = min(son, evre["V8"])
            out.append(("genc", evre["V4"], son))
        if evre.get("R1"):
            out.append(("kocan", evre["R1"], evre["R1"] + 6 * GUN))
        return out
    return []


def sezon_kayitlari(kayitlar, aid, p):
    """Bu tarlanın bu sezona ait kayıtları (örnek tarihi ekimden sonra, hasattan önce)."""
    if not p.get("ekim"):
        return []
    son = p["hasat"] if (p.get("hasat") or "") > p["ekim"] else "9999"
    return sorted((r for r in kayitlar if isinstance(r, dict) and r.get("alan") == aid and r.get("t") and p["ekim"] <= r["t"] <= son),
                  key=lambda r: r["t"])


def sonuc_mu(r):
    return any(isinstance((r.get("deger") or {}).get(b), (int, float)) for b in BESIN)


def degerlendir(urun, donem, deger):
    """[{b, ad, birim, deger, alt, ust, durum: dusuk|sinirda|yeterli|yuksek}]"""
    s = SINIR.get((urun, donem)) or {}
    out = []
    for b, (ad, birim) in BESIN.items():
        v = deger.get(b)
        if not isinstance(v, (int, float)) or b not in s:
            continue
        kritik, alt, ust = s[b]
        if v < alt:
            d = "sinirda" if kritik is not None and v >= kritik else "dusuk"
        else:
            d = "yeterli" if v <= ust else "yuksek"
        out.append({"b": b, "ad": ad, "birim": birim, "deger": v, "alt": alt, "ust": ust, "durum": d})
    return out


def _ara(n, noktalar):
    """noktalar: azalan azot oranına göre [(%N, kg/da)]; arası doğrusal, uçlarda sabit."""
    if n >= noktalar[0][0]:
        return noktalar[0][1]
    for (x1, y1), (x2, y2) in zip(noktalar, noktalar[1:]):
        if n >= x2:
            return y1 + (x1 - n) / (x1 - x2) * (y2 - y1)
    return noktalar[-1][1]


def onerilen_azot(urun, n):
    """Kılavuzun sapa kalkma başındaki bitki azotuna göre verdiği saf azot (kg/da)."""
    if urun == "bugday":   # Rutgers: ~5,0 → 0; 4,5–4,0 → 20–40; 3,5–3,0 → 40–60; <3,0 → en fazla 80 lb/acre
        t = [(5.0, 0), (4.5, 20), (4.0, 40), (3.5, 40), (3.0, 60), (2.7, 80)]
    elif urun == "arpa":   # Virginia: 3,5 → 0; 2,7 → 70 lb/acre
        t = [(3.5, 0), (2.7, 70)]
    else:
        return None
    return _ara(n, t) * LB_ACRE


def azot_ayari(urun, amac, n_plan, z30, kayitlar):
    """Sapa kalkma azotuna çarpan. Dönüş: (oran, neden) ya da None. kayitlar: bu sezonun kayıtları."""
    r = next((r for r in reversed(kayitlar) if r.get("donem") == "sapa" and isinstance((r.get("deger") or {}).get("N"), (int, float))), None)
    if not r or not z30 or not n_plan:
        return None
    fark = abs((dt.date.fromisoformat(r["t"]) - z30).days)
    n = r["deger"]["N"]
    kaynak = f"Yaprak analizi ({_g(dt.date.fromisoformat(r['t']))}): bitkide azot %{_sayi(n)}."
    if fark > DOZ_ARALIK:
        return None
    hedef = onerilen_azot(urun, n)
    if hedef is None:
        return None
    ust = 1.3
    if urun == "arpa" and amac == "dane":  # yatma: danelik arpada yalnızca belirgin eksiklikte artar
        ust = 1.2 if n < 2.7 else 1.0
    oran = max(0.4, min(ust, hedef / n_plan))
    if abs(oran - 1) < 0.05:
        return 1.0, kaynak + " Planlanan doz uygun, değiştirilmedi."
    yon = f"azot %{round(abs(oran - 1) * 100)} {'artırıldı' if oran > 1 else 'azaltıldı'}"
    ek = ""
    if oran == 0.4 and hedef / n_plan < 0.4:
        ek = " Kılavuz daha da azını yeterli görüyor; tek örneğe güvenip azot tümüyle kesilmedi."
    elif oran == ust and hedef / n_plan > ust and ust > 1:
        ek = " Kılavuz daha fazlasını gösteriyor; yatma riski için artış sınırlandı."
    return round(oran, 2), f"{kaynak} {'Bitki azotça iyi durumda' if oran < 1 else 'Bitki azot istiyor'}; sapa kalkma dozunda {yon}.{ek}"


def yorumla(urun, donem, kayit, degerler, z30):
    out = []
    v = {x["b"]: x for x in degerler}
    if donem == "sapa" and z30 and abs((dt.date.fromisoformat(kayit["t"]) - z30).days) > DOZ_ARALIK:
        out.append(f"Örnek, tahmini sapa kalkma başından ({_g(z30)}) {DOZ_ARALIK} günden uzak alınmış. Erken örnekte azot yüksek, geç örnekte düşük "
                   "çıkar; bu yüzden gübre dozu değiştirilmedi.")
    n = v.get("N")
    if n:
        out.append({"dusuk": "Azot düşük: bitki azot istiyor.", "sinirda": "Azot biraz düşük.",
                    "yeterli": "Azot yeterli.", "yuksek": "Azot yüksek: fazla azot yatma ve hastalık riskini artırır."}[n["durum"]]
                   + (" Mısırda doz kendiliğinden değişmez; sıradaki azotu geciktirme." if urun == "misir" and n["durum"] == "dusuk" and donem == "genc" else ""))
    if v.get("S") and n and v["S"]["deger"] > 0 and n["deger"] / v["S"]["deger"] > 18 and urun != "misir":
        out.append(f"Azot/kükürt oranı {round(n['deger'] / v['S']['deger'])}: 18'in üstü kükürt eksikliğine işaret eder.")
    eksik = [x["ad"].lower() for x in degerler if x["b"] != "N" and x["durum"] in ("dusuk", "sinirda")]
    if eksik:
        out.append(f"Sınırın altında: {', '.join(eksik)}. Program bunlar için doz önermez; toprak analiziyle birlikte ziraat mühendisine danış.")
    elif len(degerler) > 1:
        out.append("Azot dışındaki besinlerde eksiklik görünmüyor.")
    return out


def durum(aid, p, evreler, adimlar, kayitlar, bugun):
    """veri.json'a yazılan özet: her örnek dönemi için tarih, durum, sonuç ve yorum. evreler/adimlar: gübre sonucundan."""
    urun = p.get("urun")
    evre = {e["k"]: dt.date.fromisoformat(e["t"]) for e in evreler if e.get("t")}
    kay = sezon_kayitlari(kayitlar, aid, p)
    out = []
    for donem, bas, son in pencereler(urun, evre):
        k = [r for r in kay if r.get("donem") == donem]
        sonuc = next((r for r in reversed(k) if sonuc_mu(r)), None)
        alindi = next((r for r in reversed(k) if r.get("secim") == "alindi"), None)
        vaz = any(r.get("secim") == "yok" for r in k)
        # tahılda örneğin amacı sapa kalkma azotunu ayarlamak: o gübre verildiyse örnek gereksiz
        verildi = donem == "sapa" and any(a["ad"].startswith("Sapa kalkma") and a["durum"] == "yapildi" for a in adimlar)
        if sonuc:
            d = "sonuc"
        elif alindi:
            d = "alindi"
        elif vaz:
            d = "yok"
        elif verildi:
            d = "gerek_yok"
        elif bugun > son:
            d = "gecti"
        elif bugun >= bas:
            d = "simdi"
        elif bugun >= bas - HAZIRLIK * GUN:
            d = "yaklasiyor"
        else:
            d = "ileride"
        o = {"donem": donem, "ad": DONEM_ADI[donem], "bas": bas.isoformat(), "son": son.isoformat(), "durum": d, "nasil": NASIL[donem]}
        if alindi:
            o["ornek"] = alindi["t"]
        if sonuc:
            dg = degerlendir(urun, donem, sonuc["deger"])
            o.update({"ornek": sonuc["t"], "degerler": dg, "yorum": yorumla(urun, donem, sonuc, dg, evre.get("z30"))})
            doz = next((a["ayar"] for a in adimlar if donem == "sapa" and (a.get("ayar") or "").startswith("Yaprak analizi")), None)
            if doz:
                o["yorum"].insert(0, doz)
        out.append(o)
    return out


def bildirim(tarlalar, gd, bugun, kacis):
    """Gönderilecek mesajlar. tarlalar: [(id, ad, ekim, durum listesi)]; gd: durum.json'daki defter.

    Dönüş: [(metin, klavye, [işaretlenecek anahtarlar])]. Her tarla ve dönem için her haber bir kez gider.
    """
    def yeni(tur, sart):
        return [(aid, ad, o, f"{aid}|{ekim}|{o['donem']}|{tur}") for aid, ad, ekim, liste in tarlalar for o in liste
                if sart(o) and f"{aid}|{ekim}|{o['donem']}|{tur}" not in gd]

    def tarih(o, k):
        return _g(dt.date.fromisoformat(o[k]))

    out = []
    x = yeni("hazirlik", lambda o: o["durum"] == "yaklasiyor")
    if x:
        out.append(("🍃 <b>Yaprak analizi yaklaşıyor</b>\n" + "\n".join(
            f"• <b>{kacis(ad)}</b>: örnek {tarih(o, 'bas')}–{tarih(o, 'son')} arası ({o['ad'].lower()})" for _, ad, o, _ in x)
            + "\n\nŞimdiden laboratuvarı ara: <b>yaprak analizi sonucu kaç günde çıkıyor?</b> 7–10 günü geçerse sonuç gübreye yetişmez. "
              "En az azot baktır; standart yaprak paketi diğer besinleri de gösterir. Zamanı gelince nasıl örnek alınacağını yazacağım.",
            None, [k for *_, k in x]))
    x = yeni("zaman", lambda o: o["durum"] == "simdi")
    for donem in dict.fromkeys(o["donem"] for _, _, o, _ in x):
        g = [y for y in x if y[2]["donem"] == donem]
        kl = []
        for aid, ad, _, _ in g:
            kl.append([{"text": f"✅ {ad}: örnek aldım", "callback_data": f"l:{aid}:{donem}:a"}])
            kl.append([{"text": f"✖ {ad}: yaptırmayacağım", "callback_data": f"l:{aid}:{donem}:y"}])
        amac = {"sapa": "Sonuç, sapa kalkma azotunun dozunu belirleyecek.", "genc": "Sonuç, 8 yaprak öncesi azotun yeterli olup olmadığını gösterir.",
                "kocan": "Bu örnek sezonun gübre programını sınar; gelecek yılın planına yarar."}[donem]
        out.append(("🍃 <b>Yaprak örneği alma zamanı</b>\n" + "\n".join(
            f"• <b>{kacis(ad)}</b>: en geç {tarih(o, 'son')}" for _, ad, o, _ in g)
            + f"\n{amac} Her tarladan ayrı örnek al, torbaya tarla adını yaz.\n\n"
            + "\n".join(f"{i}. {s}" for i, s in enumerate(NASIL[donem], 1)), {"inline_keyboard": kl}, [k for *_, k in g]))
    x = yeni("sonuc", lambda o: o["durum"] == "alindi" and (bugun - dt.date.fromisoformat(o["ornek"])).days >= SONUC_BEKLE)
    if x:
        out.append(("🍃 <b>Yaprak analizi sonucu geldi mi?</b>\n" + "\n".join(
            f"• <b>{kacis(ad)}</b>: örnek {tarih(o, 'ornek')}" for _, ad, o, _ in x)
            + "\nGeldiyse sitede Kaydet → Yaprak analizi bölümünden gir; gelmediyse laboratuvarı ara.", None, [k for *_, k in x]))
    return out
