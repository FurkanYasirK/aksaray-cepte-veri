# Aksaray Cepte · veri

Aksaray Cepte uygulamasının herkese açık şehir verileri. GitHub Actions `scripts/scrape.py` dosyasını çalıştırır: nöbetçi eczaneleri her sabah 08.15'te (nöbet değişiminden sonra), akaryakıtı her gece 00.30'da çeker ve `data/` klasörüne yazar.

| Dosya | İçerik | Kaynak |
|---|---|---|
| `data/pharmacies.json` | Aksaray ve ilçelerinin nöbetçi eczaneleri | Habertürk nöbetçi eczaneler |
| `data/fuel.json` | İlçelere göre benzin ve motorin fiyatları | Opet |

Veriler bilgilendirme amaçlıdır; kesin bilgi için kaynağa başvurun.
