"""Ürün, toprak ve uyarı ayarları.

Değerler FAO-56 (Allen ve ark., 1998) tablolarından alınmış yaklaşık değerlerdir.
Kendi tecrübene göre değiştirebilirsin.
"""

# evre: başlangıç, gelişme, orta, geç dönem süreleri (gün)
# kc:   başlangıç, orta, son bitki katsayısı
# kok:  ekimdeki ve en derin kök derinliği (m)
# p:    bitki strese girmeden tüketilebilecek su oranı
URUNLER = {
    "misir": {"ad": "Mısır", "evre": [30, 40, 50, 30], "kc": [0.30, 1.20, 0.60], "kok": [0.20, 1.00], "p": 0.55},
    "bugday": {"ad": "Buğday", "evre": [30, 140, 40, 30], "kc": [0.70, 1.15, 0.30], "kok": [0.30, 1.20], "p": 0.55},
    "arpa": {"ad": "Arpa", "evre": [25, 130, 40, 25], "kc": [0.60, 1.15, 0.25], "kok": [0.30, 1.10], "p": 0.55},
}

# Dönem sınırları, sıcaklık toplamı (°C·gün, ekimden itibaren; tahıl taban 0, mısır taban 10 / üst 30):
# [gelişme başı, orta (tam örtü) başı, olgunlaşma başı, sezon sonu]. Bu tarlaların 2022–2026 arası ekim tarihi bilinen
# 48 sezonunun uydu eğrisinden ayarlandı (yukarıdaki gün sayıları yalnızca sıcaklık hesabı yapılamazsa kullanılır).
EVRE_GDD = {"bugday": [350, 1000, 1650, 2250], "arpa": [350, 950, 1550, 2150], "misir": [250, 700, 1400, 1800]}

# Silajlık tahılda biçim zamanı (tane süt olum sonu – yumuşak hamur olum). Bu tarlaların 2023–2026 uydu eğrilerinde
# Kasım ekiminde yeşillik Nisan sonuna kadar sürüyor, 5–13 Mayıs'ta sararma hızlanıyor; Aralık ekiminde de aynı takvim
# günleri (gün uzunluğu etkisi). Bu yüzden sıcaklık toplamı + takvim sınırı birlikte: (°C·gün, en erken, en geç başlangıç).
SILAJ_BICIM = {"bugday": (1850, (4, 25), (5, 5)), "arpa": (1750, (4, 20), (5, 1))}
SILAJ_SURE = 14        # biçim penceresinin uzunluğu, gün
SILAJ_SON_SU = 10      # pencereden bu kadar gün önce sulama kesilir (Utah State: ince dokulu toprakta geç hamurdan 14–21 gün önce)

# Toprağın metre başına tutabildiği kullanılabilir su (mm/m)
TOPRAK = {
    "kumlu": {"ad": "Kumlu", "su": 70},
    "tinli": {"ad": "Tınlı", "su": 150},
    "killi_tinli": {"ad": "Killi-tınlı", "su": 170},
    "killi": {"ad": "Killi", "su": 190},
}
VARSAYILAN_TOPRAK = "tinli"

# Kayıtta miktar yazılmazsa kullanılacak net sulama miktarı (mm)
VARSAYILAN_SULAMA_MM = {"salma": 70, "damla": 30}

SULAMA_ADI = {"salma": "Salma", "damla": "Yeraltı damla"}

# Uyarı eşikleri
YAKIN_GUN = 3          # bu kadar gün içinde sulama gerekecekse "yakın"
IZLE_GUN = 7           # bu kadar gün içinde gerekecekse "izle"
NDVI_DUSUS = 0.08      # iki temiz görüntü arası bu kadar düşüş uyarı verir
NDMI_DUSUS = 0.08
NDMI_MIN_NDVI = 0.50   # bundan seyrek örtüde NDMI yaprağı değil toprak yüzeyini gösterir
ZAYIF_ORAN = 0.15      # tarlanın bu oranı zayıfsa uyarı verir
TEMIZ_ORAN = 0.60      # tarlanın en az bu kadarı bulutsuz olmalı

GERIYE_GUN = 150       # ilk çalıştırmada kaç gün geriye bakılacak
SAKLANAN_RESIM = 60    # tarla başına saklanacak son görüntü sayısı

# ---- Bitki sağlığı ----
KLOROFIL_DUSUS = 0.05   # yeşillik yerindeyken NDRE bu kadar düşerse (sararma)
GERILEME_ORAN = 0.03    # tarlanın bu oranı geri kalanına göre belirgin gerilerse
GERILEME_HA = 0.2       # ... ve bu alan en az şu kadar hektarsa
SU_BIRIKINTISI = 0.02   # tarlanın bu oranında su görünürse
GERIDE = 0.12           # aynı dönem ekilen tarlalardan bu kadar NDVI geride kalırsa

# Don ve sıcak stresi eşikleri (°C), hava tahminindeki en düşük/en yüksek sıcaklığa göre
DON_MISIR = 0.0               # mısır her dönemde dona hassas
DON_TAHIL_ERKEN = -8.0        # buğday/arpa kardeşlenme dönemi dayanıklı
DON_TAHIL_HASSAS = -2.0       # sapa kalkma, başaklanma, çiçeklenme
SICAK_MISIR_CICEK = 35.0      # tepe püskülü / koçan püskülü döneminde
SICAK_MISIR = 38.0
SICAK_TAHIL_DOLUM = 33.0      # tane dolumu

# ---- Landsat ısıl (TVDI) ----
TVDI_STRES = 0.60       # bu ve üstü: su stresi
TVDI_HAFIF = 0.45       # bu ve üstü: hafif kuruluk
ISIL_MIN_NDVI = 0.35    # tarlada bundan az yeşillik varsa ısıl ölçüm toprağı gösterir, kullanılmaz
ISIL_MIN_KONTRAST = 4.0 # °C: görüntüde kuru ve ıslak kenar arası bundan azsa (kış, yağış sonrası) kullanılmaz
ISIL_GUN = 12           # en fazla bu kadar günlük ısıl görüntü değerlendirmeye girer

# ECOSTRESS (70 m, yerel 09–17 geçişleri): yüzey − hava sıcaklığı ve aynı geçişte yeşil komşu tarlalara göre fark (°C)
ECO_STRES = 4.0
ECO_HAFIF = 2.0
ECO_GORELI = 3.0
