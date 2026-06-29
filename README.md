# BIST Finansal Analiz Motoru

BIST (Borsa İstanbul) hisse senetleri için çok katmanlı finansal analiz ve tarama aracı.

## Özellikler

- **21 sektör analizi** — Bankacılık, GYO, Sigorta, Enerji, Holding vb. her sektöre özgü metrikler
- **Çift veri kaynağı** — yfinance (fiyat/temel veri) + borsapy / IsYatirim scraper (bilanço verileri)
- **Paralel veri çekme** — ThreadPoolExecutor ile eş zamanlı fetch
- **GYO / REIT özel motoru** — NAV iskontosu, cap rate proxy, ertelenmiş vergi analizi
- **Tkinter screener UI** — filtreler, sıralama, export
- **PostgreSQL + SQLAlchemy** — tarihsel veri ve önbellekleme
- **Repository pattern** — veri katmanı soyutlaması

## Kurulum

### Gereksinimler

- Python 3.9+
- PostgreSQL 13+

### Adımlar

```bash
# 1. Repo'yu klonla
git clone https://github.com/<KULLANICI>/bist-analiz.git
cd bist-analiz

# 2. Virtual environment oluştur
python -m venv venv
venv\Scripts\activate        # Windows
# source venv/bin/activate   # Linux/macOS

# 3. Bağımlılıkları yükle
pip install -r requirements.txt

# 4. Veritabanı yapılandırması
# config/settings.toml dosyasını düzenle:
#   [database]
#   password = "YOUR_DB_PASSWORD"   ← kendi şifreni gir

# 5. Çalıştır
python main.py
```

## Yapılandırma

`config/settings.toml` dosyası tüm ayarları barındırır:

| Alan | Açıklama |
|------|----------|
| `[database]` | PostgreSQL bağlantı bilgileri |
| `[fetcher]` | Veri tazelik süresi, paralel worker sayısı |
| `[sectors.mapping]` | Ticker → sektör eşlemesi |
| `[sectors.<sektör>]` | Sektöre özgü analiz parametreleri |

## Proje Yapısı

```
bist_analiz/
├── main.py              # Giriş noktası
├── requirements.txt
├── config/
│   ├── settings.toml    # Yapılandırma
│   └── loader.py        # Config yükleyici
├── data/
│   ├── database.py      # DB bağlantısı / init
│   ├── models.py        # SQLAlchemy modelleri
│   └── repository.py    # Repository pattern
├── fetcher/
│   ├── data_fetcher.py  # yfinance + orkestrasyon
│   └── borsapy_fetcher.py  # borsapy / IsYatirim scraper
├── engine/
│   ├── base.py          # Temel analizci sınıfı
│   ├── sectors.py       # 21 sektör analizcisi
│   ├── runner.py        # Paralel çalıştırıcı
│   └── normalization.py # Skor normalizasyonu
└── ui/
    └── app.py           # Tkinter screener arayüzü
```

## Teknolojiler

- **Python** — yfinance, borsapy, pandas, SQLAlchemy, psycopg2
- **PostgreSQL** — veri depolama ve önbellekleme
- **Tkinter** — masaüstü screener arayüzü

## Lisans

MIT
