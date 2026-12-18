"""Aksaray Cepte veri toplayıcı.

GitHub Actions eczaneyi her sabah 08.15'te (nöbet değişiminden sonra),
akaryakıtı her gece 00.30'da, vefat listesini ve MEDAŞ elektrik kesintilerini
gün içinde düzenli aralıklarla çalıştırır; sonuçları data/*.json olarak yazar.
Uygulama bu dosyaları raw.githubusercontent.com üzerinden okur.
Yalnızca Python standart kütüphanesi kullanılır.
"""

from __future__ import annotations

import html
import http.cookiejar
import json
import re
import sys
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


def fetch_json(url: str, referer: str | None = None):
    headers = {"User-Agent": UA, "Accept": "application/json"}
    if referer:
        headers["Referer"] = referer
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
        return json.loads(r.read().decode("utf-8", errors="replace"))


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


def pharmacies() -> dict:
    url = "https://www.haberturk.com/nobetci-eczaneler/aksaray"
    page = fetch(url)
    items, seen = [], set()
    for li in re.findall(r"<li class=\"overflow-hidden[^\"]*\">(.*?)</li>", page, re.S):
        loc = re.search(r"text-gray-500[^>]*>(.*?)</p>", li, re.S)
        name = re.search(r"font-bold\">([^<]*Eczanesi[^<]*)</p>", li, re.S)
        addr = re.search(r"Adres:\s*</span>(.*?)</p>", li, re.S)
        tel = re.search(r"Telefon:\s*</span>(.*?)</p>", li, re.S)
        if not (loc and name):
            continue
        district = clean(loc.group(1)).split("/")[-1].strip() or "Merkez"
        if district.lower() == "aksaray":
            district = "Merkez"
        entry = {
            "name": clean(name.group(1)),
            "district": district,
            "address": clean(addr.group(1)) if addr else "",
            "phone": clean(tel.group(1)) if tel else "",
        }
        key = (entry["name"], entry["phone"])
        if key in seen:
            continue
        seen.add(key)
        items.append(entry)
    if not items:
        raise RuntimeError("eczane listesi boş geldi; sayfa yapısı değişmiş olabilir")
    # Merkez önce, sonra ilçeler alfabetik.
    items.sort(key=lambda e: (e["district"] != "Merkez", e["district"], e["name"]))
    now = datetime.now(TR)
    # Nöbet sabah 08.00'de devredilir: liste ertesi sabah 08.00'e kadar geçerli.
    start = now.replace(hour=8, minute=0, second=0, microsecond=0)
    if now < start:
        start -= timedelta(days=1)
    return {
        "source": "Habertürk nöbetçi eczaneler",
        "sourceUrl": url,
        "updatedAt": now_iso(),
        "validFrom": start.isoformat(timespec="seconds"),
        "validUntil": (start + timedelta(days=1)).isoformat(timespec="seconds"),
        "items": items,
    }


def pharmacies_fresh() -> bool:
    """Bugünkü nöbet listesi zaten çekildiyse True (tekrar çekmeye gerek yok)."""
    f = DATA / "pharmacies.json"
    if not f.exists():
        return False
    try:
        valid_until = datetime.fromisoformat(json.loads(f.read_text(encoding="utf-8"))["validUntil"])
    except (KeyError, ValueError):
        return False
    return datetime.now(TR) < valid_until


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


# ── Vefat listesi (Aksaray Belediyesi) ──────────────────────────────────────

def tr_date(s: str) -> datetime | None:
    """'19.12.2026 13:23' ya da '18.12.2026' -> TR saatli datetime."""
    m = re.match(r"(\d{2})\.(\d{2})\.(\d{4})(?:\s+(\d{1,2}):(\d{2}))?", s.strip())
    if not m or m.group(3) == "0001":
        return None
    d, mo, y, h, mi = m.groups()
    return datetime(int(y), int(mo), int(d), int(h or 0), int(mi or 0), tzinfo=TR)


def obituaries() -> dict:
    """Son 7 günün vefat listesi. Ölüm sebebi ve cenazeyle ilgilenen kişi bilerek alınmaz."""
    base = "https://ebelediye.aksaray.bel.tr/VefatEdenler"
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    opener.addheaders = [("User-Agent", UA), ("Accept-Language", "tr-TR,tr")]
    form = opener.open(f"{base}/Index", timeout=30).read().decode("utf-8", errors="replace")
    token = re.search(r'name="__RequestVerificationToken" type="hidden" value="([^"]+)"', form)
    if not token:
        raise RuntimeError("vefat formu bulunamadı; sayfa yapısı değişmiş olabilir")
    today = datetime.now(TR)
    body = urllib.parse.urlencode({
        "__RequestVerificationToken": token.group(1),
        "IlkTarih": (today - timedelta(days=7)).strftime("%d.%m.%Y"),
        "SonTarih": today.strftime("%d.%m.%Y"),
    }).encode()
    page = opener.open(f"{base}/VefatEdenleriGoruntule", data=body, timeout=30).read().decode("utf-8", errors="replace")
    table = re.search(r'id="vefatEdenlerTable".*?</table>', page, re.S)
    if not table:
        raise RuntimeError("vefat tablosu bulunamadı")
    head = [clean(h).lower() for h in re.findall(r"<th[^>]*>(.*?)</th>", table.group(0), re.S)]

    def col(*names: str) -> int | None:
        return next((i for i, h in enumerate(head) if any(n in h for n in names)), None)

    c = {
        "name": col("adı"), "surname": col("soyadı"), "father": col("baba"), "birth": col("doğum", "dogum"),
        "died": col("vefattarihi", "vefat tarihi"), "age": col("yaş"), "burial": col("defin tarihi"),
        "prayer": col("namaz"), "cemetery": col("mezarlık"),
    }
    # "Adı" başlığı "Baba Adı"yla da eşleşmesin diye ilk sütunu sabitle.
    c["name"] = 0 if head and head[0].startswith("ad") else c["name"]
    items = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", table.group(0), re.S):
        cells = [clean(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(cells) < len(head) - 2:
            continue

        def get(key: str) -> str:
            i = c.get(key)
            return cells[i] if i is not None and i < len(cells) else ""

        name = tr_title(f"{get('name')} {get('surname')}".strip())
        if not name:
            continue
        died = tr_date(get("died"))
        burial = tr_date(get("burial"))
        age = re.sub(r"\D", "", get("age"))
        items.append({
            "name": name,
            "father": tr_title(get("father")),
            "birthPlace": tr_title(get("birth")),
            "diedOn": died.date().isoformat() if died else None,
            "age": int(age) if age else None,
            "burialAt": burial.isoformat(timespec="minutes") if burial and burial.hour else None,
            "prayer": tr_title(get("prayer")),
            "cemetery": tr_title(get("cemetery")),
        })
    items.sort(key=lambda e: (e["diedOn"] or ""), reverse=True)
    return {
        "source": "Aksaray Belediyesi vefat listesi",
        "sourceUrl": f"{base}/Index",
        "updatedAt": now_iso(),
        "items": items,
    }


# ── İş ilanları (İŞKUR açık iş ilanları) ────────────────────────────────────

def jobs(max_pages: int = 15) -> dict:
    """İŞKUR'un herkese açık ilan aramasında Aksaray ili. ASP.NET formu sayfa sayfa gezilir."""
    import time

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


# ── Elektrik kesintileri (MEDAŞ) ────────────────────────────────────────────

def outages() -> dict:
    """MEDAŞ kesinti haritasının verisinden Aksaray il sınırındaki planlı ve plansız kesintiler."""
    url = "https://www.meramedas.com.tr/kesintiler/ajax"
    data = fetch_json(url, referer="https://www.meramedas.com.tr/kesintiler")
    items = []
    for x in data:
        if "AKSARAY" not in str(x.get("IL_ADI", "")).upper():
            continue
        start = tr_date(x.get("KESINTI_BASLAMA_TAR") or "")
        end = tr_date(x.get("TAHMINI_COZUM_TAR") or "")
        if not start:
            continue

        def tidy(v: object) -> str:
            text = ", ".join(p.strip() for p in str(v or "").split(",") if p.strip() and p.strip() != "MERKEZ")
            return tr_title(text).replace("Sok./cad.", "Sok.")

        areas = "; ".join(t for t in (tidy(x.get("MAHALLE_ADI")), tidy(x.get("KOY_ADI"))) if t)
        items.append({
            "id": str(x.get("OUTAGE_NO", "")),
            "kind": "elektrik",
            "planned": x.get("IS_TIPI") == "PLANLI",
            "district": "Merkez" if str(x.get("ILCE_ADI", "")).upper() == "MERKEZ" else tr_title(str(x.get("ILCE_ADI", ""))),
            "areas": areas,
            "streets": tidy(x.get("CSBM_ADI")),
            "startsAt": start.isoformat(timespec="minutes"),
            "endsAt": end.isoformat(timespec="minutes") if end else None,
            "affected": x.get("ETKILENEN_ABONE_SAYISI") or "",
        })
    items.sort(key=lambda e: e["startsAt"])
    return {"source": "MEDAŞ", "sourceUrl": "https://www.meramedas.com.tr/tr/planli-kesintiler.html", "updatedAt": now_iso(), "items": items}


def write(name: str, payload: dict) -> None:
    """Veri değişmediyse ve dosya 6 saatten yeniyse yazmaz (gereksiz commit olmasın)."""
    DATA.mkdir(exist_ok=True)
    f = DATA / f"{name}.json"
    if f.exists():
        try:
            old = json.loads(f.read_text(encoding="utf-8"))
            age = datetime.now(TR) - datetime.fromisoformat(old["updatedAt"])
            if old.get("items") == payload["items"] and age < timedelta(hours=6):
                print(f"{name}: değişiklik yok, atlandı")
                return
        except (KeyError, ValueError):
            pass
    f.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{name}: {len(payload['items'])} kayıt")


def main(argv: list[str]) -> int:
    """Kullanım: scrape.py [pharmacies] [fuel] [obituaries] [outages] [jobs] [football] [--force]. Argümansız: hepsi."""
    force = "--force" in argv
    jobs_ = {"pharmacies": pharmacies, "fuel": fuel, "obituaries": obituaries, "outages": outages, "jobs": jobs, "football": football}
    names = [a for a in argv if not a.startswith("--")] or list(jobs_)
    failed = 0
    for name in names:
        if name == "pharmacies" and not force and pharmacies_fresh():
            print("pharmacies: bugünkü nöbet listesi zaten güncel, atlandı")
            continue
        try:
            write(name, jobs_[name]())
        except Exception as e:  # bir kaynak bozulursa diğerleri yine yazılsın
            failed += 1
            print(f"{name} HATA: {e}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
