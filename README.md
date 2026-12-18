# Aksaray Cepte · veri

Aksaray Cepte uygulamasının herkese açık şehir verileri. GitHub Actions `scripts/scrape.py` dosyasını çalıştırır: nöbetçi eczaneleri her sabah 08.15'te (nöbet değişiminden sonra), akaryakıtı her gece 00.30'da çeker ve `data/` klasörüne yazar.

| Dosya | İçerik | Kaynak |
|---|---|---|
| `data/pharmacies.json` | Aksaray ve ilçelerinin nöbetçi eczaneleri | Habertürk nöbetçi eczaneler |
| `data/fuel.json` | İlçelere göre benzin, motorin ve LPG fiyatları | Opet; LPG: Petrol Ofisi |
| `data/obituaries.json` | Son 7 günün vefat listesi, defin saati ve mezarlık (ölüm sebebi alınmaz) | Aksaray Belediyesi |
| `data/football.json` | Aksarayspor fikstürü, skorlar ve grup puan durumu | TFF |
| `data/jobs.json` | Aksaray ilindeki açık iş ilanları (09.30 ve 17.00) | İŞKUR |
| `data/outages.json` | Aksaray ilindeki planlı ve plansız elektrik kesintileri | MEDAŞ kesinti haritası |

`scripts/push.py` bildirimleri gönderir (`.github/workflows/push.yml`): her sabah 10.00'da akaryakıt ve gram altın özeti, 15 dakikada bir de yönetim panelinde sıraya alınan bildirimler. Firebase servis hesabı `FIREBASE_SERVICE_ACCOUNT` secret'ında durur.

Veriler bilgilendirme amaçlıdır; kesin bilgi için kaynağa başvurun.
