"""
fetcher/data_fetcher.py
yfinance + borsapy → PostgreSQL pipeline.

Strateji:
- Tüm hisseler: borsapy birincil (TRY/KAP bazlı), yfinance beta/roe/fiyat için ikincil
- borsapy veri döndüremediği hisseler (BORSAPY_NO_DATA): sadece yfinance
- NaN toleranslı: eksik veri sistemi çökertemez.

Optimizasyon:
- fetch_single: borsapy + yfinance eş zamanlı (ThreadPoolExecutor ile concurrent)
- fetch_all: max_workers=16 (önceki: 8)
- BORSAPY_NO_DATA listesindeki hisseler için gereksiz HTTP çağrısı yapılmaz
"""
import math
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Callable, Optional

import yfinance as yf

from config.loader import get_config, get_sector, get_all_tickers
from data.repository import StockRepository, FinancialRepository

logger = logging.getLogger(__name__)

# borsapy'den veri alinamayan hisseler; bunlar icin sadece yfinance kullanilir.
# Bos birakilirsa her hisse icin borsapy denenir, basarisiz olursa otomatik
# olarak yfinance'e dusulur (guvenli varsayilan).
BORSAPY_NO_DATA = set()


def _safe(value):
    """NaN ve inf değerleri None'a çevirir."""
    if value is None:
        return None
    try:
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    except (TypeError, ValueError):
        return None


def _extract_scalar(series_or_df, key: str, fallback=None):
    """
    DataFrame veya Series'ten güvenli değer çeker.
    yfinance bazen Series, bazen DataFrame döndürür.
    """
    try:
        if series_or_df is None or series_or_df.empty:
            return fallback
        if hasattr(series_or_df, "iloc"):
            val = series_or_df.iloc[0] if series_or_df.ndim == 1 else series_or_df.iloc[0, 0]
        else:
            val = series_or_df
        return _safe(float(val)) if val is not None else fallback
    except Exception:
        return fallback


def _fetch_yfinance(ticker: str) -> dict:
    """yfinance'dan ham veri çeker. fetch_single içinde concurrent kullanılır."""
    yf_obj = yf.Ticker(ticker)
    info   = yf_obj.info or {}
    bs     = yf_obj.balance_sheet
    inc    = yf_obj.financials
    cf     = yf_obj.cashflow

    def get_bs(key):
        try:
            return _safe(float(bs.loc[key].iloc[0])) if key in bs.index else None
        except Exception:
            return None

    def get_inc(key):
        try:
            return _safe(float(inc.loc[key].iloc[0])) if key in inc.index else None
        except Exception:
            return None

    def get_cf(key):
        try:
            return _safe(float(cf.loc[key].iloc[0])) if key in cf.index else None
        except Exception:
            return None

    return {
        "info": info,
        "market_price":        _safe(info.get("currentPrice") or info.get("regularMarketPrice")),
        "market_cap":          _safe(info.get("marketCap")),
        "shares_outstanding":  _safe(info.get("sharesOutstanding")),
        "total_assets":        get_bs("Total Assets"),
        "total_liabilities":   get_bs("Total Liabilities Net Minority Interest"),
        "equity":              get_bs("Stockholders Equity"),
        "total_debt":          get_bs("Total Debt"),
        "cash":                get_bs("Cash And Cash Equivalents"),
        "current_assets":      get_bs("Current Assets"),
        "current_liabilities": get_bs("Current Liabilities"),
        "inventory":           get_bs("Inventory"),
        "revenue":             get_inc("Total Revenue"),
        "gross_profit":        get_inc("Gross Profit"),
        "operating_income":    get_inc("Operating Income"),
        "net_income":          get_inc("Net Income"),
        "ebitda":              get_inc("EBITDA"),
        "operating_cashflow":  get_cf("Operating Cash Flow"),
        "capex":               get_cf("Capital Expenditure"),
        "free_cashflow":       get_cf("Free Cash Flow"),
        "pe_ratio":            _safe(info.get("trailingPE")),
        "pb_ratio":            _safe(info.get("priceToBook")),
        "ps_ratio":            _safe(info.get("priceToSalesTrailing12Months")),
        "roe":                 _safe(info.get("returnOnEquity")),
        "beta":                _safe(info.get("beta")),
        "npl_ratio":           None,
        "car":                 None,
        "nav":                 None,
        "fetch_source":        "yfinance",
    }


def fetch_single(ticker: str, force: bool = False) -> dict:
    """
    Tek hisse için veri çeker ve DB'ye yazar.
    borsapy + yfinance eş zamanlı çalışır (concurrent).
    Returns: {"ticker": ..., "status": "ok"|"fresh"|"error", "detail": ...}
    """
    from fetcher.borsapy_fetcher import fetch_borsapy

    if not force and FinancialRepository.is_fresh(ticker):
        logger.debug(f"[SKIP] {ticker} verisi taze.")
        return {"ticker": ticker, "status": "fresh", "detail": "24h içinde güncellendi"}

    try:

        # borsapy + yfinance CONCURRENT çalıştır
        skip_borsapy = ticker in BORSAPY_NO_DATA

        bp_data  = None
        yf_data  = None

        if skip_borsapy:
            # Sadece yfinance
            yf_data = _fetch_yfinance(ticker)
        else:
            # İkisi paralel
            with ThreadPoolExecutor(max_workers=2) as inner:
                fut_bp = inner.submit(fetch_borsapy, ticker)
                fut_yf = inner.submit(_fetch_yfinance, ticker)
                bp_data = fut_bp.result()
                yf_data = fut_yf.result()

        # yfinance base
        data = {k: v for k, v in yf_data.items() if k != "info"}
        info = yf_data.get("info", {})

        # NAV tahmini: equity / shares (GYO için baz)
        if data["equity"] and data["shares_outstanding"] and data["shares_outstanding"] > 0:
            data["nav"] = _safe(data["equity"] / data["shares_outstanding"])

        # borsapy merge: finansal tablo alanlarını borsapy ile override et
        if bp_data:
            for field in ["equity", "total_assets", "total_liabilities", "total_debt",
                          "cash", "revenue", "gross_profit", "operating_income",
                          "net_income", "ebitda", "operating_cashflow", "free_cashflow",
                          "shares_outstanding"]:
                if bp_data.get(field) is not None:
                    data[field] = bp_data[field]

            # Fiyat: yfinance daha güncel, sadece yoksa borsapy kullan
            if bp_data.get("market_price") and not data.get("market_price"):
                data["market_price"] = bp_data["market_price"]

            # Shares cross-check
            if bp_data.get("shares_outstanding") and data.get("shares_outstanding"):
                yf_shares = yf_data.get("shares_outstanding", 0) or 0
                bp_shares = bp_data["shares_outstanding"]
                if yf_shares > 0 and abs(yf_shares - bp_shares) / bp_shares > 0.3:
                    logger.warning(
                        f"[SHARES] {ticker}: yf={yf_shares:.0f} bp={bp_shares:.0f} -> borsapy kullanılıyor"
                    )
                    data["shares_outstanding"] = bp_shares

            # NAV güncelle
            if data["equity"] and data["shares_outstanding"] and data["shares_outstanding"] > 0:
                data["nav"] = _safe(data["equity"] / data["shares_outstanding"])

            data["fetch_source"]        = "yfinance+borsapy"
            data["data_source_detail"]  = "yfinance+borsapy"
        else:
            reason = "borsapy_failed->yfinance"
            data["data_source_detail"] = reason
            if True:
                logger.warning(f"[borsapy] {ticker} başarısız, yfinance kullanılıyor")

        # Sanity check: current_assets, nakiti (cash) icermek zorunda, yani
        # cash > current_assets olamaz. ENKAI vakasinda gorulen bu durum,
        # yfinance'in bazi kalemleri farkli kur/birimde (ör. USD) dondurmesinden
        # kaynaklaniyor -> current_assets/current_liabilities birbiriyle tutarsiz
        # olcekte kalir. Boyle bir uyumsuzluk tespit edilirse ikisini de None'a
        # cekip asagi akan risk hesaplarinin (Cari_oran vb.) bozuk veriyle
        # calismasini engelliyoruz.
        ca = data.get("current_assets")
        cl = data.get("current_liabilities")
        cash_v = data.get("cash")
        if ca is not None and cash_v is not None and ca < cash_v:
            logger.warning(
                f"[SANITY] {ticker}: current_assets ({ca}) < cash ({cash_v}) "
                f"-- olasi birim/kur uyumsuzlugu, current_assets ve "
                f"current_liabilities None'a cekiliyor."
            )
            data["current_assets"] = None
            data["current_liabilities"] = None

        # Stock tablosunu güncelle
        name   = info.get("longName") or info.get("shortName") or ticker
        sector = get_sector(ticker)
        StockRepository.upsert(ticker, name, sector)

        # FinancialData UPSERT
        period = datetime.utcnow().strftime("%Y-%m-%d")
        FinancialRepository.upsert(ticker, period, data)

        logger.info(f"[OK] {ticker} verisi güncellendi. kaynak={data.get('fetch_source')}")
        return {"ticker": ticker, "status": "ok", "detail": "Güncellendi"}

    except Exception as e:
        logger.error(f"[ERR] {ticker}: {e}")
        return {"ticker": ticker, "status": "error", "detail": str(e)}


def fetch_all(
    tickers: Optional[list] = None,
    force: bool = False,
    progress_callback: Optional[Callable[[str, int, int], None]] = None
) -> list[dict]:
    """
    Tüm hisseler için paralel veri çekimi.
    progress_callback(ticker, done, total) → UI progress bar için.
    """
    if tickers is None:
        tickers = get_all_tickers()

    max_workers = get_config()["fetcher"]["max_workers"]
    results = []
    total   = len(tickers)
    done    = 0

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(fetch_single, t, force): t for t in tickers}
        for future in as_completed(futures):
            result = future.result()
            results.append(result)
            done += 1
            if progress_callback:
                progress_callback(result["ticker"], done, total)

    ok    = sum(1 for r in results if r["status"] == "ok")
    fresh = sum(1 for r in results if r["status"] == "fresh")
    err   = sum(1 for r in results if r["status"] == "error")
    logger.info(f"[FETCH] Tamamlandı: {ok} güncellendi, {fresh} taze, {err} hata.")
    return results

