"""Damlada gübre karıştırma: hangi gübreler aynı depoda verilebilir, neden; ne kadar su gerekir.

Temel kural: suda çözünmeyen bileşik oluşturan iyon çiftleri aynı depoda buluşmamalı:
  kalsiyum + sülfat → alçı (kalsiyum sülfat)
  kalsiyum + fosfat → kalsiyum fosfat
  fosfat + çinko / demir / mangan / magnezyum → metal fosfatlar
Bu çiftler yoksa gübreler birbirleriyle tepkimeye girmez; yalnızca çözünürlük sınırına dikkat edilir.
"""
import math

# Gübrelerin suda verdiği iyonlar ("ure": yüksüz molekül, iyon vermez)
IYON = {
    "ure": set(), "amonyum_sulfat": {"NH4", "SO4"}, "amonyum_nitrat": {"NH4", "NO3"}, "can": {"NH4", "NO3", "Ca"},
    "map": {"NH4", "PO4"}, "dap": {"NH4", "PO4"}, "potasyum_sulfat": {"K", "SO4"}, "potasyum_nitrat": {"K", "NO3"},
    "cinko_sulfat": {"Zn", "SO4"}, "borik_asit": {"B"},
}
COKELEK = {
    frozenset({"Ca", "SO4"}): "kalsiyum sülfatla birleşip suda çözünmeyen alçı (kalsiyum sülfat) oluşturur",
    frozenset({"Ca", "PO4"}): "kalsiyum fosfatla birleşip suda çözünmeyen kalsiyum fosfat oluşturur",
    frozenset({"Zn", "PO4"}): "çinko fosfatla birleşip suda çözünmeyen çinko fosfat oluşturur",
}
# İyon kuralına ek, tablolarda uyumsuz geçen çiftler (derişik çözeltide tuz çökmesi)
OZEL_UYUMSUZ = {frozenset({"amonyum_nitrat", "map"}): "derişik çözeltide birlikte tuz çökmesi yapabilir (uyumluluk tablolarında uyumsuz)"}
# Damladan verilmez: suda tam çözünmeyen dolgu ya da kireç taşı içerir
DAMLAYA_UYGUN_DEGIL = {"can", "dap", "g202000", "g151515"}

# Çözünürlük, g ürün / litre su: (soğuk su ≈10 °C, ılık su ≈20 °C)
COZUNURLUK = {
    "ure": (850, 1080), "amonyum_sulfat": (730, 750), "amonyum_nitrat": (1500, 1900), "map": (290, 370),
    "potasyum_sulfat": (90, 110), "potasyum_nitrat": (210, 316), "cinko_sulfat": (800, 960), "borik_asit": (36, 50),
}
GUVENLIK = 0.85  # gece serinliğinde ve karışımda çökmesin diye çözünme sınırının %85'i


def uyum(a, b):
    """(uyumlu mu, neden)"""
    if frozenset({a, b}) in OZEL_UYUMSUZ:
        return False, OZEL_UYUMSUZ[frozenset({a, b})]
    for x in IYON.get(a, ()):
        for y in IYON.get(b, ()):
            if frozenset({x, y}) in COKELEK:
                return False, COKELEK[frozenset({x, y})]
    return True, None


KURAL = ("Kural: kalsiyum sülfat ve fosfatla, fosfat da çinko, demir, mangan ve magnezyumla aynı depoda buluşmamalı; "
         "bu çiftler birleşince suda çözünmeyen bileşik (alçı, kalsiyum fosfat, çinko fosfat) oluşur. "
         "Bu çiftler yoksa gübreler birbirine tepki vermez, yalnızca çözünme sınırına dikkat edilir.")


def _kucuk(s):
    return s if s.isupper() else s.lower()


def nedenler(urunler, ad):
    """Aynı depodaki gübrelerin neden birlikte verilebileceği (öğretici, kısa)."""
    out = []
    diger = [u for u in urunler if u not in ("ure", "borik_asit")]
    if "ure" in urunler and len(urunler) > 1:
        liste = ", ".join(ad(u) for u in urunler if u != "ure")
        out.append(f"Üre ({liste} ile): üre suda yüksüz molekül olarak çözünür, iyon vermez; "
                   "başka gübreyle tepkimeye girip çökelek yapmaz.")
    if "borik_asit" in urunler and len(urunler) > 1:
        liste = ", ".join(ad(u) for u in urunler if u != "borik_asit")
        out.append(f"Borik asit ({liste} ile): zayıf bir asittir, kalsiyum ya da metal içermez; çökelek yapmaz. "
                   "Az çözünür (soğuk suda litrede ~36 g), o yüzden ayrı kovada ılık suda eritilir.")
    for i, a in enumerate(diger):
        for b in diger[i + 1:]:
            A, B = ad(a), ad(b)
            ia, ibb = IYON.get(a, set()), IYON.get(b, set())
            if "SO4" in ia and "SO4" in ibb:
                ek = (" Ortak sülfat iyonu potasyum sülfatın çözünmesini biraz azaltır; suyu bol tutun."
                      if "potasyum_sulfat" in (a, b) else "")
                out.append(f"{A} + {_kucuk(B)}: ikisi de sülfat tuzu ve hiçbirinde sülfatı çöktürecek kalsiyum yok; "
                           f"birbirleriyle yeni bir bileşik oluşturmazlar.{ek}")
            elif "PO4" in ia | ibb:
                out.append(f"{A} + {_kucuk(B)}: fosfatı çöktüren kalsiyum, magnezyum ya da çinko bunlarda yok; "
                           "amonyum ve potasyumun fosfat, sülfat ve nitrat tuzları suda iyi çözünür.")
            else:
                out.append(f"{A} + {_kucuk(B)}: birbirini çöktürecek iyon çifti (kalsiyum–sülfat, kalsiyum–fosfat, "
                           "fosfat–çinko) yok.")
    return out


def grupla(urunler):
    """Ürünleri aynı depoda verilebilecek gruplara ayırır (sıra korunur, ilk grup en çok ürünü alır)."""
    gruplar = []
    for u in urunler:
        for g in gruplar:
            if all(uyum(u, x)[0] for x in g):
                g.append(u)
                break
        else:
            gruplar.append([u])
    return gruplar


def su_litre(kalemler_kg, soguk):
    """kalemler_kg: [(ürün, toplam kg)] → stok çözelti için en az su (litre, 100'e yuvarlı)."""
    lt = 0.0
    for u, kg in kalemler_kg:
        c = COZUNURLUK.get(u)
        if c and kg:
            lt += kg * 1000 / (c[0 if soguk else 1] * GUVENLIK)
    return int(math.ceil(lt / 100) * 100) if lt else None


def cozme_sirasi(urunler, ad):
    """Depoda çözme sırası: en zor çözünenden başla, üre en son (çözünürken suyu soğutur), borik asit ayrı kovada."""
    ana = [u for u in urunler if u not in ("ure", "borik_asit")]
    ana.sort(key=lambda u: COZUNURLUK.get(u, (999, 999))[0])
    sira = [ad(u) for u in ana] + (["Üre"] if "ure" in urunler else [])
    if not sira:
        return "Borik asidi bir kovada ılık suda eritip suyla yarıya kadar doldurulmuş tanka ekleyin, sonra suyu tamamlayın."
    if len(sira) == 1:
        metin = f"Tankı önce yarısına kadar suyla doldurun, karıştırarak {_kucuk(sira[0])} ekleyin, sonra suyu tamamlayın."
    else:
        metin = ("Tankı önce yarısına kadar suyla doldurun, karıştırarak sırayla ekleyin: " + " → ".join(sira)
                 + "; sonra suyu tamamlayın.")
    if "ure" in urunler and len(urunler) > 1:
        metin += " Üre en sona: çözünürken suyu soğutur, diğerlerinin çözünmesini zorlaştırır."
    if "borik_asit" in urunler:
        metin += " Borik asidi ayrı bir kovada ılık suda eritip en son depoya ekleyin."
    return metin


def ayri_neden(u, grup, ad):
    for x in grup:
        ok, n = uyum(u, x)
        if not ok:
            return f"{ad(u)} + {ad(x)}: {n}; depoda ya da borularda çöker, damlatıcıları tıkar ve bitki ikisini de alamaz."
    return None


# ---------- Tanklar ----------
# 3 × 1 tonluk gübre tankı. Her tankın sabit bir görevi var; böylece fosfor ile çinko hiçbir zaman aynı tankta
# kalıntı bırakmaz ve en zor çözünen potasyum sülfat bütün bir tankı kullanabilir.
TANK_KAPASITE = [1000, 1000, 1000]
TANK_ROL = [
    {"ad": "Azot tankı", "urunler": {"ure", "amonyum_sulfat", "amonyum_nitrat"},
     "neden": "Azotlu gübreler çok çözünür; az suda çok gübre taşır. Üre çözünürken suyu soğuttuğu için ayrı tankta "
              "diğer gübrelerin çözünmesini zorlaştırmaz."},
    {"ad": "Potasyum–fosfor tankı", "urunler": {"potasyum_sulfat", "potasyum_nitrat", "map"},
     "neden": "Potasyum sülfat en zor çözünen gübre (soğuk suda litrede ~90 g); bütün bir tankı ona ayırmak gerekir. "
              "MAP potasyumla sorunsuz karışır ama çinkoyla asla: bu yüzden çinkodan ayrı tankta."},
    {"ad": "Mikro besin tankı", "urunler": {"cinko_sulfat", "borik_asit"},
     "neden": "Çinko sülfat MAP'la çinko fosfat çökeleği yapar; ayrı tankta ve MAP verilmeyen bir sulamada kullanılır. "
              "Boşsa azot tankının fazlasını alabilir."},
]


def tank_siniri(kalemler_kg, soguk):
    """Her tank en fazla bir dolum olacak şekilde ürün başına çarpan: {ürün: 0–1}. 1'den küçükse kalan sonraki sulamaya."""
    carpan = {}
    for t in tank_plani(kalemler_kg, soguk, ham=True):
        if t["ihtiyac"] > TANK_KAPASITE[t["no"] - 1]:
            f = TANK_KAPASITE[t["no"] - 1] / t["ihtiyac"]
            for u, _ in t["kalemler"]:
                carpan[u] = min(carpan.get(u, 1.0), f)
    return carpan


def tank_plani(kalemler_kg, soguk, ham=False):
    """kalemler_kg: [(ürün, toplam kg)] → tanklar: [{no, ad, kalemler: [(ürün, kg)], su_l, dolum}]"""
    tanklar = [{"no": i + 1, "ad": r["ad"], "kalemler": [], "su_l": 0.0} for i, r in enumerate(TANK_ROL)]
    for u, kg in kalemler_kg:
        i = next((i for i, r in enumerate(TANK_ROL) if u in r["urunler"]), 0)
        tanklar[i]["kalemler"].append([u, kg])

    def ihtiyac(t):
        return sum(kg * 1000 / (COZUNURLUK[u][0 if soguk else 1] * GUVENLIK) for u, kg in t["kalemler"] if u in COZUNURLUK)

    # Kapasiteyi aşan tankın içeriğini, bugün boş kalan uyumlu tanklara eşit böl
    for t in tanklar:
        if ihtiyac(t) <= TANK_KAPASITE[t["no"] - 1] or not t["kalemler"]:
            continue
        bos = [b for b in tanklar if b is not t and not b["kalemler"]
               and all(uyum(u, x)[0] for u, _ in t["kalemler"] for x in TANK_ROL[b["no"] - 1]["urunler"])]
        if not bos:
            continue
        n = len(bos) + 1
        for b in bos:
            b["kalemler"] = [[u, kg / n] for u, kg in t["kalemler"]]
            b["ad"] += f" (bugün {t['ad'].lower()}nın devamı)"
        t["kalemler"] = [[u, kg / n] for u, kg in t["kalemler"]]
    if ham:
        return [{"no": t["no"], "kalemler": t["kalemler"], "ihtiyac": ihtiyac(t)} for t in tanklar if t["kalemler"]]
    out = []
    for t in tanklar:
        if not t["kalemler"]:
            continue
        lt = ihtiyac(t)
        kap = TANK_KAPASITE[t["no"] - 1]
        dolum = max(1, math.ceil(lt / kap))
        su = min(kap, int(math.ceil(lt / dolum / 50) * 50))
        su = max(su, min(kap, 200))  # karıştırabilmek için en az 200 L
        out.append({"no": t["no"], "ad": t["ad"], "dolum": dolum, "su_l": su,
                    "kalemler": [[u, round(kg)] for u, kg in t["kalemler"]],
                    "dolum_kalemler": [[u, round(kg / dolum)] for u, kg in t["kalemler"]],
                    "derisim": round(sum(kg for _, kg in t["kalemler"]) / dolum * 1000 / su),  # g/L
                    "neden": TANK_ROL[t["no"] - 1]["neden"]})
    return out


def ayarlar(tanklar, alan_da, p):
    """Enjeksiyon ayarları. sektor (kaç parçada sulanıyor) girildiyse her sektöre düşen çözelti litresi;
    damla_debi (m³/sa, bir sektörün) ve enjektor (L/sa) da girildiyse süre, derişim ve verilen su."""
    debi, sektor, enj = p.get("damla_debi"), p.get("sektor"), p.get("enjektor")
    satirlar = []
    if len(tanklar) > 1:
        satirlar.append("Bugünkü tanklardaki gübreler birbiriyle karışabildiği için tankları aynı anda çekebilirsin; "
                        "sulama kısalır. (MAP ile çinko hiçbir zaman aynı güne konmaz.)")
    if sektor:
        for t in tanklar:
            cozelti = t["su_l"] * t["dolum"]
            pay = cozelti / sektor
            satirlar.append(f"Tank {t['no']}: {_bin(cozelti)} L çözelti {sektor} sektöre eşit bölünür; her sektörde tank seviyesi "
                            f"≈{_bin(round(pay))} L düşünce o sektörü bitir, sıradakine geç.")
    else:
        satirlar.append("Her tankın çözeltisi sektörlere eşit bölünür.")
    satirlar.append("Her sektörde önce 15–20 dk yalnız su, sonra gübre, en son 20–30 dk temiz su (borular yıkansın).")
    eksik = [ad for ad, v in (("sektör debisi", debi), ("enjeksiyon debisi", enj)) if not v]
    if eksik or not sektor:
        return {"satirlar": satirlar, "eksik": eksik}
    sektor_da = alan_da / sektor
    sureler = []
    for t in tanklar:
        pay = t["su_l"] * t["dolum"] / sektor
        dk = pay / enj * 60
        sureler.append(dk)
        hat = enj * t["derisim"] / (debi * 1000)  # sulama suyunda g/L
        satirlar.append(f"Tank {t['no']}: enjektör {sayi_(enj)} L/sa ile her sektörde ≈{round(dk)} dk; sulama suyunda ≈{hat:.1f} g/L gübre"
                        .replace(".", ",", 1) + (" — yüksek: enjeksiyonu yavaşlatıp süreyi uzatmak daha güvenli." if hat > 2 else "."))
    gubre_dk = max(sureler) if len(tanklar) > 1 else sum(sureler)  # aynı anda çekilirse en uzunu
    sure = 20 + gubre_dk + 25
    mm = debi * sure / 60 / sektor_da  # 1 m³/da = 1 mm
    satirlar.append(f"Her sektör ≈{round(sure)} dk (20 dk su + {round(gubre_dk)} dk gübre + 25 dk temiz su); "
                    f"toprağa ≈{mm:.0f} mm su gider.")
    return {"satirlar": satirlar, "eksik": []}


OLCUM = ("Sektör debisi: o sektör sularken su sayacının 10 dakikada kaç m³ ilerlediğini oku, 6 ile çarp (m³/saat). "
         "Enjeksiyon debisi: tanka su doldur, seviyeyi işaretle, enjeksiyonu 10 dakika çalıştır, kaç litre düştüğünü "
         "ölç, 6 ile çarp (litre/saat).")


def _bin(x):
    return f"{int(x):,}".replace(",", ".")


def sayi_(x):
    return f"{x:g}".replace(".", ",")
