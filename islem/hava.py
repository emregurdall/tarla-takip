"""Open-Meteo'dan günlük referans buharlaşma (ET0, FAO Penman-Monteith) ve yağış."""
import datetime as dt
import logging

import requests

log = logging.getLogger("hava")

TAHMIN = "https://api.open-meteo.com/v1/forecast"
ARSIV = "https://archive-api.open-meteo.com/v1/archive"
ALANLAR = "et0_fao_evapotranspiration,precipitation_sum,temperature_2m_min,temperature_2m_max,wind_speed_10m_max"


def _cek(url, params):
    r = requests.get(url, params=params, timeout=60)
    r.raise_for_status()
    r_json = r.json()
    d = r_json["daily"]
    out = {}
    tmin = d.get("temperature_2m_min") or [None] * len(d["time"])
    tmax = d.get("temperature_2m_max") or [None] * len(d["time"])
    ruz = d.get("wind_speed_10m_max") or [None] * len(d["time"])
    for t, e, p, n, x, r in zip(d["time"], d["et0_fao_evapotranspiration"], d["precipitation_sum"], tmin, tmax, ruz):
        if e is None:
            continue
        out[t] = {"et0": round(float(e), 2), "p": round(float(p or 0), 1)}
        if n is not None:
            out[t]["tmin"] = round(float(n), 1)
        if x is not None:
            out[t]["tmax"] = round(float(x), 1)
        if r is not None:
            out[t]["ruzgar"] = round(float(r))
    h = r_json.get("hourly")
    if h:  # saatlik rüzgar, hamle, yağış (dron uçuş penceresi için)
        for zaman, w, g, p in zip(h["time"], h.get("wind_speed_10m") or [], h.get("wind_gusts_10m") or [], h.get("precipitation") or []):
            gun = out.get(zaman[:10])
            if gun is not None:
                gun.setdefault("saat", [None] * 24)[int(zaman[11:13])] = [
                    None if w is None else round(float(w)), None if g is None else round(float(g)), round(float(p or 0), 1)]
    return out


_denenen = set()  # bu çalışmada başarısız denenen (konum, gün)


def saatlik_sicaklik(lat, lon, zaman_utc, onbellek):
    """Belirli bir andaki 2 m hava sıcaklığı (°C), saatlik veriden ara değerle. Hata olursa None."""
    key = anahtar(lat, lon)
    gun = zaman_utc.date()
    depo = onbellek.setdefault("_saatlik", {}).setdefault(key, {})
    if gun.isoformat() not in depo and (key, gun) not in _denenen:
        _denenen.add((key, gun))
        bugun = dt.datetime.now(dt.timezone.utc).date()
        # Son 90 gün tahmin servisinden tek istekte (hızlı); daha eskisi arşivden 60 günlük parça halinde
        if (bugun - gun).days <= 88:
            url, params = TAHMIN, {"past_days": 92, "forecast_days": 1}
        else:
            son = min(gun + dt.timedelta(days=45), bugun - dt.timedelta(days=88))
            url, params = ARSIV, {"start_date": (gun - dt.timedelta(days=15)).isoformat(), "end_date": son.isoformat()}
        params.update({"latitude": round(lat, 2), "longitude": round(lon, 2), "hourly": "temperature_2m", "timezone": "GMT"})
        try:
            r = requests.get(url, params=params, timeout=40)
            r.raise_for_status()
            h = r.json()["hourly"]
            gunluk_s = {}
            for t, v in zip(h["time"], h["temperature_2m"]):
                gunluk_s.setdefault(t[:10], []).append(v)
            for g, v in gunluk_s.items():
                if len(v) == 24 and all(x is not None for x in v) and g < bugun.isoformat():
                    depo[g] = [round(float(x), 1) for x in v]
        except Exception as e:
            log.warning("Saatlik sıcaklık alınamadı (%s %s): %s", key, gun, e)
    if gun.isoformat() not in depo:
        return None
    s = depo[gun.isoformat()]
    h = zaman_utc.hour + zaman_utc.minute / 60
    i = min(int(h), 22)
    return s[i] + (s[i + 1] - s[i]) * (h - i)


def anahtar(lat, lon):
    return f"{round(lat, 1):.1f},{round(lon, 1):.1f}"


def gunluk(lat, lon, baslangic, bugun, onbellek):
    """{ 'YYYY-MM-DD': {'et0', 'p', 'tahmin'} }  baslangic: date

    onbellek: kalıcı arşiv günleri (değişmez), konum anahtarına göre.
    """
    key = anahtar(lat, lon)
    arsiv = onbellek.setdefault(key, {})
    lat, lon = round(lat, 2), round(lon, 2)
    sonuc = {}
    son_arsiv_gunu = bugun - dt.timedelta(days=88)
    eksik = [baslangic + dt.timedelta(days=i) for i in range((son_arsiv_gunu - baslangic).days + 1)]
    # sıcaklığı olmayan eski önbellek günleri de yeniden alınır (sıcaklık toplamı için gerekli)
    eksik = [g for g in eksik if g.isoformat() not in arsiv or "tmin" not in arsiv[g.isoformat()]]
    if eksik:
        try:
            yeni = _cek(ARSIV, {"latitude": lat, "longitude": lon, "daily": ALANLAR,
                                "start_date": min(eksik).isoformat(), "end_date": max(eksik).isoformat(),
                                "timezone": "Europe/Istanbul"})
            arsiv.update(yeni)
        except Exception as e:  # arşiv gelmese de son 92 gün tahmin servisinden gelir
            log.warning("Arşiv hava verisi alınamadı (%s): %s", key, e)
    sonuc.update({t: {**v, "tahmin": False} for t, v in arsiv.items() if t >= baslangic.isoformat()})
    yakin = _cek(TAHMIN, {"latitude": lat, "longitude": lon, "daily": ALANLAR, "past_days": 92,
                          "forecast_days": 8, "timezone": "Europe/Istanbul",
                          "hourly": "wind_speed_10m,wind_gusts_10m,precipitation"})
    for t, v in yakin.items():
        if t < bugun.isoformat():
            v.pop("saat", None)
        if t >= baslangic.isoformat():
            sonuc[t] = {**v, "tahmin": t > bugun.isoformat()}
    return dict(sorted(sonuc.items()))
