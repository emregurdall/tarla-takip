"""Gübre ürünleri, bitki dönemleri ve tarla planları.

Dozlar kg ürün / dekar. 55lik (T2602668) ve 70lik (T2602667) planları 7 Aralık 2026 tarihli
"Bozdoğan Tarlaları Toprak Analiz Raporu"ndaki damladan gübreleme programından alındı.
Toprak analizi olmayan tarlalar için yalnızca azot önerilir.
"""

# Besin oranları (%). S: kükürt, Zn: çinko, B: bor
URUNLER = {
    "ure": {"ad": "Üre", "N": 46},
    "amonyum_sulfat": {"ad": "Amonyum sülfat", "N": 21, "S": 24},
    "amonyum_nitrat": {"ad": "Amonyum nitrat", "N": 33},
    "can": {"ad": "CAN (kalsiyum amonyum nitrat)", "N": 26},
    "map": {"ad": "MAP (suda çözünür)", "N": 12, "P": 61},
    "dap": {"ad": "DAP", "N": 18, "P": 46},
    "g202000": {"ad": "20.20.0", "N": 20, "P": 20},
    "g151515": {"ad": "15.15.15", "N": 15, "P": 15, "K": 15},
    "potasyum_sulfat": {"ad": "Potasyum sülfat (suda çözünür)", "K": 50, "S": 18},
    "potasyum_nitrat": {"ad": "Potasyum nitrat", "N": 13, "K": 46},
    "cinko_sulfat": {"ad": "Çinko sülfat", "Zn": 22},
    "borik_asit": {"ad": "Borik asit", "B": 17},
}
AZOTLU = {"ure", "amonyum_sulfat", "amonyum_nitrat", "can"}

# Telegram'da yazılabilecek adlar (Türkçe karakterler sadeleştirilmiş, küçük harf)
TAKMA_AD = {
    "ure": "ure", "amonyum sulfat": "amonyum_sulfat", "as": "amonyum_sulfat", "sulfat": "amonyum_sulfat",
    "amonyum nitrat": "amonyum_nitrat", "an": "amonyum_nitrat", "nitrat": "amonyum_nitrat",
    "can": "can", "kan": "can", "kalsiyum amonyum nitrat": "can",
    "map": "map", "dap": "dap", "20.20.0": "g202000", "20-20-0": "g202000", "202000": "g202000",
    "15.15.15": "g151515", "15-15-15": "g151515", "151515": "g151515",
    "potasyum sulfat": "potasyum_sulfat", "sop": "potasyum_sulfat", "potasyum nitrat": "potasyum_nitrat",
    "cinko sulfat": "cinko_sulfat", "cinko": "cinko_sulfat", "borik asit": "borik_asit", "bor": "borik_asit",
}

# Su analizi yapılmadan damladan fosfor (MAP) verilmez (çökelme / tıkanma riski)
SU_ANALIZI_VAR = False

# ---- Bitki dönemleri (sıcaklık toplamı, °C·gün, ekimden itibaren) ----
# Buğday/arpa: taban 0 °C. Sapa kalkma sıcaklık toplamına ek olarak gün uzunluğuna da bağlı olduğu için
# hem eşik hem en erken tarih kullanılır (Aydın ovası, Kasım ekimi için yaklaşık Şubat sonu–Mart başı).
TAHIL_EVRE = {
    "bugday": {"cikis": 150, "y3": 400, "z30": 950, "z30_en_erken": (2, 15), "sapa_sonu": 250},
    "arpa": {"cikis": 140, "y3": 380, "z30": 850, "z30_en_erken": (2, 10), "sapa_sonu": 250},
}
# Mısır: taban 10 °C, üst sınır 30 °C. Yaprak başına ~46 °C·gün (84 °F·gün) V10'a kadar.
MISIR_EVRE = {"VE": 65, "V4": 200, "V8": 325, "VT": 700, "R1": 760, "R3": 950}

EVRE_ADI = {
    "ekim": "ekim", "cikis": "çıkış", "y3": "3 yaprak", "z30": "sapa kalkma başı", "sapa_sonu": "sapa kalkma sonu",
    "VE": "çıkış", "V4": "4 yaprak", "V8": "8 yaprak", "VT": "tepe püskülü", "R1": "koçan püskülü", "R3": "süt olum",
}

# Aydın için aylık ortalama sıcaklık (°C, yaklaşık): 7 günden sonrası için dönem tarihi tahmininde kullanılır
AYLIK_ORTALAMA = {1: 8.5, 2: 9.5, 3: 12.0, 4: 16.0, 5: 21.0, 6: 26.0, 7: 28.5, 8: 28.0, 9: 24.0, 10: 19.0, 11: 13.5, 12: 9.5}


def _adim(ad, bas, son, urunler, not_=None, bolum=None):
    return {"ad": ad, "pencere": [bas, son], "urunler": urunler, "not": not_, "bolum": bolum}


# ---- Planlar ----
PLANLAR = {
    # 70lik — killi, fosfor ve potasyum yüksek, bor çok düşük; toprak altı damla
    ("T2602667", "arpa"): [
        _adim("Çıkış–3 yaprak", "cikis", "y3", [["amonyum_sulfat", 14]]),
        _adim("Kardeşlenme", "y3", "z30", [["ure", 8]]),
        _adim("Sapa kalkma", "z30", "sapa_sonu", [["ure", 6]], "Arpada geç ve fazla azot yatmaya yol açar; dozu artırmayın."),
    ],
    ("T2602667", "bugday"): [
        _adim("Çıkış–3 yaprak", "cikis", "y3", [["amonyum_sulfat", 14]]),
        _adim("Kardeşlenme", "y3", "z30", [["ure", 10]]),
        _adim("Sapa kalkma", "z30", "sapa_sonu", [["ure", 10]]),
    ],
    ("T2602667", "misir"): [
        _adim("Ekim–4 yaprak", "ekim", "V4", [["amonyum_sulfat", 15]]),
        _adim("4–8 yaprak", "V4", "V8", [["ure", 11], ["borik_asit", 0.6]], "Borik asit iki yılda bir verilir; fazlası zehirlidir."),
        _adim("8 yaprak–tepe püskülü", "V8", "VT", [["ure", 12]]),
        _adim("Koçan süt olum", "R1", "R3", [["ure", 4]]),
    ],
    # 55lik — tınlı, fosfor/çinko/mangan/bor düşük, potasyum orta; toprak altı damla
    ("T2602668", "bugday"): [
        _adim("Çıkış–3 yaprak", "cikis", "y3", [["map", 6], ["amonyum_sulfat", 8]]),
        _adim("Kardeşlenme", "y3", "z30", [["map", 5.5], ["ure", 11], ["potasyum_sulfat", 4], ["cinko_sulfat", 1.5]],
              "Çinko sülfatı MAP ile aynı tanka koymayın, ayrı sulamada verin."),
        _adim("Sapa kalkma", "z30", "sapa_sonu", [["ure", 11], ["potasyum_sulfat", 6]]),
    ],
    ("T2602668", "misir"): [
        _adim("Ekim–4 yaprak", "ekim", "V4", [["map", 6], ["ure", 4], ["potasyum_sulfat", 3]]),
        _adim("4–8 yaprak", "V4", "V8", [["map", 4], ["ure", 11], ["potasyum_sulfat", 6], ["borik_asit", 0.6], ["cinko_sulfat", 1.5]],
              "Çinko sülfatı MAP ile aynı tanka koymayın, ayrı sulamada verin. Borik asit iki yılda bir."),
        _adim("8 yaprak–tepe püskülü", "V8", "VT", [["ure", 13], ["potasyum_sulfat", 8]]),
        _adim("Koçan süt olum", "R1", "R3", [["ure", 3], ["potasyum_sulfat", 3]]),
    ],
    # Analizsiz tarlalar: yalnızca azot. Taban gübresi verilmediği için ilk azot çıkış–kardeşlenme başında.
    ("analizsiz", "bugday"): [
        _adim("İlk azot (çıkış–kardeşlenme)", "cikis", "z30", [["ure", 13]],
              {"serpme": "Taban gübresi verilmediği için ilk azot erken verilir. Üreyi yağıştan hemen önce atın.",
               "damla": "Taban gübresi verilmediği için ilk azot erken verilir."}),
        _adim("Sapa kalkma azotu", "z30", "sapa_sonu", [["amonyum_nitrat", 21]],
              {"serpme": "Havalar ısındığı için üre yerine amonyum nitrat: buharlaşma kaybı daha az."}),
    ],
    ("analizsiz", "misir"): [
        _adim("Ekim öncesi–4 yaprak", "ekim", "V4", [["ure", 9]], {"serpme": "Ekimden önce serpip toprağa karıştırın."}),
        _adim("4–8 yaprak", "V4", "V8", [["ure", 17]], {"serpme": "Salma sulamadan hemen önce serpin; su gübreyi toprağa indirir."}),
        _adim("8 yaprak–tepe püskülü", "V8", "VT", [["ure", 17]], {"serpme": "Salma sulamadan hemen önce serpin."}),
    ],
}
# Analiz planı olmayan arpa: buğday planının azotu %75 (arpa yatmaya daha yatkın)
ARPA_ORANI = 0.75

# Analiz raporu numarası → tarla (geojson'da "analiz" özelliği yoksa)
TARLA_ANALIZ = {"70lik": "T2602667", "55lik": "T2602668"}

TORBA = {"map": 25, "potasyum_sulfat": 25, "potasyum_nitrat": 25, "cinko_sulfat": 25, "borik_asit": 25}  # diğerleri 50 kg

# Damlada her dönemin gübresi kaç sulamaya bölünür
DAMLA_BOLUM = 2

