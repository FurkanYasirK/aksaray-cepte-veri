"""Aksaray Cepte veri toplayıcı.

GitHub Actions'ta zamanlanmış çalışır (.github/workflows/scrape.yml) ve sonuçları
data/*.json olarak yazar. Uygulama bu dosyaları raw.githubusercontent.com üzerinden okur.
MEDAŞ kesintileri ve belediye vefat listesi burada yok: o siteler GitHub'ın
sunucularına yanıt vermiyor, uygulama onları doğrudan telefondan çeker.
Yalnızca Python standart kütüphanesi kullanılır.
"""

from __future__ import annotations

import html
import http.cookiejar
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

TR = timezone(timedelta(hours=3))
DATA = Path(__file__).resolve().parent.parent / "data"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "tr-TR,tr"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")


def now_iso() -> str:
    return datetime.now(TR).isoformat(timespec="seconds")


def clean(s: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", s))
    text = re.sub(r"[\u200b-\u200f\u2060\ufeff]", "", text)
    return re.sub(r"\s+", " ", text).strip(" »«")


def tr_title(s: str) -> str:
    """ESKİL -> Eskil, SARIYAHŞİ -> Sarıyahşi (Türkçe büyük/küçük harf)."""
    lower = s.replace("I", "ı").replace("İ", "i").lower()
    return " ".join(w[:1].replace("i", "İ").replace("ı", "I").upper() + w[1:] for w in lower.split())


PHARMACY_URL = "https://www.aksarayeo.org.tr/nobetci-eczaneler"
PHARMACY_DAYS = 5
# Oda Kırşehir'i de kapsar; yalnızca Aksaray'ın ilçeleri alınır.
PHARMACY_DISTRICTS = {
    "MERKEZ/AKSARAY": "Merkez", "AĞAÇÖREN": "Ağaçören", "ESKİL": "Eskil", "GÜLAĞAÇ": "Gülağaç",
    "GÜZELYURT": "Güzelyurt", "ORTAKÖY": "Ortaköy", "SULTANHANI": "Sultanhanı",
    "SARIYAHŞİ": "Sarıyahşi",
}


def duty_day(now: datetime) -> datetime:
    """Nöbet sabah 08.00'de devredilir: 08.00'den önce hâlâ dünkü nöbet geçerlidir."""
    start = now.replace(hour=8, minute=0, second=0, microsecond=0)
    return start if now >= start else start - timedelta(days=1)


def parse_pharmacies(page: str) -> dict[str, list[dict]]:
    """Eczacı Odası sorgu sonucu -> {"2026-12-25": [eczaneler]}. Her kayıt kendi tarihini taşır."""
    days: dict[str, list[dict]] = {}
    for block in re.split(r"<h5[^>]*>", page)[1:]:
        text = clean(block)
        m = re.match(r"(.+?)\s+(\d{2})\.(\d{2})\.(\d{4})\s*/\s*(.+)", text)
        name = re.search(r"<strong>(.*?)</strong>", block, re.S)
        if not (m and name):
            continue
        # "24.12.2026 / MERKEZ/AKSARAY" satırından sonra adres, sonra telefon bağlantısı gelir.
        district = next((v for k, v in PHARMACY_DISTRICTS.items() if m.group(5).startswith(k)), None)
        if district is None:
            continue
        rest = m.group(5)[len(next(k for k in PHARMACY_DISTRICTS if m.group(5).startswith(k))):]
        tel = re.search(r'href="tel:([^"]*)"', block)
        phone = re.sub(r"\D", "", tel.group(1)) if tel else ""
        if len(phone) == 10:
            phone = "0" + phone
        address = rest.split("Eczaneyi haritada")[0]
        address = re.sub(r"\s*\d{10,11}\s*$", "", address.strip()).strip()
        geo = re.search(r"maps\?q=(-?\d+\.\d+),(-?\d+\.\d+)", block)
        day = f"{m.group(4)}-{m.group(3)}-{m.group(2)}"
        entry = {"name": tr_title(clean(name.group(1))), "district": district, "address": address, "phone": phone}
        if geo:
            entry["lat"], entry["lon"] = float(geo.group(1)), float(geo.group(2))
        if entry not in days.setdefault(day, []):
            days[day].append(entry)
    for items in days.values():
        items.sort(key=lambda e: (e["district"] != "Merkez", e["district"], e["name"]))
    return days


def pharmacies() -> dict:
    """Bugünün ve sonraki günlerin nöbet listesi; GitHub geç çalışsa da günün listesi elde olur."""
    start = duty_day(datetime.now(TR))
    body = urllib.parse.urlencode({
        "tarih1": start.date().isoformat(),
        "tarih2": (start + timedelta(days=PHARMACY_DAYS - 1)).date().isoformat(),
        "ilce": "", "gnr": "ARA",
    }).encode()
    req = urllib.request.Request(PHARMACY_URL, data=body, headers={"User-Agent": "AksarayCepte/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        days = parse_pharmacies(r.read().decode("utf-8", errors="replace"))
    items = days.get(start.date().isoformat())
    if not items or not any(e["district"] == "Merkez" for e in items):
        raise RuntimeError("bugünün nöbet listesi gelmedi; sayfa yapısı değişmiş olabilir")
    return {
        "source": "Aksaray Eczacı Odası",
        "sourceUrl": PHARMACY_URL,
        "updatedAt": now_iso(),
        "validFrom": start.isoformat(timespec="seconds"),
        "validUntil": (start + timedelta(days=1)).isoformat(timespec="seconds"),
        "items": items,
        "days": days,
    }


def fuel() -> dict:
    url = "https://api.opet.com.tr/api/fuelprices/prices?ProvinceCode=68&IncludeAllProducts=true"
    data = json.loads(fetch(url))
    wanted = {"A100": "Benzin", "A121": "Motorin", "A128": "Motorin", "A122": "Motorin"}
    out = []
    for d in data:
        prices = {}
        for p in d.get("prices", []):
            label = wanted.get(p.get("productCode"))
            name = p.get("productName", "")
            if label is None and name.lower().startswith("motorin"):
                label = "Motorin"
            if label and label not in prices:
                prices[label] = p.get("amount")
        out.append({"district": tr_title(d.get("districtName", "")), "prices": prices})
    if not out:
        raise RuntimeError("akaryakıt verisi boş")
    source = "Opet (Aksaray)"
    try:
        lpg = lpg_prices()
        for item in out:
            price = lpg.get(ascii_key(item["district"]))
            if price is not None:
                item["prices"]["LPG"] = price
        source += "; LPG: Petrol Ofisi"
    except Exception as e:  # LPG gelmezse benzin/motorin yine yazılsın
        print(f"LPG HATA: {e}", file=sys.stderr)
    return {"source": source, "sourceUrl": "https://www.opet.com.tr/akaryakit-fiyatlari", "updatedAt": now_iso(), "items": out}


def ascii_key(s: str) -> str:
    """AĞAÇÖREN / Ağaçören / AGACOREN -> agacoren; Aksaray (il merkezi) -> merkez."""
    table = str.maketrans("ÇĞİIÖŞÜçğıiöşü", "cgiiosucgiiosu")
    key = re.sub(r"[^a-z]", "", s.translate(table).lower())
    return "merkez" if key == "aksaray" else key


def lpg_prices() -> dict[str, float]:
    """Petrol Ofisi Aksaray sayfasındaki otogaz (LPG) fiyatları, ilçe -> TL/lt."""
    page = fetch("https://www.petrolofisi.com.tr/akaryakit-fiyatlari/aksaray-akaryakit-fiyatlari")
    header = re.search(r"<thead.*?</thead>", page, re.S)
    if not header:
        raise RuntimeError("PO tablo başlığı yok")
    cols = [clean(c) for c in re.findall(r"<th[^>]*>(.*?)</th>", header.group(0), re.S)]
    idx = next((i for i, c in enumerate(cols) if "otogaz" in c.lower()), None)
    if idx is None:
        raise RuntimeError("PO otogaz sütunu yok")
    out = {}
    for row in re.findall(r'<tr class="price-row[^"]*"[^>]*>(.*?)</tr>', page, re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if len(cells) <= idx:
            continue
        price = re.search(r'with-tax">\s*([\d.,]+)', cells[idx])
        if price:
            out[ascii_key(clean(cells[0]))] = float(price.group(1).replace(",", "."))
    if not out:
        raise RuntimeError("PO LPG fiyatı bulunamadı")
    return out


def tr_date(s: str) -> datetime | None:
    """'19.12.2026 13:23' ya da '18.12.2026' -> TR saatli datetime."""
    m = re.match(r"(\d{2})\.(\d{2})\.(\d{4})(?:\s+(\d{1,2}):(\d{2}))?", s.strip())
    if not m or m.group(3) == "0001":
        return None
    d, mo, y, h, mi = m.groups()
    return datetime(int(y), int(mo), int(d), int(h or 0), int(mi or 0), tzinfo=TR)


# ── İş ilanları (İŞKUR açık iş ilanları) ────────────────────────────────────

def jobs(max_pages: int = 15) -> dict:
    """İŞKUR'un herkese açık ilan aramasında Aksaray ili. ASP.NET formu sayfa sayfa gezilir."""
    url = "https://esube.iskur.gov.tr/Istihdam/AcikIsIlanAra.aspx"
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    opener.addheaders = [("User-Agent", UA), ("Accept-Language", "tr-TR,tr")]

    def hidden(page: str) -> dict:
        form = {}
        for tag in re.findall(r'<input[^>]*type="hidden"[^>]*>', page):
            n = re.search(r'name="([^"]+)"', tag)
            v = re.search(r'value="([^"]*)"', tag)
            if n:
                form[n.group(1)] = html.unescape(v.group(1)) if v else ""
        return form

    def post(page: str, target: str) -> str:
        form = hidden(page)
        form.update({"ctl04$ctlIl": "68", "__EVENTTARGET": target, "__EVENTARGUMENT": ""})
        data = urllib.parse.urlencode(form).encode()
        return opener.open(url, data=data, timeout=40).read().decode("utf-8", errors="replace")

    page = opener.open(url, timeout=40).read().decode("utf-8", errors="replace")
    page = post(page, "ctl04$ctlAcikIsPageCommand$CommandItem_Search")
    total = re.search(r"Toplam Kayıt:\s*(\d+)", page)
    items, seen = [], set()
    for n in range(max_pages):
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
            link = re.search(r"PopupJobDetails\(&#39;([^&]+)&#39;", row)
            title = re.search(r'style="font-weight:bold;">\s*([^<]+)</a>', row)
            if not (link and title):
                continue
            text = clean(re.sub(r'<ul class="dropdown-menu.*?</ul>', "", row, flags=re.S))
            no = re.search(r"\b(\d{11})\b", text)
            if not no or no.group(1) in seen:
                continue
            seen.add(no.group(1))
            kind = re.search(r"(Özel|Kamu)\s*/\s*([^/]+?)\s*/\s*([^\d]+?)\s+(\d+)\s+Açık Pozisyon", text)
            place = re.search(r"Çalışma Yeri:\s*AKSARAY\s*/\s*([^)]+)\)", text)
            deadline = re.search(r"\d{11}\s+(\d{2}\.\d{2}\.\d{4})", text)
            district = clean(place.group(1)) if place else "AKSARAY MERKEZ"
            due = tr_date(deadline.group(1)) if deadline else None
            items.append({
                "id": no.group(1),
                "title": clean(title.group(1)),
                "sector": kind.group(1) if kind else "",
                "type": f"{kind.group(2).strip()} · {kind.group(3).strip()}" if kind else "",
                "positions": int(kind.group(4)) if kind else 1,
                "district": "Merkez" if "MERKEZ" in district.upper() else tr_title(district),
                "deadline": due.date().isoformat() if due else None,
                "url": "https://esube.iskur.gov.tr" + html.unescape(link.group(1)),
            })
        if "ctl04$ctlDataPagerDetay$btnNext" not in page or (total and len(items) >= int(total.group(1))):
            break
        time.sleep(1)  # İŞKUR sunucusunu yormamak için
        page = post(page, "ctl04$ctlDataPagerDetay$btnNext")
    if not items:
        raise RuntimeError("İŞKUR ilan listesi boş geldi; sayfa yapısı değişmiş olabilir")
    items.sort(key=lambda e: e["id"], reverse=True)  # ilan numarası büyük = daha yeni
    return {
        "source": "İŞKUR açık iş ilanları",
        "sourceUrl": url,
        "updatedAt": now_iso(),
        "total": int(total.group(1)) if total else len(items),
        "items": items,
    }


# ── Aksarayspor (TFF) ───────────────────────────────────────────────────────

# TFF'nin 2. Lig fikstür sayfası (her iki grup). Sezon ya da lig değişirse bu kimlik güncellenir.
TFF_LEAGUE_PAGE = "https://www.tff.org/Default.aspx?pageID=976"
TFF_LEAGUE_NAME = "Nesine 2. Lig Kırmızı Grup"
TEAM_KEY = "AKSARAY"


def team_name(raw: str) -> str:
    """'68 AKSARAY BELEDİYE SPOR' -> '68 Aksaray Belediye Spor'; şirket ekleri atılır."""
    name = re.sub(r"\s+(A\.Ş\.|FUTBOL A\.Ş\.|SPOR KULÜBÜ|FUTBOL KULÜBÜ|FUTBOL SK|FK)$", "", raw.strip())
    return tr_title(name).replace("Spor Kulübü", "").strip()


def football() -> dict:
    raw = urllib.request.urlopen(
        urllib.request.Request(TFF_LEAGUE_PAGE, headers={"User-Agent": UA}), timeout=40
    ).read().decode("cp1254", errors="replace")
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", raw, flags=re.S)
    text = html.unescape(re.sub(r"<[^>]+>", "|", text))
    text = re.sub(r"\s*\|[\s|]*", "|", text)

    # Puan durumu: iki grup art arda gelir; sıra 1'e dönünce yeni grup başlar.
    rows = re.findall(r"\|(\d{1,2})\.([^|]+)\|(\d+)\|(\d+)\|(\d+)\|(\d+)\|(\d+)\|(\d+)\|(-?\d+)\|(-?\d+)", text)
    groups, cur = [], []
    for r in rows:
        if r[0] == "1" and cur:
            groups.append(cur)
            cur = []
        cur.append(r)
    groups.append(cur)
    group = next((g for g in groups if any(TEAM_KEY in r[1] for r in g)), None)
    if not group:
        raise RuntimeError("puan durumunda Aksaray bulunamadı; TFF sayfası değişmiş olabilir")
    table = [
        {
            "pos": int(r[0]), "team": team_name(r[1]), "us": TEAM_KEY in r[1],
            "played": int(r[2]), "won": int(r[3]), "drawn": int(r[4]), "lost": int(r[5]),
            "gf": int(r[6]), "ga": int(r[7]), "gd": int(r[8]), "pts": int(r[9]),
        }
        for r in group
    ]

    # Bu haftanın tarihli maçları: "13.12.2026|13:00|EV|2-3|DEPLASMAN|Detaylar"
    dated = {}
    for d, t, h, _, a in re.findall(r"(\d{2}\.\d{2}\.\d{4})\|(\d{2}:\d{2})\|([^|]+)\|([^|]*)\|([^|]+)\|Detaylar", text):
        when = tr_date(f"{d} {t}")
        if when:
            dated[(h.strip(), a.strip())] = when.isoformat(timespec="minutes")

    blocks = re.split(r"\|(\d{1,2})\.Hafta\|", text)
    matches, seen = [], set()
    for k in range(1, len(blocks) - 1, 2):
        week = int(blocks[k])
        for h, score, a in re.findall(r"([^|]+)\|(\d+ - \d+|-)\|([^|]+)", blocks[k + 1]):
            h, a = h.strip(), a.strip()
            if TEAM_KEY not in h and TEAM_KEY not in a or (week, h, a) in seen:
                continue
            seen.add((week, h, a))
            hs, as_ = (int(x) for x in score.split(" - ")) if score != "-" else (None, None)
            matches.append({
                "week": week, "home": team_name(h), "away": team_name(a),
                "homeIsUs": TEAM_KEY in h, "homeScore": hs, "awayScore": as_,
                "kickoff": dated.get((h, a)),
            })
    matches.sort(key=lambda m: m["week"])
    if not matches:
        raise RuntimeError("Aksaray fikstürü bulunamadı")
    return {
        "source": "TFF",
        "sourceUrl": TFF_LEAGUE_PAGE,
        "league": TFF_LEAGUE_NAME,
        "updatedAt": now_iso(),
        "table": table,
        "items": matches,
    }


def write(name: str, payload: dict) -> None:
    """Veri değişmediyse ve dosya 6 saatten yeniyse yazmaz (gereksiz commit olmasın)."""
    DATA.mkdir(exist_ok=True)
    f = DATA / f"{name}.json"
    if f.exists():
        try:
            old = json.loads(f.read_text(encoding="utf-8"))
            age = datetime.now(TR) - datetime.fromisoformat(old["updatedAt"])
            if all(old.get(k) == payload.get(k) for k in ("items", "days")) and age < timedelta(hours=6):
                print(f"{name}: değişiklik yok, atlandı")
                return
        except (KeyError, ValueError):
            pass
    f.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{name}: {len(payload['items'])} kayıt")


def with_retry(fn, waits: tuple[int, ...] = (20, 60)):
    """İŞKUR gibi ara sıra bağlantıyı koparan kaynaklar için baştan dener."""
    for wait in waits:
        try:
            return fn()
        except Exception as e:
            print(f"{fn.__name__}: {e}; {wait} sn sonra yeniden denenecek", file=sys.stderr)
            time.sleep(wait)
    return fn()


def recent(name: str, limit: timedelta = timedelta(hours=36)) -> bool:
    """Eldeki dosya hâlâ kullanılabilir tazelikte mi?"""
    try:
        old = json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))
        return datetime.now(TR) - datetime.fromisoformat(old["updatedAt"]) < limit
    except (OSError, KeyError, ValueError):
        return False


def main(argv: list[str]) -> int:
    """Kullanım: scrape.py [pharmacies] [fuel] [jobs] [football]. Argümansız: hepsi."""
    jobs_ = {"pharmacies": pharmacies, "fuel": fuel, "jobs": jobs, "football": football}
    names = argv or list(jobs_)
    failed = 0
    for name in names:
        try:
            write(name, with_retry(jobs_[name]))
        except Exception as e:  # bir kaynak bozulursa diğerleri yine yazılsın
            if recent(name):
                # Tek seferlik kesinti: eldeki veri yeterince taze, işi başarısız sayma.
                print(f"::warning::{name} çekilemedi, eldeki veri kullanılıyor: {e}")
            else:
                failed += 1
                print(f"::error::{name} 36 saattir güncellenemiyor: {e}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
