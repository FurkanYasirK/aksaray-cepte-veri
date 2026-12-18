"""Aksaray Cepte veri toplayıcı.

GitHub Actions eczaneyi her sabah 08.15'te (nöbet değişiminden sonra),
akaryakıtı her gece 00.30'da çalıştırır; sonuçları data/*.json olarak yazar.
Uygulama bu dosyaları raw.githubusercontent.com üzerinden okur.
Yalnızca Python standart kütüphanesi kullanılır.
"""

from __future__ import annotations

import html
import json
import re
import sys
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
    return {"source": "Opet (Aksaray)", "sourceUrl": "https://www.opet.com.tr/akaryakit-fiyatlari", "updatedAt": now_iso(), "items": out}


def write(name: str, payload: dict) -> None:
    DATA.mkdir(exist_ok=True)
    (DATA / f"{name}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{name}: {len(payload['items'])} kayıt")


def main(argv: list[str]) -> int:
    """Kullanım: scrape.py [pharmacies] [fuel] [--force]. Argümansız: ikisi de."""
    force = "--force" in argv
    names = [a for a in argv if not a.startswith("--")] or ["pharmacies", "fuel"]
    jobs = {"pharmacies": pharmacies, "fuel": fuel}
    failed = 0
    for name in names:
        if name == "pharmacies" and not force and pharmacies_fresh():
            print("pharmacies: bugünkü nöbet listesi zaten güncel, atlandı")
            continue
        try:
            write(name, jobs[name]())
        except Exception as e:  # bir kaynak bozulursa diğerleri yine yazılsın
            failed += 1
            print(f"{name} HATA: {e}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
