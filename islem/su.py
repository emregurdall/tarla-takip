"""FAO-56 yöntemiyle günlük kök bölgesi su bilançosu.

Sonbahar/kış ekiminde toprağın dolu başladığı varsayılır. İlkbahar/yaz ekiminde (Nisan–Eylül) ise ekimden önceki
120 gün de hesaplanır: önceki ürünün kuruttuğu toprak dolu sayılmaz. Kökün henüz inmediği alt katmanın eksiği
ayrı tutulur ve kök derinleştikçe hesaba girer. Bitki dönemleri takvimden değil sıcaklık toplamından bulunur.
Her gün:
  eksik = dünkü eksik + bitkinin tükettiği su - etkili yağış - sulama
Eksik, kolay alınabilir suyu (RAW) geçince bitki strese girmeye başlar: sulama zamanı.
Bitki katsayısı (Kc) mümkünse uydu NDVI'sından, değilse ürün tablosundan gelir.
"""
import datetime as dt

from .gubre import _gdd, _iklim
from .ayarlar import EVRE_GDD, IZLE_GUN, SILAJ_BICIM, SILAJ_SON_SU, SILAJ_SURE, TOPRAK, URUNLER, VARSAYILAN_SULAMA_MM, VARSAYILAN_TOPRAK, YAKIN_GUN


def _tarih(s):
    return dt.date.fromisoformat(s)


def evre_sureleri(urun, ekim, hava):
    """Bitki dönemlerinin gün olarak uzunluğu [başlangıç, gelişme, orta, geç], sıcaklık toplamından.
    Ölçülmüş ve tahmin edilen günlerde gerçek sıcaklık, sonrasında bölgenin aylık ortalaması kullanılır."""
    esik, gunler, top = list(EVRE_GDD[urun]), [], 0.0
    for k in range(1, 331):
        t = ekim + dt.timedelta(days=k - 1)
        w = hava.get(t.isoformat()) or {}
        top += _gdd(urun, w["tmin"], w["tmax"]) if w.get("tmin") is not None and w.get("tmax") is not None else _iklim(urun, t.month)
        while esik and top >= esik[0]:
            gunler.append(k)
            esik.pop(0)
        if not esik:
            break
    if len(gunler) < 4:
        return URUNLER[urun]["evre"]
    return [gunler[0]] + [max(1, b - a) for a, b in zip(gunler, gunler[1:])]


def ekim_oncesi_eksik(hava, seri, sul, ekim, taw_m, zmax):
    """İlkbahar/yaz ekiminde: ekim günü 0–zmax katmanının boş oranı (0–0,85). Önceki 120 gün için hava, uydu NDVI'sı
    ve sulama kayıtlarıyla hesaplanır; dolu başladığı varsayılır (kış yağışlarından sonra)."""
    if not 4 <= ekim.month <= 9:
        return 0.0
    taw, dr, yuzey, n_gun = taw_m * zmax, 0.0, 0.0, 0
    for t, w in hava.items():
        g = _tarih(t)
        if not ekim - dt.timedelta(days=120) <= g < ekim:
            continue
        n_gun += 1
        n = ndvi_gunluk(seri, g)
        giren = (0.8 * w["p"] if w["p"] >= 3 else 0.0) + sul.get(t, 0.0)
        yuzey = max(0.0, yuzey - giren)
        if n is not None and n >= 0.3:  # yeşil bitki: kökleriyle su çeker
            raw = 0.55 * taw
            et = min(1.25 * n + 0.1, 1.2) * w["et0"] * (1.0 if dr <= raw else max(0.0, (taw - dr) / (taw - raw)))
        else:  # çıplak toprak ya da anız: yalnızca üst katman kurur (en çok 25 mm)
            et = min(0.3 * w["et0"], 25.0 - yuzey)
            yuzey += et
        dr = min(max(dr - giren + et, 0.0), taw)
    return min(dr / taw, 0.85) if n_gun >= 60 else 0.0


def silaj_takvimi(ozellik, hava):
    """Silaj için ekilmiş tahılda tahmini biçim penceresi ve son sulama günü; değilse None."""
    urun = ozellik.get("urun")
    if urun not in SILAJ_BICIM or not ozellik.get("ekim") or (ozellik.get("amac") or ("dane" if urun == "arpa" else "silaj")) != "silaj":
        return None
    esik, erken, gec = SILAJ_BICIM[urun]
    ekim, top = _tarih(ozellik["ekim"]), 0.0
    if 3 <= ekim.month <= 8:  # ilkbahar/yaz ekimi: bu takvim geçmez
        return None
    yil = ekim.year + (1 if ekim.month >= 9 else 0)
    t = ekim
    while top < esik and t < dt.date(yil, *gec):
        w = hava.get(t.isoformat()) or {}
        top += _gdd(urun, w["tmin"], w["tmax"]) if w.get("tmin") is not None and w.get("tmax") is not None else _iklim(urun, t.month)
        t += dt.timedelta(days=1)
    bas = max(t, dt.date(yil, *erken))
    return {"bas": bas, "son": bas + dt.timedelta(days=SILAJ_SURE), "son_sulama": bas - dt.timedelta(days=SILAJ_SON_SU)}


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
    u = {**u, "evre": evre_sureleri(ozellik["urun"], ekim, hava)}
    sezon = sum(u["evre"])
    silaj = silaj_takvimi(ozellik, hava)
    hasat = _tarih(ozellik["hasat"]) if ozellik.get("hasat") else None
    if hasat is None or hasat <= ekim:  # eski sezonun hasadı: yeni ekimde dikkate alma
        hasat = ekim + dt.timedelta(days=sezon + 25)
        if silaj:  # yeşilken biçilir: olgunlaşma sonuna kadar takip edilmez
            hasat = min(hasat, silaj["son"] + dt.timedelta(days=21))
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

    zmax = u["kok"][1]
    bos = ekim_oncesi_eksik(hava, seri, sul, ekim, taw_m, zmax)
    zr_once = kok(0, u)
    dr, alt, gunler, son_ndvi_kc = bos * taw_m * zr_once, bos * taw_m * (zmax - zr_once), [], None  # alt: kökün altındaki eksik
    for t, w in hava.items():
        g = _tarih(t)
        if g < ekim or g > hasat:
            continue
        gun = (g - ekim).days
        kc, evre = kc_tablo(gun, u)
        kaynak = "tablo"
        n = ndvi_gunluk(seri, g) if g <= bugun else None
        if evre != "baslangic" or (n or 0) >= 0.3 or (g > bugun and son_ndvi_kc is not None):
            if n is not None:
                kc = min(max(1.25 * n + 0.1, 0.3), u["kc"][1] + 0.05)
                kaynak = "uydu"
                son_ndvi_kc = kc
            elif g > bugun and son_ndvi_kc is not None:
                kc, kaynak = son_ndvi_kc, "uydu"
        zr = kok(gun, u)
        if zr > zr_once and zmax > zr_once:  # kök derinleşti: yeni katman kendi eksiğiyle katılır
            pay = alt * (zr - zr_once) / (zmax - zr_once)
            dr, alt, zr_once = dr + pay, alt - pay, zr
        taw = taw_m * zr
        etc = kc * w["et0"]
        p = min(max(u["p"] + 0.04 * (5 - etc), 0.1), 0.8)
        raw = p * taw
        yagis = w["p"]
        etkili = 0.0 if yagis < 3 else 0.8 * yagis
        i = sul.get(t, 0.0) if not w["tahmin"] else 0.0
        ks = 1.0 if dr <= raw else max(0.0, (taw - dr) / max(0.1, taw - raw))
        eta = ks * etc
        dr = dr - etkili - i + eta
        if dr < 0:  # kök bölgesinden artan su alt katmanı doldurur
            alt, dr = max(0.0, alt + dr), 0.0
        dr = min(dr, taw)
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
    kes = False
    if silaj:  # biçime az kala sulanmaz: tarla makineye kurumalı, bitki yatmamalı
        kes = bugun > silaj["son_sulama"]
        if kes or (gun_kaldi is not None and bugun + dt.timedelta(days=gun_kaldi) > silaj["son_sulama"]):
            durum, gun_kaldi = "iyi", None
    sezon_sulama = [s for s in sulamalar if ekim.isoformat() <= s["t"] <= bugun.isoformat()]
    return {
        "durum": durum,
        "gun_kaldi": gun_kaldi,
        "eksik_mm": son["dr"],
        "raw": son["raw"],
        "taw": son["taw"],
        "silaj": {**{k: v.isoformat() for k, v in silaj.items()}, "kes": kes} if silaj else None,
        "doluluk": round(100 * (1 - son["dr"] / son["taw"])) if son["taw"] else None,
        "evre": son["evre"],
        "evre_gun": u["evre"],
        "ekimde_bos": round(100 * bos) if bos else None,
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
        "gunler_tum": gunler,  # sezon karnesi için; dosyaya yazılmaz
    }
