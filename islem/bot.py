"""Telegram botu: düğmelerle gübre ve sulama kaydı, durum ve haftalık gübre listesi.

GitHub Actions'ta sabah başlar, 19:00'a kadar arka arkaya iki-üç uzun çalışmayla mesaj bekler ve hemen cevap verir.
Saat dışında yazılanlar ertesi sabah işlenir. 10:00–18:00 arası her saat başı hesaplamayı (guncelle.yml) da başlatır:
GitHub'ın kendi zamanlayıcısı 40–80 dakika geç kalabiliyor.
Kayıtlar docs/sonuc/tg_gubreler.json ve tg_sulamalar.json'a yazılır, depoya gönderilir ve hesaplama
(guncelle.yml) yeniden başlatılır.

  python -m islem.bot
"""
import datetime as dt
import json
import logging
import os
import re
import subprocess
import sys
import time
from zoneinfo import ZoneInfo

import requests

from . import gubre, karne, telegram
from .gubre_ayar import TAKMA_AD, URUNLER as GU

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s", stream=sys.stdout)
log = logging.getLogger("bot")

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERI = os.path.join(KOK, "docs", "veri")
SONUC = os.path.join(KOK, "docs", "sonuc")
TZ = ZoneInfo("Europe/Istanbul")
SURE = int(os.environ.get("BOT_SURE", 330 * 60))  # en çok 5,5 saat (GitHub sınırı 6 saat)
BITIS_SAAT = 19

GUBRE_SIRA = ["ure", "amonyum_sulfat", "amonyum_nitrat", "can", "map", "dap", "g202000", "g151515",
              "potasyum_sulfat", "potasyum_nitrat", "cinko_sulfat", "borik_asit"]
KISA = {"ure": "Üre", "amonyum_sulfat": "Amonyum sülfat", "amonyum_nitrat": "Amonyum nitrat", "can": "CAN",
        "map": "MAP", "dap": "DAP", "g202000": "20.20.0", "g151515": "15.15.15", "potasyum_sulfat": "Potasyum sülfat",
        "potasyum_nitrat": "Potasyum nitrat", "cinko_sulfat": "Çinko sülfat", "borik_asit": "Borik asit"}
MIKTAR = [5, 7.5, 10, 13, 15, 18, 20, 25, 30]
MIKRO = [0.5, 1, 1.5, 2, 3]
MM = [20, 30, 40, 60, 80, 100]
VARS_MM = {"salma": 70, "damla": 30}
ANA_KLAVYE = {"keyboard": [[{"text": "🧪 Gübre kaydet"}, {"text": "💧 Sulama kaydet"}, {"text": "🌾 Hasat kaydet"}],
                           [{"text": "📅 Bu hafta gübre"}, {"text": "📋 Durum"}, {"text": "📊 Karne"}]],
              "resize_keyboard": True, "is_persistent": True}
KOMUTLAR = [("gubre", "Bu haftanın gübre önerileri"), ("kaydet", "Gübre kaydet"),
            ("sula", "Sulama kaydet"), ("hasat", "Hasat kaydet"), ("durum", "Tüm tarlaların durumu"),
            ("karne", "Sezon karnesi")]
URUN_ADI = {"bugday": "Buğday", "arpa": "Arpa", "misir": "Mısır"}
DURUM_ADI = {"acil": "🔴 Sulama zamanı", "yakin": "🟠 Sulama yaklaşıyor", "izle": "🟡 Bu hafta sulama",
             "iyi": "🟢 Su yeterli", "eksik": "⚪ Bilgi eksik", "sezon_disi": "⚪ Ekili değil"}
GUN_ADLARI = ["Bugün", "Dün", "Evvelsi gün", "3 gün önce"]


def kacis(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def sayi(x):
    return f"{x:g}".replace(".", ",")


def oku(yol, varsayilan):
    try:
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return varsayilan


def yaz(yol, veri):
    tmp = yol + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False, indent=1)
    os.replace(tmp, yol)


def ib(metin, veri):
    return {"text": metin, "callback_data": veri}


def satirla(dugmeler, n):
    return [dugmeler[i:i + n] for i in range(0, len(dugmeler), n)]


class Bot:
    def __init__(self, token, chat_id=None, repo=None, gh_token=None):
        self.token = token
        self.repo = repo
        self.gh_token = gh_token
        self.durum = oku(os.path.join(SONUC, "bot_durum.json"), {})
        self.chat_id = chat_id or oku(os.path.join(SONUC, "durum.json"), {}).get("chat_id") or self.durum.get("chat_id")
        self.bekleyen = {}
        self.son_cekme = 0
        self.tetik_zamani = None
        self.saatlik = None  # hesaplamanın en son denetlendiği saat
        self.kod = self.kod_surumu()

    # ---------- depo ----------
    def git(self, *args):
        return subprocess.run(["git", *args], cwd=KOK, check=True, capture_output=True, text=True)

    def kod_surumu(self):
        try:
            return self.git("rev-parse", "HEAD:islem").stdout.strip()
        except Exception:
            return None

    def tazele(self, zorla=False):
        if not zorla and time.time() - self.son_cekme < 30:
            return
        try:
            self.git("pull", "-q", "--rebase", "origin", "main")
        except Exception as e:
            log.warning("git pull: %s", getattr(e, "stderr", e))
            subprocess.run(["git", "rebase", "--abort"], cwd=KOK, capture_output=True)  # yarım kalan birleştirme her şeyi kilitler
        self.son_cekme = time.time()

    def gonder_depo(self, dosyalar, mesaj):
        self.git("add", *dosyalar)
        if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=KOK).returncode == 0:
            return
        self.git("commit", "-q", "-m", mesaj)
        for _ in range(5):
            try:
                self.git("push", "-q", "origin", "HEAD:main")
                return
            except subprocess.CalledProcessError:
                time.sleep(3)
                self.git("pull", "-q", "--rebase", "origin", "main")
        raise RuntimeError("Depoya gönderilemedi")

    def saat_basi(self):
        """10:00–18:59 arası her saat bir kez: o saat içinde hesaplama yapılmadıysa başlat."""
        simdi = dt.datetime.now(TZ)
        if not 10 <= simdi.hour < BITIS_SAAT or self.saatlik == simdi.hour:
            return
        self.saatlik = simdi.hour
        self.tazele(zorla=True)
        if self.hesap()[0].get("guncelleme", "")[:13] != simdi.strftime("%Y-%m-%dT%H"):
            self.tetikle()

    def tetikle(self, akis="guncelle.yml"):
        if not (self.repo and self.gh_token):
            return
        try:
            r = requests.post(f"https://api.github.com/repos/{self.repo}/actions/workflows/{akis}/dispatches",
                              headers={"Authorization": f"Bearer {self.gh_token}", "Accept": "application/vnd.github+json"},
                              json={"ref": "main"}, timeout=30)
            log.info("%s tetiklendi: %s", akis, r.status_code)
        except Exception as e:
            log.warning("Hesaplama tetiklenemedi: %s", e)

    def kayit_ekle(self, dosya, kayitlar, mesaj):
        yol = os.path.join(SONUC, dosya)
        self.tazele(zorla=True)
        liste = oku(yol, [])
        anahtar = {(k.get("u"), k.get("urun"), k.get("alan")) for k in liste if k.get("u")}
        yeni = [k for k in kayitlar if (k.get("u"), k.get("urun"), k.get("alan")) not in anahtar]
        if not yeni:
            return
        yaz(yol, liste + yeni)
        self.gonder_depo([yol], mesaj)
        self.tetik_zamani = time.time() + 20  # birkaç kayıt peş peşe gelirse tek hesaplama

    def son_kaydi_sil(self, dosya, aid):
        yol = os.path.join(SONUC, dosya)
        self.tazele(zorla=True)
        liste = oku(yol, [])
        idx = [i for i, k in enumerate(liste) if k.get("alan") == aid]
        if not idx:
            return []
        son_u = liste[idx[-1]].get("u")
        silinecek = [i for i in idx if son_u is not None and liste[i].get("u") == son_u] or [idx[-1]]
        silinen = [liste[i] for i in silinecek]
        yaz(yol, [k for i, k in enumerate(liste) if i not in silinecek])
        self.gonder_depo([yol], "Telegram: kayıt geri alındı")
        self.tetik_zamani = time.time() + 20
        return silinen

    # ---------- veri ----------
    def alanlar(self):
        fc = oku(os.path.join(VERI, "alanlar.geojson"), {"features": []})
        out = []
        for f in fc.get("features", []):
            p = f.get("properties") or {}
            aid = str(f.get("id") or p.get("id") or "")
            if aid:
                out.append({"id": aid, "ad": p.get("ad") or aid, "p": p})
        return out

    def hesap(self):
        v = oku(os.path.join(SONUC, "veri.json"), {})
        return v, {a["id"]: a for a in v.get("alanlar", [])}

    def alan(self, aid):
        return next((a for a in self.alanlar() if a["id"] == aid), None)

    # ---------- metinler ----------
    def durum_metni(self):
        v, _ = self.hesap()
        satirlar = [f"<b>Tüm tarlalar</b> · hesaplama {v.get('guncelleme', '')[11:16]}"]
        sira = {"acil": 0, "yakin": 1, "izle": 2, "iyi": 3, "eksik": 4, "sezon_disi": 5}
        for c in sorted(v.get("alanlar", []), key=lambda c: sira.get(c["durum"], 9)):
            ek = f" ({c['su']['gun_kaldi']} gün)" if c["durum"] in ("yakin", "izle") else ""
            temiz = [o for o in c.get("gozlem", []) if o.get("ndvi") is not None]
            nd = f" · NDVI {temiz[-1]['ndvi']:.2f}" if temiz else ""
            satirlar.append(f"{DURUM_ADI.get(c['durum'], c['durum'])}{ek} — {kacis(c['ad'])}{nd}")
        return "\n".join(satirlar)

    def hafta_metni(self):
        v, _ = self.hesap()
        satirlar = [f"🧪 <b>Gübre</b> · bu hafta (hesaplama {v.get('guncelleme', '')[11:16]})"]
        var = False
        for c in v.get("alanlar", []):
            if c.get("gubre"):
                var = True
                satirlar.append("")
                satirlar += gubre.satir(kacis(c["ad"]), c["gubre"])
        return "\n".join(satirlar) if var else "Şu an gübre planı olan ekili tarla yok."

    def oneri(self, aid):
        _, v = self.hesap()
        return ((v.get(aid) or {}).get("gubre") or {}).get("bu_hafta") or {}

    # ---------- menüler ----------
    def tarla_menusu(self, tur):
        _, v = self.hesap()
        dugmeler = []
        for a in self.alanlar():
            etiket = a["ad"]
            h = ((v.get(a["id"]) or {}).get("gubre") or {}).get("bu_hafta") or {}
            if tur == "g" and h.get("karar") == "uygula":
                etiket += f" · {dt.date.fromisoformat(h['gun']).strftime('%d.%m')}"
            dugmeler.append(ib(etiket, f"{tur}:{a['id']}"))
        baslik = {"g": "🧪 Hangi tarlaya gübre verdin?", "s": "💧 Hangi tarlayı suladın?", "h": "🌾 Hangi tarlayı hasat ettin?"}[tur]
        return baslik, {"inline_keyboard": satirla(dugmeler, 2) + [[ib("✖ Kapat", "x")]]}

    def tarih_menusu(self, onek, bugun):
        d = [ib(f"{GUN_ADLARI[i]} ({(bugun - dt.timedelta(days=i)).strftime('%d.%m')})", f"{onek}:{i}") for i in range(4)]
        return {"inline_keyboard": satirla(d, 2) + [[ib("✖ Kapat", "x")]]}

    def gubre_tarla(self, a):
        h = self.oneri(a["id"])
        metin = f"🧪 <b>{kacis(a['ad'])}</b>"
        satir = []
        if h.get("kalemler"):
            gun = f"{dt.date.fromisoformat(h['gun']).strftime('%d.%m')} " if h.get("gun") else ""
            ozet = ", ".join(f"{k['ad']} {sayi(k['kg_da'])} kg/da" for k in h["kalemler"])
            metin += f"\nÖneri: {gun}{kacis(ozet)}" + (" (bekle)" if h.get("karar") == "bekle" else "")
            satir.append([ib("✅ Önerileni verdim", f"g:{a['id']}:T")])
        metin += "\nVerdiğin gübreyi seç:"
        urunler = [ib(KISA[u], f"g:{a['id']}:{i}") for i, u in enumerate(GUBRE_SIRA)]
        alt = []
        if any(k.get("alan") == a["id"] for k in oku(os.path.join(SONUC, "tg_gubreler.json"), [])):
            alt.append(ib("🗑 Son kaydı sil", f"g:{a['id']}:S"))
        alt += [ib("← Tarlalar", "g"), ib("✖ Kapat", "x")]
        return metin, {"inline_keyboard": satir + satirla(urunler, 3) + [alt]}

    def miktar_menusu(self, a, i):
        u = GUBRE_SIRA[i]
        h = self.oneri(a["id"])
        onerilen = next((k["kg_da"] for k in h.get("kalemler", []) if k["urun"] == u), None)
        secenek = MIKRO if u in ("cinko_sulfat", "borik_asit") else MIKTAR
        d = [ib(f"{sayi(x)}", f"g:{a['id']}:{i}:{x:g}") for x in secenek if x != onerilen]
        ust = [[ib(f"★ {sayi(onerilen)} kg/da (öneri)", f"g:{a['id']}:{i}:{onerilen:g}")]] if onerilen else []
        metin = f"🧪 <b>{kacis(a['ad'])}</b> · {KISA[u]}\nDekara kaç kg verdin?"
        return metin, {"inline_keyboard": ust + satirla(d, 5) + [[ib("✏️ Başka miktar", f"g:{a['id']}:{i}:?")],
                                                               [ib("← Geri", f"g:{a['id']}"), ib("✖ Kapat", "x")]]}

    def mm_menusu(self, a):
        vm = VARS_MM.get(a["p"].get("sulama"), 50)
        d = [ib(f"{x} mm", f"s:{a['id']}:{x}") for x in MM]
        alt = []
        if any(k.get("alan") == a["id"] for k in oku(os.path.join(SONUC, "tg_sulamalar.json"), [])):
            alt.append(ib("🗑 Son kaydı sil", f"s:{a['id']}:S"))
        alt += [ib("← Tarlalar", "s"), ib("✖ Kapat", "x")]
        metin = f"💧 <b>{kacis(a['ad'])}</b>\nNe kadar su verdin? (bilmiyorsan varsayılan: {vm} mm)"
        return metin, {"inline_keyboard": [[ib(f"Varsayılan ({vm} mm)", f"s:{a['id']}:0")]] + satirla(d, 3)
                       + [[ib("✏️ Başka miktar", f"s:{a['id']}:?")], alt]}

    # ---------- kayıt ----------
    def gubre_kaydet(self, a, kalemler, tarih, u):
        kayit = [{"alan": a["id"], "t": tarih.isoformat(), "urun": urun, "kg": kg, "kaynak": "telegram", "u": u}
                 for urun, kg in kalemler]
        self.kayit_ekle("tg_gubreler.json", kayit, f"Telegram: {a['ad']} gübre {tarih.isoformat()}")
        return (f"✅ Gübre kaydedildi: <b>{kacis(a['ad'])}</b>, {tarih.strftime('%d.%m.%Y')}: "
                + ", ".join(f"{GU[urun]['ad']} {sayi(kg)} kg/da" for urun, kg in kalemler)
                + "\nÖneri birkaç dakika içinde yenilenir.")

    def sulama_kaydet(self, a, mm, tarih, u):
        self.kayit_ekle("tg_sulamalar.json", [{"alan": a["id"], "t": tarih.isoformat(), "mm": mm or None, "kaynak": "telegram", "u": u}],
                        f"Telegram: {a['ad']} sulama {tarih.isoformat()}")
        return (f"✅ Sulama kaydedildi: <b>{kacis(a['ad'])}</b>, {tarih.strftime('%d.%m.%Y')}"
                + (f", {sayi(mm)} mm" if mm else " (varsayılan miktar)") + "\nSu hesabı birkaç dakika içinde yenilenir.")

    def hasat_kaydet(self, a, tarih, ton, u, romork=None):
        p = a["p"]
        ekim = p.get("ekim") if p.get("ekim") and p["ekim"] < tarih.isoformat() else None
        kayit = {"alan": a["id"], "t": tarih.isoformat(), "urun": p.get("urun") if ekim else None, "ekim": ekim,
                 "ton": ton, "kaynak": "telegram", "u": u}
        if romork:
            kayit["romork"] = romork
        self.tazele(zorla=True)
        yol_h = os.path.join(SONUC, "tg_hasatlar.json")
        liste = oku(yol_h, [])
        if any(k.get("u") == u for k in liste):
            return "Bu hasat zaten kaydedildi."
        yaz(yol_h, liste + [kayit])
        dosyalar = [yol_h]
        if ekim:  # tarlanın sezonunu kapat (su ve gübre takibi durur)
            yol_a = os.path.join(VERI, "alanlar.geojson")
            fc = oku(yol_a, {"features": []})
            for f in fc.get("features", []):
                if str(f.get("id") or (f.get("properties") or {}).get("id")) == a["id"]:
                    f["properties"]["hasat"] = tarih.isoformat()
            yaz(yol_a, fc)
            dosyalar.append(yol_a)
        self.gonder_depo(dosyalar, f"Telegram: {a['ad']} hasat {tarih.isoformat()}")
        self.tetik_zamani = time.time() + 20
        _, v = self.hesap()
        dekar = (v.get(a["id"]) or {}).get("dekar")
        metin = f"✅ Hasat kaydedildi: <b>{kacis(a['ad'])}</b>, {tarih.strftime('%d.%m.%Y')}"
        if kayit["urun"]:
            metin += f", {URUN_ADI.get(kayit['urun'], kayit['urun'])}"
        if ton:
            metin += f", {sayi(ton)} ton" + (f" ({sayi(round(ton / dekar, 2))} ton/da)" if dekar else "")
        once = [k for k in oku(os.path.join(SONUC, "tg_hasatlar.json"), []) + oku(os.path.join(VERI, "hasatlar.json"), [])
                if k.get("alan") == a["id"] and k.get("ton") and k.get("u") != u and k.get("urun") == kayit["urun"]]
        if once and dekar:
            metin += "\nÖnceki hasatlar: " + ", ".join(
                f"{k['t'][:4]}: {sayi(round(k['ton'] / dekar, 2))} ton/da" for k in sorted(once, key=lambda k: k["t"])[-5:])
        if ekim:
            metin += "\nBu tarlanın su ve gübre takibi durdu. Yeni ekimde ürünü ve ekim tarihini gir."
        return metin

    def karne_metni(self, ad=""):
        liste = list(oku(os.path.join(SONUC, "karneler.json"), {}).values())
        if not ad:
            return karne.ozet(liste, kacis)
        aid, _ = telegram._tarla_bul(ad, [(a["id"], a["ad"]) for a in self.alanlar()])
        k = sorted([k for k in liste if k["alan"] == aid], key=lambda k: k["ekim"])
        if not aid:
            return "Bu tarlayı bulamadım. Örnek: karne 70lik"
        return karne.metin(k[-1], kacis) if k else "Bu tarlanın karnesi yok; ürün ve ekim tarihi girilince oluşur."

    def bos_kaydet(self, a, bugun):
        if a["p"].get("urun") and a["p"].get("ekim") and not (a["p"].get("hasat") or "") > a["p"]["ekim"]:
            return f"{kacis(a['ad'])} kayıtta ekili görünüyor. Hasat ettiysen 🌾 Hasat kaydet'i kullan."
        self.tazele(zorla=True)
        yol_a = os.path.join(VERI, "alanlar.geojson")
        fc = oku(yol_a, {"features": []})
        for f in fc.get("features", []):
            if str(f.get("id") or (f.get("properties") or {}).get("id")) == a["id"]:
                f["properties"]["bos"] = bugun.isoformat()
        yaz(yol_a, fc)
        self.gonder_depo([yol_a], f"Telegram: {a['ad']} boş")
        self.tetik_zamani = time.time() + 20
        return f"✅ {kacis(a['ad'])} boş olarak kaydedildi. Yeşerirse yabancı ot sayılır, 6 ay sormam."

    def toprak_kaydet(self, a, secim, olay, bugun, u):
        self.kayit_ekle("tg_toprak.json", [{"alan": a["id"], "t": bugun.isoformat(), "secim": secim, "olay": olay,
                                            "kaynak": "telegram", "u": u}], f"Telegram: {a['ad']} toprak gözlemi")
        ad = kacis(a["ad"])
        if secim == "b":
            return f"Tamam. {ad} için yarın tekrar soracağım."
        if secim == "i":
            return (f"✅ {ad}: toprak ıslak. Uydudaki stres büyük olasılıkla fazla sudan: kökler havasız kalınca su alamaz. "
                    "5 gün susuzluk uyarısı gönderilmeyecek.\nÖneri: su birikiyorsa çıkış yolu aç (karık, drenaj), "
                    "damla tarlada sulamayı ve gübrelemeyi toprak tavına gelene kadar ertele, tarlaya ağır makineyle girme.")
        if secim == "n":
            return (f"✅ {ad}: toprak normal nemli. Stresin sebebi su gibi görünmüyor; 5 gün susuzluk uyarısı gönderilmeyecek.\n"
                    "Yapraklara bak: sararmanın deseni (alttan mı, lekeli mi, tarlanın bir kısmında mı), pas ya da leke, "
                    "kökte çürüme ya da zararlı. Azot eksikliği de benzer görünür.")
        # kuru: su hesabı düzeltilir; bu sezon tekrarsa su tutma değeri %10 düşürülür (en fazla %30)
        p = a["p"]
        onceki = [r for r in oku(os.path.join(SONUC, "tg_toprak.json"), [])
                  if r.get("alan") == a["id"] and r.get("secim") == "k" and r.get("u") != u and p.get("ekim") and r["t"] >= p["ekim"]]
        metin = (f"✅ {ad}: toprak kuru. Su hesabı bugünden itibaren düzeltildi; tarla \"sulama zamanı\" durumuna geçiyor. "
                 "Suladığında kaydetmeyi unutma.")
        if onceki:
            eski = float(p.get("su_tutma_carpan") or 1.0)
            yeni = round(max(0.7, eski * 0.9), 2)
            if yeni < eski:
                yol_a = os.path.join(VERI, "alanlar.geojson")
                fc = oku(yol_a, {"features": []})
                for f in fc.get("features", []):
                    if str(f.get("id") or (f.get("properties") or {}).get("id")) == a["id"]:
                        f["properties"]["su_tutma_carpan"] = yeni
                yaz(yol_a, fc)
                self.gonder_depo([yol_a], f"Telegram: {a['ad']} su tutma düzeltmesi {yeni}")
                metin += (f"\nBu sezon ikinci kez \"kuru\" dedin: toprak hesaplanandan az su tutuyor. Su tutma değeri "
                          f"%{round((1 - yeni) * 100)} düşürüldü. İstersen sitede tarla bilgilerinden geri alabilirsin.")
            else:
                metin += "\nSu tutma değeri zaten en fazla düzeltmede (%30); sorun sürerse damla hatlarını ve sulama süresini kontrol et."
        return metin

    # ---------- olaylar ----------
    def isle(self, up):
        if "callback_query" in up:
            return self.dugme(up["callback_query"], up["update_id"])
        msg = up.get("message") or {}
        cid = (msg.get("chat") or {}).get("id")
        if cid is None:
            return
        if not self.chat_id:
            self.chat_id = cid
            self.durum["chat_id"] = cid
            yaz(os.path.join(SONUC, "bot_durum.json"), self.durum)
            self.gonder_depo([os.path.join(SONUC, "bot_durum.json")], "Telegram sohbeti bağlandı")
        if str(cid) != str(self.chat_id):
            return
        metin = msg.get("text") or ""
        gun = dt.datetime.fromtimestamp(msg.get("date", time.time()), TZ).date()
        n = re.sub(r"[^\w\s/.,:-]", "", telegram.norm(metin)).strip()
        self.tazele()
        bek = self.bekleyen.pop(cid, None)
        if bek and bek[0] == "h":
            a = self.alan(bek[1])
            t = dt.date.fromisoformat(bek[2])
            m = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*(ton|t)?", n)
            r = re.fullmatch(r"(\d+)\s*romork\s*(?:x|\*)?\s*(\d+(?:[.,]\d+)?)?\s*(ton|t)?", n)
            if n in ("yok", "bilmiyorum", "bilinmiyor", "-"):
                return telegram.gonder(self.token, cid, self.hasat_kaydet(a, t, None, up["update_id"]))
            if r and r[2]:
                adet, birim = int(r[1]), float(r[2].replace(",", "."))
                return telegram.gonder(self.token, cid, self.hasat_kaydet(a, t, round(adet * birim, 1), up["update_id"], adet))
            if r:
                self.bekleyen[cid] = ("hr", a["id"], bek[2], int(r[1]))
                return telegram.gonder(self.token, cid, f"{r[1]} römork. Bir römork ortalama kaç ton? Sayıyı yaz.")
            if m:
                return telegram.gonder(self.token, cid, self.hasat_kaydet(a, t, float(m[1].replace(",", ".")), up["update_id"]))
            if re.search(r"\d", n):  # sayı var ama anlaşılmadı: tekrar sor
                self.bekleyen[cid] = bek
                return telegram.gonder(self.token, cid, "Anlayamadım. Toplam tonu yaz (örn. <code>520</code>) ya da römorkla "
                                       "(örn. <code>58 römork 9</code>). Bilmiyorsan <code>yok</code> yaz.")
            # başka bir komut yazıldı: hasat beklemesini bırak, komutu işle
        if bek and bek[0] == "y" and re.fullmatch(r"\d+([.,]\d+)?", n):
            mm = float(n.replace(",", "."))
            if not 0 <= mm <= 400:
                self.bekleyen[cid] = bek
                return telegram.gonder(self.token, cid, "0–400 mm arasında bir sayı yaz.")
            self.kayit_ekle("tg_yagis.json", [{"t": bek[1], "mm": mm, "kaynak": "telegram", "u": up["update_id"]}],
                            f"Telegram: {bek[1]} yağış {mm:g} mm")
            return telegram.gonder(self.token, cid, f"✅ {bek[1][8:10]}.{bek[1][5:7]} için {sayi(mm)} mm kaydedildi; su hesabı birkaç dakika içinde yenilenir.")
        if bek and bek[0] == "hr" and re.fullmatch(r"\d+([.,]\d+)?", n):
            a = self.alan(bek[1])
            birim = float(n.replace(",", "."))
            return telegram.gonder(self.token, cid, self.hasat_kaydet(a, dt.date.fromisoformat(bek[2]), round(bek[3] * birim, 1),
                                                                      up["update_id"], bek[3]))
        if bek and re.fullmatch(r"\d+([.,]\d+)?", n):
            x = float(n.replace(",", "."))
            a = self.alan(bek[1])
            if bek[0] == "g":
                if not 0 < x <= 200:
                    return telegram.gonder(self.token, cid, "Miktar 0–200 kg/da arasında olmalı.")
                return telegram.gonder(self.token, cid, f"🧪 <b>{kacis(a['ad'])}</b> · {KISA[GUBRE_SIRA[bek[2]]]} {sayi(x)} kg/da\nNe zaman verdin?",
                                       self.tarih_menusu(f"g:{a['id']}:{bek[2]}:{x:g}", gun))
            if not 0 < x <= 300:
                return telegram.gonder(self.token, cid, "Miktar 1–300 mm arasında olmalı.")
            return telegram.gonder(self.token, cid, f"💧 <b>{kacis(a['ad'])}</b> · {sayi(x)} mm\nNe zaman suladın?",
                                   self.tarih_menusu(f"s:{a['id']}:{x:g}", gun))
        if n.startswith("/start") or n in ("menu", "/menu", "/yardim", "yardim"):
            return telegram.gonder(self.token, cid, (
                "Merhaba! Tarla takip botu.\n\n"
                "Aşağıdaki düğmelerle kayıt yapabilirsin:\n"
                "🧪 <b>Gübre kaydet</b>: tarla → gübre → miktar → gün\n"
                "💧 <b>Sulama kaydet</b>: tarla → miktar → gün\n"
                "🌾 <b>Hasat kaydet</b>: tarla → gün → toplam ton (ya da römork sayısı)\n"
                "📅 <b>Bu hafta gübre</b>: tüm tarlaların bu haftaki gübre önerisi\n"
                "📋 <b>Durum</b>: tüm tarlaların su durumu\n"
                "📊 <b>Karne</b>: sezon karşılaştırması; tek tarla için <code>karne 70lik</code>\n\n"
                "Yazarak da olur: <code>gübre 70lik tamam</code>, <code>sula Evin Önü 60 dün</code>\n"
                "Bot 10:00–19:00 arası hemen cevap verir; dışında yazdıkların sabah işlenir."), ANA_KLAVYE)
        if n in ("/durum", "durum"):
            return telegram.gonder(self.token, cid, self.durum_metni(), ANA_KLAVYE)
        if n.startswith(("/karne", "karne")):
            return telegram.gonder(self.token, cid, self.karne_metni(re.sub(r"^/?karne\S*\s*", "", n)), ANA_KLAVYE)
        m = re.match(r"^(.+?) bos$", n)
        if m:
            aid, _ = telegram._tarla_bul(m[1], [(a["id"], a["ad"]) for a in self.alanlar()])
            if aid:
                return telegram.gonder(self.token, cid, self.bos_kaydet(self.alan(aid), gun), ANA_KLAVYE)
        if n in ("/gubre", "bu hafta gubre", "haftalik gubre", "gubre listesi"):
            return telegram.gonder(self.token, cid, self.hafta_metni(), ANA_KLAVYE)
        if n in ("/kaydet", "gubre kaydet", "gubre", "gubre ver", "gubreledim"):
            return telegram.gonder(self.token, cid, *self.tarla_menusu("g"))
        if n in ("/sula", "sulama kaydet", "sula", "sulama", "suladim"):
            return telegram.gonder(self.token, cid, *self.tarla_menusu("s"))
        if n in ("/hasat", "hasat kaydet", "hasat"):
            return telegram.gonder(self.token, cid, *self.tarla_menusu("h"))
        alanlar = [(a["id"], a["ad"]) for a in self.alanlar()]
        g = telegram.gubre_coz(metin, alanlar, gun, TAKMA_AD)
        if g is not None:
            if g == "liste":
                return telegram.gonder(self.token, cid, *self.tarla_menusu("g"))
            if isinstance(g, str):
                return telegram.gonder(self.token, cid, g)
            a = self.alan(g["alan"])
            if g["tamam"]:
                h = self.oneri(a["id"])
                if not h.get("kalemler"):
                    return telegram.gonder(self.token, cid, f"<b>{kacis(a['ad'])}</b> için şu an önerilen gübre yok. "
                                           "Ne verdiysen 🧪 Gübre kaydet düğmesiyle seç.")
                kal = [(k["urun"], k["kg_da"]) for k in h["kalemler"]]
            else:
                kal = [(g["urun"], g["kg"])]
            return telegram.gonder(self.token, cid, self.gubre_kaydet(a, kal, g["t"], up["update_id"]))
        r = telegram.sula_coz(metin, alanlar, gun)
        if r is not None:
            if isinstance(r, str):
                return telegram.gonder(self.token, cid, r)
            aid, mm, t = r
            return telegram.gonder(self.token, cid, self.sulama_kaydet(self.alan(aid), mm, t, up["update_id"]))
        telegram.gonder(self.token, cid, "Anlayamadım. Aşağıdaki düğmeleri kullanabilirsin.", ANA_KLAVYE)

    def dugme(self, q, uid):
        cid = ((q.get("message") or {}).get("chat") or {}).get("id")
        mid = (q.get("message") or {}).get("message_id")
        telegram.cevapla(self.token, q["id"])
        if cid is None or str(cid) != str(self.chat_id):
            return
        self.tazele()
        bugun = dt.datetime.now(TZ).date()
        p = (q.get("data") or "").split(":")

        def goster(metin, klavye=None):
            telegram.duzenle(self.token, cid, mid, metin, klavye)

        if p[0] == "x":
            return goster("Kapatıldı.")
        if p[0] == "k":  # toprak sorusu: k:<alan>:<k|i|n|b>:<olay tarihi>
            a = self.alan(p[1])
            if not a:
                return goster("Bu tarla bulunamadı.")
            return goster(self.toprak_kaydet(a, p[2], p[3] if len(p) > 3 else None, bugun, uid))
        if p[0] == "l":  # yaprak örneği: l:<alan>:<dönem>:<a|y>
            a = self.alan(p[1])
            if not a:
                return goster("Bu tarla bulunamadı.")
            alindi = p[3] == "a"
            self.kayit_ekle("tg_yaprak.json", [{"alan": a["id"], "t": bugun.isoformat(), "donem": p[2], "secim": "alindi" if alindi else "yok",
                                                "kaynak": "telegram", "u": uid}], f"Telegram: {a['ad']} yaprak örneği")
            # mesajda başka tarlalar da olabilir: yalnızca cevaplanan tarlanın düğmelerini kaldır
            msg = q.get("message") or {}
            kalan = [s for s in (msg.get("reply_markup") or {}).get("inline_keyboard", [])
                     if not any((d.get("callback_data") or "").startswith(f"l:{a['id']}:{p[2]}:") for d in s)]
            telegram.duzenle(self.token, cid, mid, kacis(msg.get("text") or "🍃 Yaprak örneği"), {"inline_keyboard": kalan})
            return telegram.gonder(self.token, cid, f"✅ <b>{kacis(a['ad'])}</b>: " + (
                "örnek alındı. Sonuç gelince sitede Kaydet → Yaprak analizi bölümünden gir; gübre dozu ona göre ayarlanır."
                if alindi else "bu dönem için yaprak analizi hatırlatması kapatıldı."))
        if p[0] == "y":  # yağış sorusu: y:<tarih>:<u|m|o|b|?>
            t = p[1]
            if p[2] == "?":
                self.bekleyen[cid] = ("y", t)
                return goster(f"🌧 {t[8:10]}.{t[5:7]} için ölçtüğün yağışı mm olarak yaz (örn. 35).")
            adi = {"u": "uydunun ölçtüğü miktar", "m": "hava modelinin miktarı", "o": "ikisinin ortalaması",
                   "b": "ikisinin ortalaması (bilinmiyor)"}[p[2]]
            self.kayit_ekle("tg_yagis.json", [{"t": t, "secim": p[2], "kaynak": "telegram", "u": uid}], f"Telegram: {t} yağış cevabı")
            return goster(f"✅ Teşekkürler. {t[8:10]}.{t[5:7]} için {adi} kullanılacak; su hesabı birkaç dakika içinde yenilenir.")
        if p[0] in ("g", "s", "h") and len(p) == 1:
            return goster(*self.tarla_menusu(p[0]))
        a = self.alan(p[1])
        if not a:
            return goster("Bu tarla bulunamadı (silinmiş olabilir).")
        if p[0] == "g":
            if len(p) == 2:
                return goster(*self.gubre_tarla(a))
            if p[2] == "S":
                sil = self.son_kaydi_sil("tg_gubreler.json", a["id"])
                if not sil:
                    return goster("Silinecek Telegram kaydı yok.")
                return goster(f"🗑 Silindi: <b>{kacis(a['ad'])}</b>, {dt.date.fromisoformat(sil[0]['t']).strftime('%d.%m.%Y')}: "
                              + ", ".join(f"{GU[k['urun']]['ad']} {sayi(k['kg'])} kg/da" for k in sil))
            if p[2] == "T":
                h = self.oneri(a["id"])
                if not h.get("kalemler"):
                    return goster("Şu an önerilen gübre yok.")
                if len(p) == 3:
                    ozet = ", ".join(f"{k['ad']} {sayi(k['kg_da'])} kg/da" for k in h["kalemler"])
                    return goster(f"🧪 <b>{kacis(a['ad'])}</b> · {kacis(ozet)}\nNe zaman verdin?", self.tarih_menusu(f"g:{a['id']}:T", bugun))
                t = bugun - dt.timedelta(days=int(p[3]))
                return goster(self.gubre_kaydet(a, [(k["urun"], k["kg_da"]) for k in h["kalemler"]], t, uid))
            i = int(p[2])
            if len(p) == 3:
                return goster(*self.miktar_menusu(a, i))
            if p[3] == "?":
                self.bekleyen[cid] = ("g", a["id"], i)
                return goster(f"🧪 <b>{kacis(a['ad'])}</b> · {KISA[GUBRE_SIRA[i]]}\nDekara kaç kg verdin? Sayıyı yaz (örn. 12,5).")
            kg = float(p[3])
            if len(p) == 4:
                return goster(f"🧪 <b>{kacis(a['ad'])}</b> · {KISA[GUBRE_SIRA[i]]} {sayi(kg)} kg/da\nNe zaman verdin?",
                              self.tarih_menusu(f"g:{a['id']}:{i}:{p[3]}", bugun))
            t = bugun - dt.timedelta(days=int(p[4]))
            return goster(self.gubre_kaydet(a, [(GUBRE_SIRA[i], kg)], t, uid))
        if p[0] == "h":
            urun = URUN_ADI.get(a["p"].get("urun"), "")
            if len(p) == 2:
                d = [ib(f"{GUN_ADLARI[i]} ({(bugun - dt.timedelta(days=i)).strftime('%d.%m')})", f"h:{a['id']}:{i}") for i in range(4)]
                return goster(f"🌾 <b>{kacis(a['ad'])}</b>" + (f" · {urun}" if urun else "") + "\nHasat ne zaman bitti? "
                              "(Daha eski bir tarih için sitedeki Hasat bölümünü kullan.)",
                              {"inline_keyboard": satirla(d, 2) + [[ib("← Tarlalar", "h"), ib("✖ Kapat", "x")]]})
            t = bugun - dt.timedelta(days=int(p[2]))
            self.bekleyen[cid] = ("h", a["id"], t.isoformat())
            return goster(f"🌾 <b>{kacis(a['ad'])}</b> · {t.strftime('%d.%m.%Y')}\nToplam kaç ton çıktı? Sayıyı yaz (örn. <code>520</code>).\n"
                          "Kantar yoksa römorkla yazabilirsin: <code>58 römork 9</code> (58 römork, römork başı 9 ton).\n"
                          "Bilmiyorsan <code>yok</code> yaz.")
        if p[0] == "s":
            if len(p) == 2:
                return goster(*self.mm_menusu(a))
            if p[2] == "S":
                sil = self.son_kaydi_sil("tg_sulamalar.json", a["id"])
                if not sil:
                    return goster("Silinecek Telegram kaydı yok.")
                return goster(f"🗑 Silindi: <b>{kacis(a['ad'])}</b> sulama {dt.date.fromisoformat(sil[0]['t']).strftime('%d.%m.%Y')}")
            if p[2] == "?":
                self.bekleyen[cid] = ("s", a["id"])
                return goster(f"💧 <b>{kacis(a['ad'])}</b>\nKaç mm su verdin? Sayıyı yaz.")
            mm = float(p[2])
            if len(p) == 3:
                ne = f"{sayi(mm)} mm" if mm else "varsayılan miktar"
                return goster(f"💧 <b>{kacis(a['ad'])}</b> · {ne}\nNe zaman suladın?", self.tarih_menusu(f"s:{a['id']}:{p[2]}", bugun))
            t = bugun - dt.timedelta(days=int(p[3]))
            return goster(self.sulama_kaydet(a, mm, t, uid))

    # ---------- döngü ----------
    def calis(self, sure=SURE):
        try:
            telegram.komutlari_ayarla(self.token, KOMUTLAR)
        except Exception as e:
            log.warning("Komutlar ayarlanamadı: %s", e)
        if self.chat_id and not self.durum.get("duyuru_hasat"):
            try:
                telegram.gonder(self.token, self.chat_id, (
                    "🆕 Yeni düğme: <b>🌾 Hasat kaydet</b>. Tarlayı ve günü seç, toplam tonu yaz "
                    "(kantar yoksa <code>58 römork 9</code> gibi). Eski yılların hasatlarını sitedeki Hasatlar bölümünden girebilirsin."),
                    ANA_KLAVYE)
                self.durum["duyuru_hasat"] = True
                yaz(os.path.join(SONUC, "bot_durum.json"), self.durum)
                self.gonder_depo([os.path.join(SONUC, "bot_durum.json")], "Bot: düğme duyurusu")
            except Exception as e:
                log.warning("Duyuru gönderilemedi: %s", e)
        simdi = dt.datetime.now(TZ)
        gun_sonu = simdi.replace(hour=BITIS_SAAT, minute=0, second=0, microsecond=0).timestamp()
        bitis = time.time() + sure
        if "BOT_SURE" not in os.environ:
            bitis = max(min(bitis, gun_sonu), time.time() + 60)  # 19:00'dan sonra başladıysa bekleyenleri işleyip çık
        yenile = False
        offset = 0
        while time.time() < bitis:
            bekle = int(max(1, min(50, bitis - time.time())))
            try:
                ups = telegram.guncellemeler(self.token, offset, bekle)
            except Exception as e:
                log.warning("getUpdates: %s", e)
                time.sleep(5)
                ups = []
            for up in ups:
                offset = up["update_id"] + 1
                try:
                    self.isle(up)
                except Exception as e:
                    log.exception("Mesaj işlenemedi: %s", e)
                    cid = ((up.get("message") or up.get("callback_query", {}).get("message") or {}).get("chat") or {}).get("id")
                    if cid and str(cid) == str(self.chat_id):
                        try:
                            telegram.gonder(self.token, cid, "⚠️ Bir hata oldu, kayıt yapılamadı. Biraz sonra tekrar dene.")
                        except Exception:
                            pass
            self.saat_basi()
            if self.kod and self.kod_surumu() != self.kod and not self.bekleyen:
                log.info("Program güncellendi; bot yeni sürümle yeniden başlıyor")
                yenile = True
                break
            if self.tetik_zamani and time.time() >= self.tetik_zamani:
                self.tetik_zamani = None
                self.tetikle()
        if offset:
            try:
                telegram.guncellemeler(self.token, offset, 0)  # işlenenleri onayla
            except Exception:
                pass
        if self.tetik_zamani:
            self.tetikle()
        if yenile or (time.time() < gun_sonu - 300 and "BOT_SURE" not in os.environ):  # gün bitmeden süre dolduysa devam et
            self.tetikle("bot.yml")


def main():
    token = os.environ.get("TELEGRAM_TOKEN", "").strip()
    if not token:
        log.info("TELEGRAM_TOKEN yok; bot çalışmıyor")
        return
    Bot(token, os.environ.get("TELEGRAM_CHAT_ID", "").strip() or None, os.environ.get("GITHUB_REPOSITORY"),
        os.environ.get("GITHUB_TOKEN")).calis()


if __name__ == "__main__":
    main()
