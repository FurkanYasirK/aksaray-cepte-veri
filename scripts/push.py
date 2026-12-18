"""Aksaray Cepte bildirim göndericisi (Firebase Cloud Messaging).

Kullanım:
  push.py daily   Sabah 10.00 özeti: akaryakıt (benzin, motorin, LPG) + gram altın.
                  Aynı gün ikinci kez çalışırsa göndermez (yedek tetikleyici için).
  push.py queue   Yönetim panelinde sıraya alınan bildirimleri gönderir.
  push.py daily --dry   Göndermeden metni yazdırır (servis hesabı gerekmez).

Servis hesabı JSON'u FIREBASE_SERVICE_ACCOUNT ortam değişkeninden okunur
(GitHub'da repo secret olarak saklanır, koda ya da depoya asla yazılmaz).
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

TR = timezone(timedelta(hours=3))
DATA = Path(__file__).resolve().parent.parent / "data"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def tl(v: float) -> str:
    """76.86 -> '76,86 ₺'; 6123.4 -> '6.123 ₺'."""
    if v >= 1000:
        return f"{v:,.0f}".replace(",", ".") + " ₺"
    return f"{v:.2f}".replace(".", ",") + " ₺"


def gram_gold() -> float | None:
    """Truncgil'den gram altın satış fiyatı (uygulamanın da kullandığı kaynak)."""
    for url in ("https://finans.truncgil.com/v4/today.json", "https://finans.truncgil.com/today.json"):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=20) as r:
                j = json.loads(r.read().decode("utf-8"))
            g = j.get("GRA") or j.get("gram-altin") or {}
            raw = g.get("Selling") or g.get("Satış") or g.get("satis")
            if raw is None:
                continue
            if isinstance(raw, str):
                raw = raw.replace(".", "").replace(",", ".") if "," in raw else raw
            return float(raw)
        except Exception as e:
            print(f"altın kaynağı hatası ({url}): {e}", file=sys.stderr)
    return None


def daily_text() -> tuple[str, str]:
    fuel = json.loads((DATA / "fuel.json").read_text(encoding="utf-8"))
    merkez = next((i for i in fuel["items"] if i["district"] == "Merkez"), fuel["items"][0])
    p = merkez["prices"]
    parts = [f"{k} {tl(p[k])}" for k in ("Benzin", "Motorin", "LPG") if p.get(k)]
    gold = gram_gold()
    if gold:
        parts.append(f"Gram altın {tl(gold)}")
    if not parts:
        raise RuntimeError("özet için fiyat yok")
    return "Aksaray’da bugün", " · ".join(parts)


def init_firebase() -> bool:
    """Servis hesabı yoksa False döner; iş hata vermeden atlanır (secret henüz eklenmemiş olabilir)."""
    raw = os.environ.get("FIREBASE_SERVICE_ACCOUNT")
    if not raw:
        print("FIREBASE_SERVICE_ACCOUNT tanımlı değil; bildirim gönderimi atlandı.")
        return False
    import firebase_admin
    from firebase_admin import credentials

    firebase_admin.initialize_app(credentials.Certificate(json.loads(raw)))
    return True


def send(topic: str, title: str, body: str, link: str = "") -> str:
    from firebase_admin import messaging

    msg = messaging.Message(
        topic=topic,
        notification=messaging.Notification(title=title, body=body),
        data={"link": link} if link else {},
        android=messaging.AndroidConfig(priority="high", notification=messaging.AndroidNotification(channel_id="genel")),
        apns=messaging.APNSConfig(payload=messaging.APNSPayload(aps=messaging.Aps(sound="default"))),
    )
    return messaging.send(msg)


def run_daily(dry: bool) -> int:
    title, body = daily_text()
    if dry:
        print(f"[deneme] {title}: {body}")
        return 0
    if not init_firebase():
        return 0
    from firebase_admin import firestore

    db = firestore.client()
    today = datetime.now(TR).date().isoformat()
    log = db.collection("push_log").document(f"daily-{today}")
    if log.get().exists:
        print("Bugünün özeti zaten gönderilmiş, atlandı.")
        return 0
    msg_id = send("daily", title, body)
    log.set({"title": title, "body": body, "messageId": msg_id, "sentAt": firestore.SERVER_TIMESTAMP})
    print(f"Gönderildi: {body}")
    return 0


def run_queue() -> int:
    if not init_firebase():
        return 0
    from firebase_admin import firestore

    db = firestore.client()
    pending = db.collection("push_queue").where("status", "==", "pending").limit(10).get()
    failed = 0
    for doc in pending:
        d = doc.to_dict()
        try:
            msg_id = send(d.get("topic", "news"), d["title"], d.get("body", ""), d.get("link", ""))
            doc.reference.update({"status": "sent", "sentAt": firestore.SERVER_TIMESTAMP, "messageId": msg_id})
            print(f"Gönderildi: {d['title']}")
        except Exception as e:
            failed += 1
            doc.reference.update({"status": "failed", "error": str(e)[:300]})
            print(f"HATA ({d.get('title')}): {e}", file=sys.stderr)
    if not pending:
        print("Sırada bildirim yok.")
    return 1 if failed else 0


def main(argv: list[str]) -> int:
    mode = argv[0] if argv else "queue"
    if mode == "daily":
        return run_daily("--dry" in argv)
    if mode == "queue":
        return run_queue()
    raise SystemExit(f"bilinmeyen mod: {mode}")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
