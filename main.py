"""
main.py
Uygulama giriş noktası.
"""
import logging
import sys
import os

# Proje kökünü path'e ekle
sys.path.insert(0, os.path.dirname(__file__))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S"
)

from data.database import init_db
from ui.app import BISTApp


def main():
    print("=" * 50)
    print("  BIST Finansal Analiz Motoru")
    print("=" * 50)

    # Veritabanı tablolarını oluştur
    try:
        init_db()
    except Exception as e:
        print(f"[HATA] Veritabanı bağlantısı kurulamadı: {e}")
        print("  → config/settings.toml dosyasındaki DB ayarlarını kontrol edin.")
        sys.exit(1)

    # UI başlat
    app = BISTApp()
    app.mainloop()


if __name__ == "__main__":
    main()
