"""FAO-56 yöntemiyle günlük kök bölgesi su bilançosu.

Ekim günü toprağın tarla kapasitesinde (dolu) olduğu varsayılır. Her gün:
  eksik = dünkü eksik + bitkinin tükettiği su - etkili yağış - sulama
Eksik, kolay alınabilir suyu (RAW) geçince bitki strese girmeye başlar: sulama zamanı.
Bitki katsayısı (Kc) mümkünse uydu NDVI'sından, değilse ürün tablosundan gelir.
"""
import datetime as dt

from .ayarlar import IZLE_GUN, TOPRAK, URUNLER, VARSAYILAN_SULAMA_MM, VARSAYILAN_TOPRAK, YAKIN_GUN


def _tarih(s):
    return dt.date.fromisoformat(s)


def kc_tablo(gun, u):
    l1, l2, l3, l4 = u["evre"]
    ini, mid, son = u["kc"]
    if gun < l1:
        return ini, "baslangic"
    if gun < l1 + l2:
        return ini + (mid - ini) * (gun - l1) / l2, "gelisme"
    if gun < l1 + l2 + l3:
        return mid, "orta"
    return mid + (son - mid) * min(1.0, (gun - l1 - l2 - l3) / l4), "gec"


def kok(gun, u):
    zmin, zmax = u["kok"]
    l1, l2 = u["evre"][:2]
    if gun <= l1:
        return zmin
    return zmin + (zmax - zmin) * min(1.0, (gun - l1) / l2)


def ndvi_gunluk(seri, gun, pencere=20):
    """Temiz gözlemler arasında doğrusal ara değer; yakında gözlem yoksa None."""
    once = [o for o in seri if o[0] <= gun]
    sonra = [o for o in seri if o[0] > gun]
    a = once[-1] if once else None
    b = sonra[0] if sonra else None
    if a and b and (b[0] - a[0]).days <= 2 * pencere:
        f = (gun - a[0]).days / max(1, (b[0] - a[0]).days)
        return a[1] + (b[1] - a[1]) * f
    if a and (gun - a[0]).days <= pencere // 2 + 5:
        return a[1]
    if b and (b[0] - gun).days <= pencere // 2:
        return b[1]
    return None


def bilanco(ozellik, hava, gozlemler, sulamalar, bugun, kuru_gunler=()):
    """ozellik: tarla bilgileri; hava: {tarih: {et0,p,tahmin}}; gozlemler: uydu kayıtları;
    sulamalar: [{"t": "YYYY-MM-DD", "mm": sayı}]; kuru_gunler: senin "toprak kuru" dediğin günler
    (o günün sonunda kök bölgesi en az stres sınırına kadar boşalmış sayılır)."""
    u = URUNLER.get(ozellik.get("urun") or "")
    if not u or not ozellik.get("ekim"):
        return {"durum": "eksik"}
    ekim = _tarih(ozellik["ekim"])
    sezon = sum(u["evre"])
    hasat = _tarih(ozellik["hasat"]) if ozellik.get("hasat") else None
    if hasat is None or hasat <= ekim:  # eski sezonun hasadı: yeni ekimde dikkate alma
        hasat = ekim + dt.timedelta(days=sezon + 10)
    if bugun < ekim:
        return {"durum": "sezon_disi", "neden": "ekilmedi"}
    if bugun > hasat:
        return {"durum": "sezon_disi", "neden": "hasat"}

    taw_m = TOPRAK.get(ozellik.get("toprak") or VARSAYILAN_TOPRAK, TOPRAK[VARSAYILAN_TOPRAK])["su"]
    try:  # toprak analizinden girilmiş değer varsa o geçerli
        if ozellik.get("su_tutma"):
            taw_m = min(max(float(ozellik["su_tutma"]), 30.0), 300.0)
    except (TypeError, ValueError):
        pass
    try:  # toprak gözlemlerinden öğrenilen düzeltme (0,7–1)
        taw_m *= min(max(float(ozellik.get("su_tutma_carpan") or 1.0), 0.7), 1.0)
    except (TypeError, ValueError):
        pass
    kuru_gunler = set(kuru_gunler)
    vars_mm = VARSAYILAN_SULAMA_MM.get(ozellik.get("sulama"), 50)
    sul = {}
    for s in sulamalar:
        try:
            mm = float(s.get("mm") or vars_mm)
        except (TypeError, ValueError):
            mm = vars_mm
        sul[s["t"]] = sul.get(s["t"], 0) + mm
    seri = [(_tarih(o["t"]), o["ndvi"]) for o in gozlemler if o.get("ndvi") is not None]
    seri.sort()

    dr, gunler, son_ndvi_kc = 0.0, [], None
    for t, w in hava.items():
        g = _tarih(t)
        if g < ekim or g > hasat:
            continue
        gun = (g - ekim).days
        kc, evre = kc_tablo(gun, u)
        kaynak = "tablo"
        if evre != "baslangic":
            n = ndvi_gunluk(seri, g) if g <= bugun else None
            if n is not None:
                kc = min(max(1.25 * n + 0.1, 0.3), u["kc"][1] + 0.05)
                kaynak = "uydu"
                son_ndvi_kc = kc
            elif g > bugun and son_ndvi_kc is not None:
                kc, kaynak = son_ndvi_kc, "uydu"
        zr = kok(gun, u)
        taw = taw_m * zr
        etc = kc * w["et0"]
        p = min(max(u["p"] + 0.04 * (5 - etc), 0.1), 0.8)
        raw = p * taw
        yagis = w["p"]
        etkili = 0.0 if yagis < 3 else 0.8 * yagis
        i = sul.get(t, 0.0) if not w["tahmin"] else 0.0
        ks = 1.0 if dr <= raw else max(0.0, (taw - dr) / max(0.1, taw - raw))
        eta = ks * etc
        dr = min(max(dr - etkili - i + eta, 0.0), taw)
        if t in kuru_gunler and not w["tahmin"]:
            dr = max(dr, raw)
        gunler.append({"t": t, "dr": round(dr, 1), "raw": round(raw, 1), "taw": round(taw, 1),
                       "et": round(eta, 2), "et0": w["et0"], "p": yagis, "i": round(i, 1),
                       "kc": round(kc, 2), "kc_k": kaynak, "evre": evre, "tahmin": w["tahmin"],
                       "tmin": w.get("tmin"), "tmax": w.get("tmax"), "gun": gun,
                       **({"pm": w["p_model"], "pu": w["p_uydu"]} if w.get("p_uydu") is not None else {}),
                       **({"olas": w["olas"]} if w.get("olas") else {})})

    bugunku = [d for d in gunler if not d["tahmin"]]
    if not bugunku:
        return {"durum": "eksik", "neden": "hava"}
    son = bugunku[-1]
    gelecek = [d for d in gunler if d["tahmin"]]
    gun_kaldi = None
    if son["dr"] >= son["raw"]:
        gun_kaldi = 0
    else:
        for k, d in enumerate(gelecek, 1):
            if d["dr"] >= d["raw"]:
                gun_kaldi = k
                break
    if gun_kaldi == 0:
        durum = "acil"
    elif gun_kaldi is not None and gun_kaldi <= YAKIN_GUN:
        durum = "yakin"
    elif gun_kaldi is not None and gun_kaldi <= IZLE_GUN:
        durum = "izle"
    else:
        durum = "iyi"
    sezon_sulama = [s for s in sulamalar if ekim.isoformat() <= s["t"] <= bugun.isoformat()]
    return {
        "durum": durum,
        "gun_kaldi": gun_kaldi,
        "eksik_mm": son["dr"],
        "raw": son["raw"],
        "taw": son["taw"],
        "doluluk": round(100 * (1 - son["dr"] / son["taw"])) if son["taw"] else None,
        "evre": son["evre"],
        "gun": (bugun - ekim).days,
        "kc": son["kc"],
        "kc_k": son["kc_k"],
        "sulama_sayisi": len(sezon_sulama),
        "son_sulama": max((s["t"] for s in sezon_sulama), default=None),
        "et_7": round(sum(d["et"] for d in bugunku[-7:]), 1),
        "yagis_7": round(sum(d["p"] for d in bugunku[-7:]), 1),
        "tahmin_yagis": round(sum(d["p"] for d in gelecek), 1),
        "sicaklik": [{"t": d["t"], "tmin": d["tmin"], "tmax": d["tmax"], "evre": d["evre"], "gun": d["gun"]}
                     for d in ([son] + gelecek[:4]) if d.get("tmin") is not None],
        "gunler": gunler[-120:],
    }
