"""Hızlı testler (ağ gerekmez). Her kod değişikliğinde GitHub'da çalışır: python test/birim_test.py"""
import datetime as dt
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from islem import gubre, hava, karne, su, telegram, yaprak, yorum  # noqa: E402
from islem.ayarlar import URUNLER  # noqa: E402

G = dt.timedelta(days=1)


class Yanit:
    status_code = 200

    def __init__(self, d):
        self.d = d

    def raise_for_status(self):
        pass

    def json(self):
        return self.d


def iklim(bas, gun, bugun, yagis=lambda t: 0.0, et0=lambda t: 1.0):
    """Aylık ortalama sıcaklıkla sahte hava."""
    out = {}
    for k in range(gun):
        t = bas + k * G
        m = gubre.AYLIK_ORTALAMA[t.month]
        out[t.isoformat()] = {"et0": et0(t), "p": yagis(t), "tmin": m - 5, "tmax": m + 5, "tahmin": t > bugun, "ruzgar": 8}
    return out


def test_olasilik():
    """Çoklu tahmin gerçekten hesaplanıyor (bir kez sessizce bozulmuştu)."""
    d = {"daily": {"time": ["2026-12-25", "2026-12-26"],
                   **{f"precipitation_sum_member{i:02d}": [6.0, 6.0 if i <= 15 else 0.0] for i in range(1, 21)}}}
    ob = {}
    with mock.patch.object(hava.requests, "get", return_value=Yanit(d)):
        o = hava.yagis_olasiligi(37.8, 27.9, ob)
    assert o["2026-12-25"]["n_model"] == 4 and o["2026-12-25"]["p10"] == 0 and o["2026-12-25"]["p10_2"] == 0.75, o
    with mock.patch.object(hava, "_get", side_effect=RuntimeError("servis kapalı")):  # yedek
        assert hava.yagis_olasiligi(37.8, 27.9, ob) == o
        assert hava.yagis_olasiligi(37.8, 27.9, {}) == {}


def test_hava_yedek():
    gun = {"daily": {"time": ["2026-12-22", "2026-12-23"], "et0_fao_evapotranspiration": [1, 1], "precipitation_sum": [0, 2],
                     "temperature_2m_min": [3, 3], "temperature_2m_max": [12, 12], "wind_speed_10m_max": [9, 9]}}
    ob, b = {}, dt.date(2026, 12, 22)
    with mock.patch.object(hava.requests, "get", return_value=Yanit(gun)):
        ilk = hava.gunluk(37.8, 27.9, b, b, ob)
    with mock.patch.object(hava, "_get", side_effect=RuntimeError("servis kapalı")):
        assert hava.gunluk(37.8, 27.9, b, b, ob) == ilk


def test_mesaj_bolme():
    metin = "\n".join(f"<b>Tarla {i}</b> " + "x" * 200 for i in range(60))
    p = telegram.parcala(metin)
    assert len(p) > 1 and all(len(x) <= 3900 and x.count("<b>") == x.count("</b>") for x in p) and "\n".join(p) == metin
    assert all(len(x) <= 3900 for x in telegram.parcala("a\n<b>" + "y" * 9000 + "</b>\nb"))
    assert telegram.parcala("kısa") == ["kısa"]


def test_evreler():
    """Geçmiş sezonlarla uyum: tahılda sararma ≈ 165–185. gün, ikinci ürün mısırda tam örtü ≈ 40–50. gün."""
    s = su.evre_sureleri("bugday", dt.date(2025, 11, 15), {})
    assert 90 <= s[0] + s[1] <= 125 and 140 <= sum(s[:3]) <= 172, s
    s = su.evre_sureleri("misir", dt.date(2026, 6, 25), {})
    assert 36 <= s[0] + s[1] <= 50 and 78 <= sum(s[:3]) <= 100, s


def test_su():
    bugun = dt.date(2026, 7, 20)
    ekim = dt.date(2026, 7, 1)
    h = iklim(dt.date(2026, 3, 1), 149, bugun, et0=lambda t: 6.0)
    p = {"urun": "misir", "ekim": ekim.isoformat(), "sulama": "salma", "toprak": "tinli"}
    onceki_urun = [{"t": (dt.date(2026, 3, 1) + k * 5 * G).isoformat(), "ndvi": 0.9 if k < 13 else 0.15} for k in range(28)]
    kuru = su.bilanco(p, h, onceki_urun, [], bugun)
    nadas = su.bilanco(p, h, [{**o, "ndvi": 0.12} for o in onceki_urun], [], bugun)
    assert kuru["ekimde_bos"] > nadas["ekimde_bos"] > 0, (kuru["ekimde_bos"], nadas["ekimde_bos"])
    sulu = su.bilanco(p, h, onceki_urun, [{"t": "2026-06-29", "mm": 150}], bugun)
    assert sulu["ekimde_bos"] < kuru["ekimde_bos"]
    for b in (kuru, nadas, sulu):
        assert all(0 <= g["dr"] <= g["taw"] + 0.11 for g in b["gunler"])
    # kış ekiminde ekim öncesi hesaba katılmaz
    p = {"urun": "bugday", "ekim": "2026-11-20", "sulama": "salma"}
    b1 = su.bilanco(p, iklim(dt.date(2026, 11, 20), 40, dt.date(2026, 12, 22)), [], [], dt.date(2026, 12, 22))
    b2 = su.bilanco(p, iklim(dt.date(2026, 10, 1), 90, dt.date(2026, 12, 22)), [], [], dt.date(2026, 12, 22))
    assert b1["eksik_mm"] == b2["eksik_mm"] and b1["ekimde_bos"] is None


def test_hasat_ve_sararma():
    """Mayıs sonunda sararan tahılda hastalık/susuzluk alarmı, biçilen tarlada NDVI alarmı verilmez."""
    ekim, bugun = dt.date(2025, 11, 15), dt.date(2026, 5, 22)
    h = iklim(ekim, 196, bugun, et0=lambda t: 3.0, yagis=lambda t: 5.0)
    p = {"urun": "arpa", "ekim": ekim.isoformat(), "sulama": "damla", "toprak": "killi"}

    def goz(son):
        return [{"t": t, "ndvi": n, "ndmi": n / 3, "ndre": n / 2} for t, n in (("2026-05-05", 0.9), ("2026-05-12", 0.78), ("2026-05-20", son))]
    for son, anahtar in ((0.6, None), (0.2, "hasat_sor")):
        b = su.bilanco(p, h, goz(son), [], bugun)
        assert b["evre"] == "gec", b["evre"]
        _, u = yorum.uret(p, b, goz(son), [], bugun)
        ad = {x["anahtar"].split(":")[0] for x in u}
        assert not ad & {"ndvi", "ndmi", "klorofil"} and (anahtar is None or anahtar in ad), ad


def test_gubre_yagis():
    """İki günlük toplam olasılık yeterliyse uygula; verilmiş öneri %40'a kadar korunur."""
    bugun, ekim = dt.date(2026, 12, 23), dt.date(2026, 11, 20)
    p = {"urun": "bugday", "ekim": ekim.isoformat(), "sulama": "salma", "toprak": "tinli"}

    def karar(ol, imza=""):
        h = iklim(ekim, 41, bugun)
        for t in h:
            if t > bugun.isoformat():
                h[t]["olas"] = {"p6": 0, "p10": 0, "med": 0, "p6_2": 0, "p10_2": 0, "med_2": 0}
        h["2026-12-24"]["olas"].update(p10_2=0.45, p6_2=0.6, med_2=6)  # 24'ü kuru, yağış 25'inde başlıyor
        h["2026-12-25"]["olas"].update(p6=0.6, med=6, p10=0.3, p10_2=ol, p6_2=ol, med_2=11)
        return gubre.hesapla({"ad": "T"}, p, h, [], None, [], [], 100, bugun, 9, (), imza)["bu_hafta"]
    assert karar(0.55)["karar"] == "uygula" and karar(0.55)["gun"] == "2026-12-24"
    assert karar(0.45)["karar"] == "bekle"
    assert karar(0.45, "uygula|2026-12-24|ure:13.0").get("gun") == "2026-12-24"
    assert karar(0.35, "uygula|2026-12-24|ure:13.0")["karar"] == "bekle"
    # yağış bugün başlıyor: geç kalındığı söylenir, "olası değil" denmez
    h = iklim(ekim, 41, bugun)
    for t in h:
        if t >= bugun.isoformat():
            h[t]["olas"] = {"p6": 0, "p10": 0, "med": 0, "p6_2": 0, "p10_2": 0, "med_2": 0}
    h[bugun.isoformat()]["olas"].update(p6=0.9, med=12, p10=0.9, p10_2=0.92, p6_2=0.95, med_2=16)
    b = gubre.hesapla({"ad": "T"}, p, h, [], None, [], [], 100, bugun, 12)["bu_hafta"]
    assert b["karar"] == "bekle" and "zaman kalmadı" in b["neden"] and "%92" not in b["neden"], b["neden"]


def test_silaj():
    """Silajlık buğday: biçim takvimi, son sulamadan sonra sulama uyarısı yok, haberler sırayla; daneliği etkilemez."""
    ekim = dt.date(2026, 11, 20)
    p = {"urun": "bugday", "ekim": ekim.isoformat(), "sulama": "salma", "toprak": "tinli", "amac": "silaj"}
    dane = {**p, "amac": "dane"}
    s = su.silaj_takvimi(p, {})
    assert dt.date(2027, 4, 25) <= s["bas"] <= dt.date(2027, 5, 5) and su.silaj_takvimi(dane, {}) is None
    assert su.silaj_takvimi({**p, "ekim": "2026-12-20"}, {})["bas"] == dt.date(2027, 5, 5)
    assert su.silaj_takvimi({"urun": "arpa", "ekim": "2026-12-09"}, {}) is None  # arpa varsayılanı dane
    gorulen = []
    for k in range(-25, 40):
        b = s["bas"] + k * G
        n = 0.9 if k < 8 else 0.6
        goz = [{"t": (b - d * G).isoformat(), "ndvi": 0.9 if d else n, "ndmi": 0.3, "ndre": 0.4} for d in (20, 10, 0)]
        h = iklim(ekim, (b - ekim).days + 8, b, et0=lambda t: 5.0, yagis=lambda t: 0.0)
        r = su.bilanco(p, h, goz, [], b)
        if r["durum"] == "sezon_disi":
            assert k > 14 + 20
            continue
        _, u = yorum.uret(p, r, goz, [], b)
        ad = [x["anahtar"] for x in u]
        assert (r["durum"] == "acil") == (k <= -10), (k, r["durum"])
        assert r["silaj"]["kes"] == (k > -10) and (k <= -10 or not any(x.startswith("su:") for x in ad))
        gorulen += [x.split(":")[0] for x in ad if x.startswith("silaj") and x.split(":")[0] not in gorulen]
        d = su.bilanco(dane, h, goz, [], b)
        assert d["durum"] == "acil" and d["silaj"] is None
    assert gorulen == ["silaj_su", "silaj_bic", "silaj_gec"], gorulen


def test_yaprak():
    """Örnek zamanı, bildirimlerin bir kez gitmesi, sonucun sapa kalkma dozuna etkisi."""
    ekim = dt.date(2026, 11, 20)
    def calis(bugun, kayit=(), urun="bugday", amac="silaj", gubreler=()):
        p = {"urun": urun, "ekim": ekim.isoformat(), "sulama": "salma", "toprak": "tinli", "amac": amac}
        g = gubre.hesapla({"ad": "T", "id": "a"}, p, iklim(ekim, (bugun - ekim).days + 8, bugun), [], None, list(gubreler), [], 100, bugun, 9, (), "", list(kayit))
        return p, g, yaprak.durum("a", p, g["evreler"], g["adimlar"], list(kayit), bugun)[0]
    ilk = [{"alan": "a", "t": "2026-12-24", "urun": "ure", "kg": 13}]
    _, g, y = calis(dt.date(2027, 1, 5), gubreler=ilk)
    z = dt.date.fromisoformat(next(e["t"] for e in g["evreler"] if e["k"] == "z30"))
    gd, gorulen = {}, []
    for k in range(-30, 30):  # günlük çalıştır: her haber bir kez
        b = z + k * G
        kay = [{"alan": "a", "t": z.isoformat(), "donem": "sapa", "secim": "alindi"}] if k >= 0 else []
        _, _, y = calis(b, kay, gubreler=ilk)
        for m, kl, an in yaprak.bildirim([("a", "Tarla & 1", ekim.isoformat(), [y])], gd, b, lambda s: s.replace("&", "&amp;")):
            gorulen.append((an[0].split("|")[-1], k)); gd.update({x: b.isoformat() for x in an})
            assert "&amp;" in m and all(len(d["callback_data"]) <= 64 for s in (kl or {}).get("inline_keyboard", []) for d in s)
    assert [x for x, _ in gorulen] == ["hazirlik", "zaman", "sonuc"], gorulen
    def doz(n, gun=0, **k):
        r = [{"alan": "a", "t": (z + gun * G).isoformat(), "donem": "sapa", "deger": {"N": n, "P": 0.2, "S": 0.2}}]
        _, g, y = calis(z + max(gun, 0) * G + 3 * G, r, gubreler=ilk, **k)
        return next(a["n_plan"] for a in g["adimlar"] if a["ad"].startswith("Sapa")), y
    plan = 6.9
    assert abs(doz(3.0)[0] - plan) < 0.35 and doz(4.6)[0] < 0.5 * plan and plan < doz(2.5)[0] <= 1.31 * plan
    assert abs(doz(4.6, -20)[0] - plan) < 0.2 and "uzak" in doz(4.6, -20)[1]["yorum"][0]  # erken örnek doza çevrilmez
    y = doz(3.2)[1]
    assert {x["b"]: x["durum"] for x in y["degerler"]} == {"N": "sinirda", "P": "sinirda", "S": "yeterli"} and "fosfor" in " ".join(y["yorum"])
    assert doz(3.0, urun="arpa", amac="dane")[0] <= 0.75 * plan + 0.1  # danelik arpada artış yok
    # başka sezonun kaydı karışmaz
    assert yaprak.sezon_kayitlari([{"alan": "a", "t": "2026-03-01", "donem": "sapa", "deger": {"N": 5}}], "a", {"ekim": ekim.isoformat()}) == []


def test_karne():
    """Sezon ortasından hasada: iki tarla, sonradan girilen ton, yeni ekim ve ekim düzeltmesi."""
    ekim, hasat = dt.date(2026, 11, 20), dt.date(2027, 5, 10)
    h = iklim(ekim, 175, hasat, yagis=lambda t: 4.0 if t.day % 5 == 0 else 0.0, et0=lambda t: 2.0)

    def seri(tepe):
        return [((ekim + g * G).isoformat(), round(min(tepe, 0.1 + g * 0.012), 2)) for g in range(0, 171, 6)]
    kar, gubreler = {}, [{"alan": "a", "t": "2026-12-24", "urun": "ure", "kg": 13}]

    def calis(bugun, hasatlar, kapali, ekim_a=ekim):
        yeni = []
        for i, tepe in (("a", 0.95), ("b", 0.75)):
            e = ekim_a if i == "a" else ekim
            p = {"urun": "bugday", "ekim": e.isoformat(), "hasat": hasat.isoformat() if kapali else None, "sulama": "salma", "toprak": "tinli"}
            s = [x for x in seri(tepe) if x[0] <= bugun.isoformat()]
            b = su.bilanco(p, h, [{"t": t, "ndvi": v} for t, v in s], [], bugun)
            assert b["durum"] not in ("eksik", "sezon_disi"), b
            yeni.append(karne.hesapla(kar.get(f"{i}|{p['ekim']}"), {"id": i, "ad": i.upper()}, p, 100, b, gubreler,
                                      {"sezon": {"N": {"plan": 15}}} if not kapali else None, [], s,
                                      [{"anahtar": "klorofil:x"}] if i == "b" and not kapali else [], bugun))
        return karne.guncelle(kar, yeni, hasatlar)
    kar = calis(dt.date(2027, 2, 20), [], False, ekim + 3 * G)
    kar = calis(dt.date(2027, 3, 20), [], False)  # ekim tarihi düzeltildi: eski karne silinir
    assert len(kar) == 2 and not any(k["bitti"] for k in kar.values())
    a, b = f"a|{ekim}", f"b|{ekim}"
    assert kar[a]["gubre"]["N"] == 6 and kar[a]["gelisim"]["ort"] > kar[b]["gelisim"]["ort"] and "klorofil" in kar[b]["uyari"]
    kar = calis(hasat, [{"alan": "a", "t": hasat.isoformat(), "ekim": ekim.isoformat(), "urun": "bugday", "ton": 400}], True)
    assert kar[a]["bitti"] and kar[a]["verim"] == 4 and kar[a]["gubre"]["plan_N"] == 15 and "girilmedi" in kar[b]["yorum"][0]
    kay = [{"alan": "a", "t": hasat.isoformat(), "ekim": ekim.isoformat(), "ton": 400}, {"alan": "b", "t": hasat.isoformat(), "urun": "bugday", "ton": 300}]
    kar = karne.guncelle(kar, [], kay)
    assert kar[a]["kars"]["sira"] == 1 and kar[b]["kars"]["sira"] == 2 and kar[a]["su_verimi"]
    for k in kar.values():
        assert "None" not in karne.metin(k) and "ndvi" not in karne.sayfa(k)
    assert "ton/da" in karne.ozet(list(kar.values()))
    print(karne.metin(kar[a]) + "\n" + karne.metin(kar[b]))
    son = karne.hesapla(None, {"id": "a", "ad": "A"}, {"urun": "misir", "ekim": "2027-06-20"}, 100, None, [], None, [], [], [], dt.date(2027, 7, 1))
    kar = karne.guncelle(kar, [son], kay)
    assert len(kar) == 3 and kar[a]["verim"] == 4


if __name__ == "__main__":
    for ad, f in list(globals().items()):
        if ad.startswith("test_"):
            f()
            print("tamam:", ad)
    assert URUNLER
