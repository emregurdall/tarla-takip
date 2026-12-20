"""Telegram botu: düğmelerle gübre ve sulama kaydı, durum ve haftalık gübre listesi.

GitHub Actions'ta her saat başı (10:00–18:00) başlar ve yaklaşık 57 dakika mesaj bekler, yani bu saatlerde
mesajlara hemen cevap verir. Saat dışında yazılanlar ertesi sabah 10:00'da işlenir.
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

from . import gubre, telegram
from .gubre_ayar import TAKMA_AD, URUNLER as GU

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s", stream=sys.stdout)
log = logging.getLogger("bot")

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERI = os.path.join(KOK, "docs", "veri")
SONUC = os.path.join(KOK, "docs", "sonuc")
TZ = ZoneInfo("Europe/Istanbul")
SURE = int(os.environ.get("BOT_SURE", 57 * 60))

GUBRE_SIRA = ["ure", "amonyum_sulfat", "amonyum_nitrat", "can", "map", "dap", "g202000", "g151515",
              "potasyum_sulfat", "potasyum_nitrat", "cinko_sulfat", "borik_asit"]
KISA = {"ure": "Üre", "amonyum_sulfat": "Amonyum sülfat", "amonyum_nitrat": "Amonyum nitrat", "can": "CAN",
        "map": "MAP", "dap": "DAP", "g202000": "20.20.0", "g151515": "15.15.15", "potasyum_sulfat": "Potasyum sülfat",
        "potasyum_nitrat": "Potasyum nitrat", "cinko_sulfat": "Çinko sülfat", "borik_asit": "Borik asit"}
MIKTAR = [5, 7.5, 10, 13, 15, 18, 20, 25, 30]
MIKRO = [0.5, 1, 1.5, 2, 3]
MM = [20, 30, 40, 60, 80, 100]
VARS_MM = {"salma": 70, "damla": 30}
ANA_KLAVYE = {"keyboard": [[{"text": "🧪 Gübre kaydet"}, {"text": "💧 Sulama kaydet"}],
                           [{"text": "📅 Bu hafta gübre"}, {"text": "📋 Durum"}]],
              "resize_keyboard": True, "is_persistent": True}
KOMUTLAR = [("gubre", "Bu haftanın gübre önerileri"), ("kaydet", "Gübre kaydet"),
            ("sula", "Sulama kaydet"), ("durum", "Tüm tarlaların durumu")]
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

    # ---------- depo ----------
    def git(self, *args):
        return subprocess.run(["git", *args], cwd=KOK, check=True, capture_output=True, text=True)

    def tazele(self, zorla=False):
        if not zorla and time.time() - self.son_cekme < 30:
            return
        try:
            self.git("pull", "-q", "--rebase", "origin", "main")
        except Exception as e:
            log.warning("git pull: %s", getattr(e, "stderr", e))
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

    def tetikle(self):
        if not (self.repo and self.gh_token):
            return
        try:
            r = requests.post(f"https://api.github.com/repos/{self.repo}/actions/workflows/guncelle.yml/dispatches",
                              headers={"Authorization": f"Bearer {self.gh_token}", "Accept": "application/vnd.github+json"},
                              json={"ref": "main"}, timeout=30)
            log.info("Hesaplama tetiklendi: %s", r.status_code)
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
        baslik = "🧪 Hangi tarlaya gübre verdin?" if tur == "g" else "💧 Hangi tarlayı suladın?"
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
                "📅 <b>Bu hafta gübre</b>: tüm tarlaların bu haftaki gübre önerisi\n"
                "📋 <b>Durum</b>: tüm tarlaların su durumu\n\n"
                "Yazarak da olur: <code>gübre 70lik tamam</code>, <code>sula Evin Önü 60 dün</code>\n"
                "Bot 10:00–19:00 arası hemen cevap verir; dışında yazdıkların sabah işlenir."), ANA_KLAVYE)
        if n in ("/durum", "durum"):
            return telegram.gonder(self.token, cid, self.durum_metni(), ANA_KLAVYE)
        if n in ("/gubre", "bu hafta gubre", "haftalik gubre", "gubre listesi"):
            return telegram.gonder(self.token, cid, self.hafta_metni(), ANA_KLAVYE)
        if n in ("/kaydet", "gubre kaydet", "gubre", "gubre ver", "gubreledim"):
            return telegram.gonder(self.token, cid, *self.tarla_menusu("g"))
        if n in ("/sula", "sulama kaydet", "sula", "sulama", "suladim"):
            return telegram.gonder(self.token, cid, *self.tarla_menusu("s"))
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
        if p[0] in ("g", "s") and len(p) == 1:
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
        if self.chat_id and not self.durum.get("duyuru_dugme"):
            try:
                telegram.gonder(self.token, self.chat_id, (
                    "🆕 Bot artık düğmelerle çalışıyor. Aşağıdaki <b>🧪 Gübre kaydet</b> ya da <b>💧 Sulama kaydet</b> "
                    "düğmesine bas; tarlayı, gübreyi, miktarı ve günü seç. 10:00–19:00 arası hemen cevap verir."), ANA_KLAVYE)
                self.durum["duyuru_dugme"] = True
                yaz(os.path.join(SONUC, "bot_durum.json"), self.durum)
                self.gonder_depo([os.path.join(SONUC, "bot_durum.json")], "Bot: düğme duyurusu")
            except Exception as e:
                log.warning("Duyuru gönderilemedi: %s", e)
        bitis = time.time() + sure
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


def main():
    token = os.environ.get("TELEGRAM_TOKEN", "").strip()
    if not token:
        log.info("TELEGRAM_TOKEN yok; bot çalışmıyor")
        return
    Bot(token, os.environ.get("TELEGRAM_CHAT_ID", "").strip() or None, os.environ.get("GITHUB_REPOSITORY"),
        os.environ.get("GITHUB_TOKEN")).calis()


if __name__ == "__main__":
    main()
