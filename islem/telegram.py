"""Telegram botu: uyarı gönderir, 'sula ...' ve '/durum' mesajlarını okur."""
import datetime as dt
import logging
import re

import requests

log = logging.getLogger("telegram")
API = "https://api.telegram.org/bot{}/{}"


def _cagir(token, yontem, _sure=30, **params):
    r = requests.post(API.format(token, yontem), json=params, timeout=_sure)
    d = r.json()
    if not d.get("ok"):
        raise RuntimeError(f"Telegram {yontem}: {d.get('description')}")
    return d["result"]


def parcala(metin, sinir=3900):
    """Uzun mesajı satır sonlarından böler (HTML etiketi ortadan kesilirse Telegram mesajı reddeder)."""
    parcalar, simdi = [], ""
    for satir in metin.split("\n"):
        while len(satir) > sinir:  # tek satır bu kadar uzunsa etiketleri atıp böl
            satir = re.sub(r"<[^>]+>", "", satir)
            if len(satir) > sinir:
                parcalar += [x for x in (simdi, satir[:sinir]) if x]
                simdi, satir = "", satir[sinir:]
        if simdi and len(simdi) + 1 + len(satir) > sinir:
            parcalar.append(simdi)
            simdi = satir
        else:
            simdi = f"{simdi}\n{satir}" if simdi else satir
    return [x for x in parcalar + [simdi] if x.strip()]


def gonder(token, chat_id, metin, klavye=None):
    parcalar = parcala(metin)
    for k, parca in enumerate(parcalar):
        ek = {"reply_markup": klavye} if klavye and k == len(parcalar) - 1 else {}
        _cagir(token, "sendMessage", chat_id=chat_id, text=parca, parse_mode="HTML",
               disable_web_page_preview=True, **ek)


def duzenle(token, chat_id, mesaj_id, metin, klavye=None):
    try:
        _cagir(token, "editMessageText", chat_id=chat_id, message_id=mesaj_id, text=parcala(metin)[0], parse_mode="HTML",
               disable_web_page_preview=True, reply_markup=klavye or {"inline_keyboard": []})
    except RuntimeError as e:
        if "not modified" not in str(e):
            raise


def cevapla(token, sorgu_id, metin=None):
    try:
        _cagir(token, "answerCallbackQuery", callback_query_id=sorgu_id, **({"text": metin} if metin else {}))
    except Exception as e:  # süresi geçmiş sorgu: önemsiz
        log.info("answerCallbackQuery: %s", e)


def komutlari_ayarla(token, komutlar):
    _cagir(token, "setMyCommands", commands=[{"command": k, "description": a} for k, a in komutlar])


def guncellemeler(token, offset, bekle=0):
    return _cagir(token, "getUpdates", _sure=bekle + 30, offset=offset, timeout=bekle,
                  allowed_updates=["message", "callback_query"])


TR = str.maketrans("çğıöşüâîûÇĞİÖŞÜI", "cgiosuaiucgiosui")


def norm(s):
    return re.sub(r"\s+", " ", (s or "").translate(TR).lower()).strip()


def _tarih_coz(tok, bugun):
    if tok in ("bugun",):
        return bugun
    if tok in ("dun",):
        return bugun - dt.timedelta(days=1)
    if tok in ("evvelsi", "onceki"):
        return bugun - dt.timedelta(days=2)
    m = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})(?:[./-](\d{2,4}))?", tok)
    if m:
        g, a, y = int(m[1]), int(m[2]), m[3]
        y = int(y) + (2000 if y and len(y) == 2 else 0) if y else bugun.year
        try:
            t = dt.date(y, a, g)
        except ValueError:
            return None
        if not m[3] and t > bugun:
            t = dt.date(y - 1, a, g)
        return t
    return None


def _tarla_bul(kalan, alanlar):
    adaylar = sorted(((i, norm(a)) for i, a in alanlar), key=lambda x: -len(x[1]))
    for i, a in adaylar:
        if a and (kalan == a or kalan.startswith(a + " ")):
            return i, kalan[len(a):].strip()
    bulunan = [i for i, a in adaylar if a and a in kalan]
    if len(bulunan) == 1:
        return bulunan[0], kalan.replace(dict(adaylar)[bulunan[0]], " ").strip()
    return None, kalan


def sula_coz(metin, alanlar, bugun):
    """'sula tarla 3 60 dün' → (alan_id, mm, tarih) ya da hata metni.

    alanlar: [(id, ad)]
    """
    s = norm(metin)
    m = re.match(r"^/?(sula|suladim|sulandi|sulama)\b\s*(.*)$", s)
    if not m:
        return None
    secilen, kalan = _tarla_bul(m[2], alanlar)
    if not secilen:
        return "Hangi tarla? Tarla adını yaz. Örnek: sula " + (alanlar[0][1] if alanlar else "Tarla 1") + " 60 dün"
    mm, tarih = None, bugun
    for tok in kalan.replace("mm", " mm").split():
        t = _tarih_coz(tok, bugun)
        if t:
            tarih = t
        elif re.fullmatch(r"\d+([.,]\d+)?", tok):
            mm = float(tok.replace(",", "."))
    return secilen, mm, tarih


def gubre_coz(metin, alanlar, bugun, takma_ad):
    """'gübre 70lik üre 8 dün' ya da 'gübre 70lik tamam' →
    {'alan', 't', 'tamam': bool, 'urun', 'kg'} ya da hata metni; gübre mesajı değilse None.
    """
    s = norm(metin)
    m = re.match(r"^/?(gubre|gubreledim|gubrele|gubreleme)\b\s*(.*)$", s)
    if not m:
        return None
    secilen, kalan = _tarla_bul(m[2], alanlar)
    ornek = alanlar[0][1] if alanlar else "Tarla 1"
    if not secilen:
        if not m[2]:
            return "liste"
        return f"Hangi tarla? Örnek: <code>gübre {ornek} tamam</code> ya da <code>gübre {ornek} üre 10</code>"
    tarih, urun, kg = bugun, None, None
    for ad in sorted(takma_ad, key=len, reverse=True):
        if re.search(r"(^|\s)" + re.escape(ad) + r"(\s|$)", kalan):
            urun = takma_ad[ad]
            kalan = re.sub(r"(^|\s)" + re.escape(ad) + r"(\s|$)", " ", kalan, count=1)
            break
    tamam = False
    for tok in kalan.replace("kg", " ").replace("/da", " ").split():
        t = _tarih_coz(tok, bugun)
        if t:
            tarih = t
        elif re.fullmatch(r"\d+([.,]\d+)?", tok):
            kg = float(tok.replace(",", "."))
        elif tok in ("tamam", "verdim", "attim", "atildi", "verildi", "yapildi", "ok"):
            tamam = True
    if urun is None and not tamam:
        return (f"Gübreyi anlayamadım. Önerilen gübreyi verdiysen: <code>gübre {ornek} tamam</code>\n"
                f"Başka bir şey verdiysen: <code>gübre {ornek} üre 10</code> (kg/dekar; tarih isteğe bağlı: dün, 12.01)")
    if urun is not None and not kg:
        return "Kaç kg/dekar? Örnek: <code>gübre " + ornek + " üre 10</code>"
    return {"alan": secilen, "t": tarih, "tamam": urun is None, "urun": urun, "kg": kg}
