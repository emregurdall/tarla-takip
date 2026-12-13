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
ZAYIF_ORAN = 0.15      # tarlanın bu oranı zayıfsa uyarı verir
TEMIZ_ORAN = 0.60      # tarlanın en az bu kadarı bulutsuz olmalı

GERIYE_GUN = 150       # ilk çalıştırmada kaç gün geriye bakılacak
SAKLANAN_RESIM = 60    # tarla başına saklanacak son görüntü sayısı
