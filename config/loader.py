"""
config/loader.py
Merkezi config yükleyici. settings.toml'dan okur.
"""
import sys
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib as tomli
else:
    import tomli

_CONFIG_PATH = Path(__file__).parent / "settings.toml"
_config = None


def get_config() -> dict:
    global _config
    if _config is None:
        with open(_CONFIG_PATH, "rb") as f:
            _config = tomli.load(f)
    return _config


def get_db_url() -> str:
    cfg = get_config()["database"]
    return (
        f"postgresql+psycopg2://{cfg['user']}:{cfg['password']}"
        f"@{cfg['host']}:{cfg['port']}/{cfg['name']}"
    )


def get_sector(ticker: str) -> str:
    mapping = get_config()["sectors"]["mapping"]
    return mapping.get(ticker, "Diger")


def get_all_tickers() -> list[str]:
    return list(get_config()["sectors"]["mapping"].keys())


# TOML anahtarlari ASCII olmak zorunda: Turkce karakter iceren
# sektor adlari burada ASCII karsiligina esleniyor.
_SECTOR_KEY_MAP = {
    "Bankacılık":         "Bankacilik",
    "Sigorta":            "Sigorta",
    "GYO":                "GYO",
    "Holding":            "Holding",
    "Teknoloji":          "Teknoloji",
    "Yazılım":            "Yazilim",
    "Telekomünikasyon":   "Telekomunikasyon",
    "Enerji":             "Enerji",
    "Perakende":          "Perakende",
    "Otomotiv":           "Otomotiv",
    "Sanayi":             "Sanayi",
    "Kimya":              "Kimya",
    "Gıda":               "Gida",
    "TuketiciElektronik": "TuketiciElektronik",
    "Cimento":            "Cimento",
    "Insaat":             "Insaat",
    "Turizm":             "Turizm",
    "Havayolu":           "Havayolu",
    "Ulasim":             "Ulasim",
    "SaglikEgitim":       "SaglikEgitim",
    "Madencilik":         "Madencilik",
    "GirIsim":            "GirIsim",
}


def get_multiples(sector: str) -> dict:
    multiples = get_config()["valuation"]["multiples"]
    key = _SECTOR_KEY_MAP.get(sector, sector)
    return multiples.get(key, {})
