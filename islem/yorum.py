"""Tarla için Türkçe yorum cümleleri ve bildirim uyarıları üretir."""
import datetime as dt

from .ayarlar import NDMI_DUSUS, NDVI_DUSUS, URUNLER, ZAYIF_ORAN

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


def uret(ozellik, su, gozlemler, kardesler, bugun):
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
            if abs(fark) < 0.03:
                yorum.append(f"Son {g} günde NDVI hemen hemen aynı kaldı.")
            elif fark > 0:
                yorum.append(f"Son {g} günde NDVI {fark:.2f} arttı; bitki büyüyor.")
            else:
                neden = " Olgunlaşmaya bağlı düşüş normaldir." if evre == "gec" else ""
                yorum.append(f"Son {g} günde NDVI {abs(fark):.2f} azaldı.{neden}")
                if sezonda and evre in ("gelisme", "orta") and -fark >= NDVI_DUSUS and kac <= 10:
                    uyari.append({"anahtar": f"ndvi:{son['t']}", "seviye": "uydu",
                                  "metin": f"NDVI {g} günde {o['ndvi']:.2f} → {son['ndvi']:.2f} düştü."})
            dn = son["ndmi"] - o["ndmi"]
            if sezonda and evre in ("gelisme", "orta") and -dn >= NDMI_DUSUS and abs(fark) < NDVI_DUSUS and kac <= 10:
                yorum.append("Yeşillik henüz yerinde ama yaprak nemi (NDMI) düşüyor; bu, su stresinin erken işareti olabilir.")
                uyari.append({"anahtar": f"ndmi:{son['t']}", "seviye": "uydu",
                              "metin": f"Yaprak nemi (NDMI) {o['ndmi']:.2f} → {son['ndmi']:.2f} düştü; erken su stresi işareti olabilir."})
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
                uyari.append({"anahtar": f"zayif:{son['t']}", "seviye": "uydu",
                              "metin": f"Tarlanın %{round(zo * 100)} kadarı zayıf ({yer or 'yer belirsiz'}). Haritadan bak."})

        if kardesler and sezonda and evre != "baslangic":
            ort = sorted(kardesler)[len(kardesler) // 2]
            if son["ndvi"] < ort - 0.1:
                yorum.append(f"Aynı ürünlü diğer tarlalarının ortası NDVI {ort:.2f}; bu tarla onlardan geride.")

    if sezonda:
        u = URUNLER[ozellik["urun"]]
        yorum.append(f"{u['ad']} ekimden bu yana {su['gun']}. günde, {EVRE_ADI.get(evre, evre)} döneminde.")
        d = su["durum"]
        if d == "acil":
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
    return yorum, uyari
