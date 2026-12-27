"""Tarla için Türkçe yorum cümleleri ve bildirim uyarıları üretir."""
import datetime as dt
import statistics

from .ayarlar import (DON_MISIR, DON_TAHIL_ERKEN, DON_TAHIL_HASSAS, GERIDE, GERILEME_HA, GERILEME_ORAN,
                      KLOROFIL_DUSUS, NDMI_DUSUS, NDMI_MIN_NDVI, NDVI_DUSUS, SICAK_MISIR, SICAK_MISIR_CICEK, SICAK_TAHIL_DOLUM,
                      SU_BIRIKINTISI, URUNLER, ZAYIF_ORAN)

EVRE_ADI = {"baslangic": "çıkış / başlangıç", "gelisme": "gelişme", "orta": "tam gelişme (en çok su istediği dönem)",
            "gec": "olgunlaşma"}


def _gun(a, b):
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days


def _tr(t):
    y, a, g = t.split("-")
    return f"{g}.{a}.{y}"


def _ortu(n):
    if n < 0.2:
        return "bitki örtüsü yok denecek kadar az (toprak çıplak ya da bitki yeni çıkıyor)"
    if n < 0.4:
        return "bitki örtüsü seyrek"
    if n < 0.6:
        return "bitki örtüsü orta yoğunlukta"
    if n < 0.8:
        return "bitki örtüsü iyi gelişmiş"
    return "bitki örtüsü çok yoğun ve canlı"


def uret(ozellik, su, gozlemler, kardesler, bugun, diger_dre=()):
    """Döner: (yorum cümleleri listesi, uyarı listesi)

    kardesler: aynı ürün ve yakın ekim tarihli diğer tarlaların son NDVI değerleri
    """
    yorum, uyari = [], []
    bugun_s = bugun.isoformat()
    temiz = [o for o in gozlemler if o.get("ndvi") is not None]
    sezonda = su.get("durum") not in ("sezon_disi", "eksik", None)
    evre = su.get("evre")
    sulama = ozellik.get("sulama")

    if not ozellik.get("urun") or not ozellik.get("ekim"):
        yorum.append("Ürün ve ekim tarihini girersen su takibi ve sulama uyarısı da başlar.")
        yesil = [o for o in temiz if _gun(o["t"], bugun_s) <= 45]
        bos = ozellik.get("bos")  # "tarla boş" dediğin gün; 6 ay geçerli
        if bos and _gun(bos, bugun_s) <= 180:
            if yesil and yesil[-1]["ndvi"] >= 0.3:
                yorum.append(f"Tarla boş ({bos[8:10]}.{bos[5:7]}.{bos[:4]} tarihinde bildirdin); uydudaki yeşillik yabancı ot (NDVI {yesil[-1]['ndvi']:.2f}).")
        elif yesil and yesil[-1]["ndvi"] >= 0.4 and yesil[-1]["ndvi"] - min(o["ndvi"] for o in yesil) >= 0.15:
            uyari.append({"anahtar": "ekim_sor", "seviye": "bilgi", "tekrar": 45,
                          "metin": f"Tarla yeşeriyor (NDVI {yesil[-1]['ndvi']:.2f}) ama ürün ve ekim tarihi girilmemiş. Ekiliyse sitede "
                                   "tarla bilgilerine gir; su, gübre ve hastalık takibi o zaman başlar. Boşsa bota tarla adı ve \"boş\" yaz; bir daha sormam."})
    elif su.get("durum") == "sezon_disi":
        yorum.append("Ekim tarihi henüz gelmedi." if su.get("neden") == "ekilmedi"
                     else "Sezon bitmiş görünüyor (hasat). Yeni ekimde ürün ve ekim tarihini güncelle.")

    if not temiz:
        yorum.append("Henüz bulutsuz bir uydu görüntüsü yok. Kışın birkaç hafta sürebilir.")
    else:
        son = temiz[-1]
        once = [o for o in temiz[:-1] if 0 < _gun(o["t"], son["t"]) <= 30]
        kac = _gun(son["t"], bugun_s)
        yorum.append(f"Son bulutsuz görüntü {kac} gün önce ({_tr(son['t'])}): NDVI {son['ndvi']:.2f}, {_ortu(son['ndvi'])}."
                     if kac > 0 else f"Bugünkü bulutsuz görüntü: NDVI {son['ndvi']:.2f}, {_ortu(son['ndvi'])}.")
        if sezonda and evre == "orta" and son["ndvi"] < 0.6:
            yorum.append("Bu gelişme dönemi için NDVI beklenenden düşük.")
        if once:
            o = once[-1]
            fark = son["ndvi"] - o["ndvi"]
            g = _gun(o["t"], son["t"])
            # Dolu örtüden çıplağa ani düşüş: büyük olasılıkla biçildi, hastalık alarmı verme
            tepe = max(x["ndvi"] for x in once)
            bicildi = sezonda and evre in ("orta", "gec") and tepe >= 0.6 and son["ndvi"] < 0.35 and tepe - son["ndvi"] >= 0.35
            if bicildi and kac <= 20:
                yorum.append("Yeşillik kısa sürede kayboldu: tarla biçilmiş ya da tamamen olgunlaşmış görünüyor. Hasat ettiysen kaydet.")
                uyari.append({"anahtar": f"hasat_sor:{ozellik.get('ekim')}", "seviye": "bilgi",
                              "metin": f"Tarla biçilmiş ya da olgunlaşmış görünüyor (NDVI {tepe:.2f} → {son['ndvi']:.2f}). Hasat ettiysen 🌾 Hasat kaydet "
                                       "düğmesine bas; su ve gübre takibi durur."})
            if abs(fark) < 0.03:
                yorum.append(f"Son {g} günde NDVI hemen hemen aynı kaldı.")
            elif fark > 0:
                yorum.append(f"Son {g} günde NDVI {fark:.2f} arttı; bitki büyüyor.")
            else:
                neden = " Olgunlaşmaya bağlı düşüş normaldir." if evre == "gec" else ""
                yorum.append(f"Son {g} günde NDVI {abs(fark):.2f} azaldı.{neden}")
                if sezonda and evre in ("gelisme", "orta") and -fark >= NDVI_DUSUS and kac <= 10 and not bicildi:
                    uyari.append({"anahtar": f"ndvi:{son['t']}", "seviye": "saglik",
                                  "metin": f"NDVI {g} günde {o['ndvi']:.2f} → {son['ndvi']:.2f} düştü."})
            dn = son["ndmi"] - o["ndmi"]
            if sezonda and evre in ("gelisme", "orta") and -dn >= NDMI_DUSUS and abs(fark) < NDVI_DUSUS and kac <= 10 \
                    and son["ndvi"] >= NDMI_MIN_NDVI:
                yorum.append("Yeşillik henüz yerinde ama yaprak nemi (NDMI) düşüyor; bu, su stresinin erken işareti olabilir.")
                uyari.append({"anahtar": f"ndmi:{son['t']}", "seviye": "saglik",
                              "metin": f"Yaprak nemi (NDMI) {o['ndmi']:.2f} → {son['ndmi']:.2f} düştü; erken su stresi işareti olabilir."})
            if (o.get("ndre") is not None and son.get("ndre") is not None and sezonda
                    and evre in ("gelisme", "orta") and kac <= 10):
                dre = son["ndre"] - o["ndre"]
                genel = (len(diger_dre) >= 2 and sorted(diger_dre)[len(diger_dre) // 2] <= -0.7 * KLOROFIL_DUSUS)
                if -dre >= KLOROFIL_DUSUS and fark > -0.04 and genel:
                    yorum.append(f"Klorofil göstergesi (NDRE) {o['ndre']:.2f} → {son['ndre']:.2f} düştü, ama aynı gün diğer tarlalarda da "
                                 "benzer düşüş var; büyük olasılıkla ışık ya da hava (pus, nem) etkisi. Bir sonraki görüntüde tekrar bakılacak.")
                elif -dre >= KLOROFIL_DUSUS and fark > -0.04:
                    yorum.append(f"Yeşil örtü yerinde ama klorofil göstergesi (NDRE) {o['ndre']:.2f} → {son['ndre']:.2f} düştü: "
                                 "yapraklarda sararma başlıyor olabilir. Azot eksikliği, pas gibi yaprak hastalıkları "
                                 "ya da kök sorunu olabilir; yaprakları yakından kontrol et.")
                    uyari.append({"anahtar": f"klorofil:{son['t']}", "seviye": "saglik",
                                  "metin": f"Klorofil (NDRE) {g} günde {o['ndre']:.2f} → {son['ndre']:.2f} düştü; yapraklarda sararma başlıyor olabilir (azot, hastalık?)."})
        kd = son.get("klorofil_dus") or 0
        if (kd >= GERILEME_ORAN and (son.get("klorofil_ha") or 0) >= GERILEME_HA and sezonda
                and evre in ("gelisme", "orta") and kac <= 10):
            dekar = round(son["klorofil_ha"] * 10)
            yer = son.get("klorofil_yon")
            yer_s = "dağınık lekeler halinde" if yer == "dağınık" else f"{yer} tarafında" if yer else ""
            yorum.append(f"Tarlanın yaklaşık {dekar} dekarlık bir kısmında ({yer_s}) yeşillik yerinde ama klorofil (NDRE) geri kalanına "
                         "göre belirgin düştü: o bölgede sararma başlıyor olabilir. Azot eksikliği (özellikle su birikintisi ya da "
                         "yıkanma olan yerlerde), pas gibi yaprak hastalığı ya da zararlı olabilir; haritada Klorofil katmanına bak "
                         "ve yerinde yaprakları kontrol et.")
            uyari.append({"anahtar": f"klorofil_bolge:{son['t']}", "seviye": "saglik",
                          "metin": f"Klorofil düşüşü: yaklaşık {dekar} dekarlık kısımda ({yer_s}) yeşillik yerinde ama yapraklar "
                                   "sararıyor olabilir. Klorofil katmanına bak, yerinde kontrol et."})
        if sezonda and son["ndvi"] > 0.4 and son["ndmi"] < 0.0 and evre in ("gelisme", "orta"):
            yorum.append(f"Yaprak nemi (NDMI {son['ndmi']:.2f}) düşük.")

        zo = son.get("zayif") or 0
        if zo >= 0.05:
            yer = son.get("yon")
            yer_s = "dağınık halde" if yer == "dağınık" else f"daha çok {yer} tarafında" if yer else ""
            yorum.append(f"Tarlanın yaklaşık %{round(zo * 100)} kadarı geri kalanından belirgin şekilde zayıf, {yer_s}.")
            if sulama == "damla":
                yorum.append("Zayıf kısım haritada şerit şeklindeyse o damla hatlarında tıkanma, kaçak veya basınç düşüklüğü olabilir.")
            elif sulama == "salma":
                yorum.append("Salmada bu genelde suyun geç ulaştığı ya da göllendiği kısımlardır; tesviye ve tava uzunluğuna bak.")
            onceki_zo = (once[-1].get("zayif") or 0) if once else 0
            yeni_ya_da_buyuyen = onceki_zo < ZAYIF_ORAN or zo - onceki_zo >= 0.08
            if zo >= ZAYIF_ORAN and yeni_ya_da_buyuyen and sezonda and evre != "baslangic" and _gun(son["t"], bugun_s) <= 10:
                uyari.append({"anahtar": f"zayif:{son['t']}", "seviye": "saglik",
                              "metin": f"Tarlanın %{round(zo * 100)} kadarı zayıf ({yer or 'yer belirsiz'}). Haritadan bak."})

        gr = son.get("gerileme") or 0
        if son.get("fark") and gr >= GERILEME_ORAN and (son.get("gerileme_ha") or 0) >= GERILEME_HA and evre != "gec" and kac <= 20:
            dekar = round(son["gerileme_ha"] * 10)
            yer = son.get("gerileme_yon")
            yer_s = "dağınık lekeler halinde" if yer == "dağınık" else f"{yer} tarafında" if yer else ""
            gg = _gun(son["fark_t"], son["t"])
            yorum.append(f"Son {gg} günde tarlanın yaklaşık {dekar} dekarlık bir kısmı ({yer_s}) geri kalanına göre belirgin geriledi. "
                         "Hastalık, zararlı, dolu, yatma, su birikmesi ya da hayvan/makine hasarı olabilir; "
                         "haritada Değişim katmanına bak ve yerinde kontrol et.")
            if sezonda and kac <= 10:
                uyari.append({"anahtar": f"gerileme:{son['t']}", "seviye": "saglik",
                              "metin": f"Son {gg} günde yaklaşık {dekar} dekarlık bir kısım ({yer_s}) belirgin geriledi. Yerinde kontrol et."})

        if kardesler and sezonda and evre != "baslangic":
            ort = statistics.median(kardesler)
            if son["ndvi"] < ort - 0.1:
                yorum.append(f"Aynı dönemde ekilen aynı ürünlü tarlaların, ekimden sonraki aynı günde NDVI değeri {ort:.2f}; bu tarla ({son['ndvi']:.2f}) onlardan geride.")
            if son["ndvi"] < ort - GERIDE and kac <= 10:
                uyari.append({"anahtar": "geride", "seviye": "saglik", "tekrar": 14,
                              "metin": f"Aynı dönemde ekilen tarlaların gerisinde: NDVI {son['ndvi']:.2f}, diğerleri ekimden sonraki aynı günde {ort:.2f}."})

    sb = [o for o in gozlemler if o.get("su_birikintisi")]
    if sb and _gun(sb[-1]["t"], bugun_s) <= 7 and not any(
            o["t"] > sb[-1]["t"] and o.get("ndvi") is not None and not o.get("su_birikintisi") for o in gozlemler):
        yuzde = round(sb[-1]["su_birikintisi"] * 100)
        yorum.append(f"{_tr(sb[-1]['t'])} görüntüsünde tarlanın yaklaşık %{yuzde} kadarında su birikintisi var (haritada mavi). "
                     "Birkaç günden uzun kalırsa kökler havasız kalır; drenaja bak.")
        uyari.append({"anahtar": f"su_birikintisi:{sb[-1]['t']}", "seviye": "saglik",
                      "metin": f"Tarlanın %{yuzde} kadarında su birikintisi görünüyor ({_tr(sb[-1]['t'])})."})

    if sezonda:
        u = URUNLER[ozellik["urun"]]
        yorum.append(f"{u['ad']} ekimden bu yana {su['gun']}. günde, {EVRE_ADI.get(evre, evre)} döneminde.")
        if su.get("ekimde_bos") and su["gun"] <= 45:
            yorum.append(f"Hesaba göre toprak ekim günü %{su['ekimde_bos']} boştu (önceki ürünün çektiği su, yağış ve kayıtlı sulamalarla). "
                         "Ekim öncesi tav suyu verdiysen onu da kaydet.")
        d = su["durum"]
        sj = su.get("silaj")
        if sj:
            yr, uy = _silaj(ozellik, sj, temiz, bugun)
            yorum += yr
            uyari += uy
        if sj and sj["kes"]:
            yorum.append("Biçime az kaldığı için sulama önerilmiyor.")
        elif d == "acil":
            yorum.append(f"Kök bölgesindeki kolay alınabilir su bitti: sulama zamanı. Toprağı doldurmak için yaklaşık {round(su['eksik_mm'])} mm net su gerekir.")
            uyari.append({"anahtar": "su:acil", "seviye": "acil",
                          "metin": f"Sulama zamanı. Kök bölgesinde yaklaşık {round(su['eksik_mm'])} mm su eksik."})
        elif d == "yakin":
            yorum.append(f"Hava tahminine göre {su['gun_kaldi']} gün içinde sulama gerekecek.")
            uyari.append({"anahtar": "su:yakin", "seviye": "yakin",
                          "metin": f"{su['gun_kaldi']} gün içinde sulama gerekecek."})
        elif d == "izle":
            yorum.append(f"Toprakta su azalıyor; tahmine göre {su['gun_kaldi']} gün sonra sulama gerekecek.")
        else:
            yorum.append("Toprakta yeterli su var; önümüzdeki 7 günde sulama gerekmiyor görünüyor.")
        if su.get("tahmin_yagis", 0) >= 5:
            yorum.append(f"Önümüzdeki 7 günde yaklaşık {su['tahmin_yagis']:.0f} mm yağış bekleniyor.")
        if su.get("sulama_sayisi", 0) == 0 and d in ("acil", "yakin") and su["gun"] > 25:
            yorum.append("Bu sezon için hiç sulama kaydı yok. Suladıysan kaydet; kayıt olmadan hesap gerçeği yansıtmaz.")
        for metin, anahtar in _hava_riskleri(ozellik["urun"], u, su.get("sicaklik") or [], su.get("evre_gun")):
            yorum.append(metin)
            uyari.append({"anahtar": anahtar, "seviye": "hava", "metin": metin})
    return yorum, uyari


def _silaj(ozellik, sj, temiz, bugun):
    """Silajlık tahıl: son sulama, biçim zamanı ve gecikme uyarıları (her biri sezonda bir kez)."""
    bas, son, ss = (dt.date.fromisoformat(sj[k]) for k in ("bas", "son", "son_sulama"))
    ekim, ad = ozellik["ekim"], URUNLER[ozellik["urun"]]["ad"].lower()
    k = lambda t: t.strftime("%d.%m")  # noqa: E731
    yorum, uyari = [f"Silajlık {ad}: tahmini biçim {k(bas)}–{k(son)}, son sulama en geç {k(ss)}."], []
    if ss - dt.timedelta(days=10) <= bugun <= ss:
        uyari.append({"anahtar": f"silaj_su:{ekim}", "seviye": "bilgi",
                      "metin": f"Silajlık {ad} tahminen {k(bas)}–{k(son)} arası biçilecek. Su gerekiyorsa son sulamayı en geç {k(ss)} yap; "
                               "sonrasında tarla makineye kurumaz, bitki yatabilir."})
    if bas - dt.timedelta(days=5) <= bugun <= son:
        uyari.append({"anahtar": f"silaj_bic:{ekim}", "seviye": "bilgi",
                      "metin": "Silaj biçim zamanı yaklaşıyor. Başaktan tane al, sık: süt akıyorsa birkaç gün var, hamur gibi eziliyorsa biç. "
                               "Hedef kuru madde %30–35. Uygun dönem kısa sürer, birkaç günde bir bak."})
    son_g = temiz[-1] if temiz else None
    if son_g and bugun >= bas - dt.timedelta(days=7) and _gun(son_g["t"], bugun.isoformat()) <= 10:
        tepe = max(o["ndvi"] for o in temiz if _gun(o["t"], son_g["t"]) <= 45)
        if tepe >= 0.75 and 0.35 <= son_g["ndvi"] <= 0.65:
            uyari.append({"anahtar": f"silaj_gec:{ekim}", "seviye": "bilgi",
                          "metin": f"Uyduda sararma hızlandı (NDVI {tepe:.2f} → {son_g['ndvi']:.2f}). Silaj için gecikiyor olabilirsin: bitki kurudukça "
                                   "sıkıştırmak zorlaşır, silaj küflenebilir. Taneyi bugün kontrol et."})
    return yorum, uyari


def _hava_riskleri(urun, u, gunler, evre_gun=None):
    """Önümüzdeki günlerde bitkinin evresine göre don ve sıcak stresi."""
    don, sicak = None, None
    l1, l2, l3, _ = evre_gun or u["evre"]
    for d in gunler:
        n, x, gun = d.get("tmin"), d.get("tmax"), d.get("gun", 0)
        if urun == "misir":
            if n is not None and n <= DON_MISIR and not don:
                don = (d, "mısır dona çok hassastır; fideler ve yapraklar zarar görebilir")
            esik = SICAK_MISIR_CICEK if d["evre"] == "orta" else SICAK_MISIR
            if x is not None and x >= esik and d["evre"] in ("gelisme", "orta") and not sicak:
                sicak = (d, "çiçeklenme döneminde tozlanma ve koçan bağlama zarar görebilir; toprakta su eksik olmasın"
                         if d["evre"] == "orta" else "bitki strese girebilir; toprakta su eksik olmasın")
        else:
            hassas = d["evre"] in ("orta", "gec") or (d["evre"] == "gelisme" and gun >= l1 + 0.85 * l2)
            esik = DON_TAHIL_HASSAS if hassas else DON_TAHIL_ERKEN
            if n is not None and n <= esik and not don:
                don = (d, "sapa kalkma ve başaklanma döneminde don başağa zarar verebilir" if hassas
                       else "bu kadar sert don genç bitkilere zarar verebilir")
            if x is not None and x >= SICAK_TAHIL_DOLUM and gun >= l1 + l2 and not sicak:
                sicak = (d, "tane dolumu döneminde sıcak taneyi cılız bırakabilir")
    sonuc = []
    if don:
        d, neden = don
        sonuc.append((f"Don uyarısı: {_tr(d['t'])} için {d['tmin']:.0f} °C bekleniyor; {neden}.", f"don:{d['t']}"))
    if sicak:
        d, neden = sicak
        sonuc.append((f"Sıcak uyarısı: {_tr(d['t'])} için {d['tmax']:.0f} °C bekleniyor; {neden}.", f"sicak:{d['t']}"))
    return sonuc


def susuzluk(ozellik, su, gozlemler, isil, bugun, eco=()):
    """Susuzluk değerlendirmesi: hangi göstergeye dayandığıyla birlikte.

    Döner: (değerlendirme sözlüğü ya da None, uyarı listesi, ek yorum cümleleri)
    """
    from .ayarlar import ECO_GORELI, ECO_STRES, ISIL_GUN, ISIL_MIN_KONTRAST, ISIL_MIN_NDVI, TVDI_HAFIF, TVDI_STRES
    if su.get("durum") not in ("acil", "yakin", "izle", "iyi"):
        return None, [], []
    bugun_s = bugun.isoformat()
    evre = su.get("evre")
    kanit, uyari, ek = [], [], []

    # 1. Su hesabı
    d = su["durum"]
    kanit.append({
        "ad": "Su hesabı", "kaynak": "Hava verisi (Open-Meteo) + bitki katsayısı + sulama kayıtları",
        "deger": f"Kök bölgesi %{su.get('doluluk')} dolu; {round(su['eksik_mm'])} mm eksik, stres sınırı {round(su['raw'])} mm",
        "tarih": bugun_s,
        "durum": "var" if d == "acil" else "yakin" if d == "yakin" else "yok",
        "aciklama": {"acil": "Kolay alınabilir su bitti.",
                     "yakin": f"Tahmine göre {su.get('gun_kaldi')} gün içinde stres sınırına gelinecek.",
                     "izle": f"Stres sınırına {su.get('gun_kaldi')} gün var.",
                     "iyi": "Toprakta yeterli su var."}[d]})

    # 2. Isıl: Landsat (TVDI) ya da ECOSTRESS (hava ve komşu tarlalara göre sıcaklık farkı), hangisi daha yeniyse
    adaylar = [o for o in isil if o.get("tvdi") is not None and _gun(o["t"], bugun_s) <= ISIL_GUN]
    eco_ad = [o for o in eco if o.get("lst") is not None and o.get("dT") is not None and _gun(o["t"], bugun_s) <= ISIL_GUN]
    k = {"ad": "Yaprak sıcaklığı (ısıl uydu)", "kaynak": "Landsat 8/9 (TVDI yöntemi) ve ECOSTRESS (70 m)"}
    if eco_ad and (not adaylar or eco_ad[-1]["t"] > adaylar[-1]["t"]):
        o = eco_ad[-1]
        nd = o.get("ndvi")
        gor = o.get("goreli")
        sic = (f"ECOSTRESS {o['t'][8:10]}.{o['t'][5:7]} saat {o['saat']}: yüzey {o['lst']:.0f} °C, hava {o['hava']:.0f} °C "
               f"(fark {o['dT']:+.1f})" + (f"; yeşil komşu tarlalardan {gor:+.1f} °C" if gor is not None else ""))
        if nd is None or nd < ISIL_MIN_NDVI:
            k.update(durum="veri_yok", tarih=o["t"], deger=sic + (f"; NDVI {nd:.2f}" if nd is not None else ""),
                     aciklama="Yeşillik azken ölçülen sıcaklık bitkiyi değil toprağı gösterir.")
        else:
            # Sabah güneşinde her yüzey havadan ısınabilir; bu yüzden asıl ölçüt yeşil komşu tarlalara göre fark
            if gor is not None:
                var = gor >= ECO_GORELI or (o["dT"] >= ECO_STRES and gor >= ECO_GORELI / 2)
                zay = gor >= ECO_GORELI / 2 or (o["dT"] >= ECO_STRES and gor >= 0.5)
            else:
                var = o["dT"] >= ECO_STRES + 2
                zay = o["dT"] >= ECO_STRES
            k.update(tarih=o["t"], deger=sic, durum="var" if var else "zayif" if zay else "yok",
                     aciklama=("Bitki havadan ve komşu tarlalardan belirgin sıcak: terlemesi azalmış, su stresi var."
                               if var else "Bitki olması gerekenden biraz sıcak: hafif kuruluk." if zay else
                               "Bitki serin: terleyerek kendini soğutuyor, su alabiliyor."))
        adaylar = []
        kanit.append(k)
    elif not adaylar:
        son_isil = [o for o in isil if o.get("lst") is not None]
        k.update(durum="veri_yok", tarih=son_isil[-1]["t"] if son_isil else None,
                 deger="Son 12 günde kullanılabilir bulutsuz Landsat görüntüsü yok",
                 aciklama="Landsat 8 günde bir geçer; bulutlu günlerde ölçüm olmaz.")
    else:
        o = adaylar[-1]
        sic = f"yüzey {o['lst']:.0f} °C" + (f", hava {o['hava']:.0f} °C (fark {o['dT']:+.1f})" if o.get("hava") is not None else "")
        if o["ndvi"] < ISIL_MIN_NDVI:
            k.update(durum="veri_yok", tarih=o["t"], deger=f"Bitki örtüsü az (NDVI {o['ndvi']:.2f}); {sic}",
                     aciklama="Yeşillik azken ölçülen sıcaklık bitkiyi değil toprağı gösterir.")
        elif (o.get("kontrast") or 0) < ISIL_MIN_KONTRAST:
            k.update(durum="veri_yok", tarih=o["t"], deger=f"Görüntüde kuru-ıslak farkı az ({o.get('kontrast', 0):.1f} °C); {sic}",
                     aciklama="Serin havada ya da yağış sonrası tüm yüzeyler benzer sıcaklıkta olur, stres ayırt edilemez.")
        else:
            tv = o["tvdi"]
            k.update(tarih=o["t"], deger=f"TVDI {tv:.2f}; {sic}; tarlanın %{round(o.get('kuru_oran', 0) * 100)}'i kuru sınıfta",
                     durum="var" if tv >= TVDI_STRES else "zayif" if tv >= TVDI_HAFIF else "yok",
                     aciklama=("Bitki çevredeki kuru alanlara yakın sıcaklıkta: terlemesi azalmış, su stresi var."
                               if tv >= TVDI_STRES else
                               "Bitki olması gerekenden biraz sıcak: hafif kuruluk." if tv >= TVDI_HAFIF else
                               "Bitki serin: terleyerek kendini soğutuyor, su alabiliyor."))
    if k not in kanit:
        kanit.append(k)

    # 3 ve 4. Sentinel-2 nem ve yeşillik eğilimi
    temiz = [o for o in gozlemler if o.get("ndvi") is not None]
    son = temiz[-1] if temiz else None
    once = [o for o in temiz[:-1] if son and 0 < _gun(o["t"], son["t"]) <= 30]
    k3 = {"ad": "Yaprak nemi (Sentinel-2 NDMI)", "kaynak": "Sentinel-2, kısa dalga kızılötesi"}
    k4 = {"ad": "Yeşillik (Sentinel-2 NDVI)", "kaynak": "Sentinel-2, kırmızı ve yakın kızılötesi"}
    if not son or _gun(son["t"], bugun_s) > 10 or not once:
        for kk in (k3, k4):
            kk.update(durum="veri_yok", tarih=son["t"] if son else None,
                      deger="Son 10 günde karşılaştırılabilir iki bulutsuz görüntü yok", aciklama="")
    else:
        o = once[-1]
        g = _gun(o["t"], son["t"])
        dn, dv = son["ndmi"] - o["ndmi"], son["ndvi"] - o["ndvi"]
        if son["ndvi"] < NDMI_MIN_NDVI or evre == "baslangic":
            k3.update(durum="veri_yok", tarih=son["t"], deger=f"Bitki örtüsü az (NDVI {son['ndvi']:.2f})",
                      aciklama="Yaprak azken NDMI çoğunlukla toprağın yüzey nemini gösterir; susuzluk kanıtı sayılmaz.")
        else:
            k3.update(tarih=son["t"], deger=f"NDMI {o['ndmi']:.2f} → {son['ndmi']:.2f} ({g} günde {dn:+.2f})",
                      durum="var" if -dn >= 0.08 and dv > -0.08 else "zayif" if -dn >= 0.04 else "yok",
                      aciklama="Yaprakların su içeriği düşüyor." if -dn >= 0.04 else "Yaprak nemi düşmüyor.")
        gec = evre == "gec"
        k4.update(tarih=son["t"], deger=f"NDVI {o['ndvi']:.2f} → {son['ndvi']:.2f} ({g} günde {dv:+.2f})",
                  durum="yok" if gec or -dv < 0.08 else "var",
                  aciklama=("Olgunlaşma döneminde düşüş normaldir." if gec and -dv >= 0.03 else
                            "Yeşillik belirgin düştü (geç bir işarettir: stres epeydir sürüyor olabilir)."
                            if -dv >= 0.08 else "Yeşillikte belirgin düşüş yok."))
    kanit += [k3, k4]

    uydu_var = [x for x in kanit[1:] if x["durum"] == "var"]
    toplam_var = [x for x in kanit if x["durum"] == "var"]
    zayif = [x for x in kanit if x["durum"] in ("zayif", "yakin")]
    olculen = [x for x in kanit if x["durum"] != "veri_yok"]
    if len(toplam_var) >= 2:
        karar, baslik = "basladi", "Susuzluk başladı"
    elif len(toplam_var) == 1:
        karar, baslik = "olasi", "Susuzluk belirtisi var"
    elif zayif and (d != "iyi" or len(zayif) >= 2):  # toprak doluyken tek zayıf belirti susuzluk sayılmaz
        karar, baslik = "yaklasiyor", "Susuzluk yaklaşıyor"
    else:
        karar, baslik = "yok", "Susuzluk belirtisi yok"
    ozet = (f"{len(olculen)} ölçülebilen göstergeden {len(toplam_var)} tanesi susuzluk gösteriyor"
            + (f" ({', '.join(x['ad'] for x in toplam_var)})" if toplam_var else "")
            + (f"; {len(zayif)} tanesinde hafif belirti var ({', '.join(x['ad'] for x in zayif)})" if zayif and not toplam_var else "") + ".")
    sonuc = {"karar": karar, "baslik": baslik, "ozet": ozet, "kanitlar": kanit}

    if karar == "basladi":
        uyari.append({"anahtar": "susuzluk", "seviye": "susuzluk", "tekrar": 3,
                      "metin": f"Susuzluk başladı. " + "; ".join(f"{x['ad']}: {x['deger']}" for x in toplam_var)})
    isil_k = kanit[1]
    if isil_k["durum"] == "var" and (su.get("doluluk") or 0) >= 60:
        metin = ("Isıl görüntü su stresi gösteriyor ama su hesabına göre toprak "
                 f"%{su.get('doluluk')} dolu. Sulama kaydı eksik olabilir, damla hatlarında sorun ya da suyun "
                 "yetişmediği bir bölge olabilir; tarlaya bak.")
        ek.append(metin)
        uyari.append({"anahtar": f"celiski:{isil_k['tarih']}", "seviye": "saglik", "metin": metin})
    if kanit[0]["durum"] == "var" and isil_k["durum"] == "yok":
        ek.append("Su hesabı sulama zamanı diyor ama ısıl görüntüde bitki serin. Son sulamayı kaydetmemiş olabilirsin "
                  "ya da toprak hesaplanandan fazla su tutuyor olabilir.")
    return sonuc, uyari, ek


def gecmis_yorum(k, bugun):
    """Geçmiş yıllarla karşılaştırma cümlesi ve gerekirse uyarı."""
    if not k or not k.get("n"):
        if k is not None and k.get("sezon_sayisi", 0) == 0:
            return ["Bu ürün için karşılaştırılabilir geçmiş sezon bulunamadı (ya da geçmiş yıllar henüz işleniyor)."], []
        return [], []
    g, v, n = k["gun"], k["deger"], k["n"]
    if g < 21:
        return [f"Ekimden sonraki {g}. gün: bitki henüz çıkış döneminde, ölçülen çoğunlukla toprak. "
                "Geçmiş yıllarla karşılaştırma ekimden 3 hafta sonra anlamlı olur."], []
    metin = (f"Ekimden sonraki {g}. günde bu yıl NDVI {v:.2f}; geçmiş {n} sezonda aynı gün ortalama "
             f"{k['ort']:.2f} ({k['min']:.2f}–{k['max']:.2f}).")
    if k.get("n_girilen", 0) < n:
        metin += f" ({n - k.get('n_girilen', 0)} sezonun ekim tarihi tahmini; gerçek tarihleri girersen karşılaştırma netleşir.)"
    uyari = []
    if n >= 2 and v < k["min"] - 0.03:
        metin += " Bu yıl geçmiş sezonların hepsinden geride."
        if k.get("n_girilen", 0) >= 3 and g >= 30 and v < k["min"] - 0.05:  # sadece gerçek ekim tarihleriyle
            uyari.append({"anahtar": "gecmis_geride", "seviye": "saglik", "tekrar": 14,
                          "metin": f"Geçmiş {n} sezonun hepsinden geride: ekimden {g} gün sonra NDVI {v:.2f}, "
                                   f"geçmişte {k['min']:.2f}–{k['max']:.2f}."})
    elif v - k["ort"] < -0.08:
        metin += " Geçmiş yılların ortalamasının gerisinde."
    elif v - k["ort"] > 0.08:
        metin += " Geçmiş yılların ortalamasından ileride."
    else:
        metin += " Geçmiş yıllarla benzer gidiyor."
    return [metin], uyari
