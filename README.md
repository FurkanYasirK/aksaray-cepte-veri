# Aksaray Cepte · veri

Aksaray Cepte uygulamasının herkese açık şehir verileri. GitHub Actions `scripts/scrape.py` dosyasını çalıştırır: nöbetçi eczaneleri günde iki kez (bugün ve sonraki 4 gün), akaryakıtı her gece 00.30'da çeker ve `data/` klasörüne yazar.

| Dosya | İçerik | Kaynak |
|---|---|---|
| `data/pharmacies.json` | Aksaray ve ilçelerinin nöbetçi eczaneleri | Aksaray Eczacı Odası |
| `data/fuel.json` | İlçelere göre benzin, motorin ve LPG fiyatları | Opet; LPG: Petrol Ofisi |
| `data/football.json` | Aksarayspor fikstürü, skorlar ve grup puan durumu | TFF |
| `data/jobs.json` | Aksaray ilindeki açık iş ilanları (09.30 ve 17.00) | İŞKUR |

Elektrik kesintileri (MEDAŞ) ve vefat listesi (belediye) GitHub sunucularına yanıt vermediği için uygulama tarafından doğrudan çekilir; `data/obituaries.json` ve `data/outages.json` artık güncellenmez.

`scripts/push.py` bildirimleri gönderir (`.github/workflows/push.yml`): her sabah 10.00'da akaryakıt ve gram altın özeti, 15 dakikada bir de yönetim panelinde sıraya alınan bildirimler. Firebase servis hesabı `FIREBASE_SERVICE_ACCOUNT` secret'ında durur.

Veriler bilgilendirme amaçlıdır; kesin bilgi için kaynağa başvurun.
