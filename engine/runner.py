"""
engine/runner.py
Hesaplama motoru çalıştırıcısı.
DB'den tüm finansal veriyi çeker → sektör analizörüne gönderir → sonucu kaydeder.
"""
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, Optional

from config.loader import get_config, get_sector
from data.repository import FinancialRepository, AnalysisRepository
from engine.sectors import get_analyzer

logger = logging.getLogger(__name__)


def run_single(ticker: str) -> dict:
    """Tek hisse analizi. Repository'den veri çeker, motoru çalıştırır."""
    fd = FinancialRepository.get_latest(ticker)
    if fd is None:
        return {"ticker": ticker, "status": "no_data"}

    sector = get_sector(ticker)
    analyzer = get_analyzer(sector)
    if analyzer is None:
        # Sektor atamasi degisip analizor kalmadiysa eski AnalysisResult
        # ekranda yanlis sektor/deger ile kalmaya devam etmesin (GSRAY/BJKAS
        # vakasi, 08 Tem 2026).
        AnalysisRepository.delete(ticker)
        logger.warning(f"[SKIP] {ticker}: '{sector}' için analizör yok.")
        return {"ticker": ticker, "status": "no_analyzer", "sector": sector}

    try:
        result = analyzer.analyze(fd)
        AnalysisRepository.upsert(result.to_repo_dict())
        logger.info(
            f"[OK] {ticker} | FV={result.fair_value} "
            f"İskonto={result.discount_pct}% Risk={result.risk_score}"
        )
        return {"ticker": ticker, "status": "ok", "result": result}
    except Exception as e:
        logger.error(f"[ERR] {ticker} analiz hatası: {e}")
        return {"ticker": ticker, "status": "error", "detail": str(e)}


def run_all(
    tickers: Optional[list] = None,
    progress_callback: Optional[Callable[[str, int, int], None]] = None
) -> list[dict]:
    """Tüm hisseler için paralel analiz."""
    from data.repository import StockRepository

    if tickers is None:
        stocks = StockRepository.get_all()
        tickers = [s.ticker for s in stocks]

    max_workers = get_config()["fetcher"]["max_workers"]
    results = []
    total = len(tickers)
    done  = 0

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(run_single, t): t for t in tickers}
        for future in as_completed(futures):
            r = future.result()
            results.append(r)
            done += 1
            if progress_callback:
                progress_callback(r["ticker"], done, total)

    ok      = sum(1 for r in results if r["status"] == "ok")
    err     = sum(1 for r in results if r["status"] == "error")
    no_ana  = sum(1 for r in results if r["status"] == "no_analyzer")
    no_data = sum(1 for r in results if r["status"] == "no_data")
    logger.info(f"[ENGINE] Tamamlandı: {ok} analiz edildi, {err} hata, "
                f"{no_ana} analizörsüz, {no_data} verisiz.")
    return results
