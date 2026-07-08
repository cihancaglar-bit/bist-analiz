"""
data/repository.py
Repository Pattern: UI ve Engine asla DB'ye doğrudan bağlanmaz.
Tüm CRUD işlemleri buradan geçer.
"""
from datetime import datetime, timedelta
from typing import Optional
import json

from sqlalchemy import func, or_
from sqlalchemy.dialects.postgresql import insert as pg_insert

from data.database import get_session
from data.models import Stock, FinancialData, AnalysisResult
from config.loader import get_config, get_all_tickers


class StockRepository:
    """Hisse ana kayıtları."""

    @staticmethod
    def upsert(ticker: str, name: str, sector: str):
        with get_session() as s:
            stmt = pg_insert(Stock).values(
                ticker=ticker, name=name, sector=sector, updated_at=datetime.utcnow()
            ).on_conflict_do_update(
                index_elements=["ticker"],
                set_={"name": name, "sector": sector, "updated_at": datetime.utcnow()}
            )
            s.execute(stmt)

    @staticmethod
    def get_all() -> list[Stock]:
        with get_session() as s:
            return s.query(Stock).all()

    @staticmethod
    def get_by_sector(sector: str) -> list[Stock]:
        with get_session() as s:
            return s.query(Stock).filter(Stock.sector == sector).all()


class FinancialRepository:
    """Finansal veri CRUD."""

    @staticmethod
    def upsert(ticker: str, period: str, data: dict):
        data["ticker"] = ticker
        data["period"] = period
        data["fetched_at"] = datetime.utcnow()

        with get_session() as s:
            stmt = pg_insert(FinancialData).values(**data).on_conflict_do_update(
                constraint="uq_ticker_period",
                set_={k: v for k, v in data.items() if k not in ("ticker", "period")}
            )
            s.execute(stmt)

    @staticmethod
    def get_latest(ticker: str) -> Optional[FinancialData]:
        with get_session() as s:
            return (
                s.query(FinancialData)
                .filter(FinancialData.ticker == ticker)
                .order_by(FinancialData.fetched_at.desc())
                .first()
            )

    @staticmethod
    def is_fresh(ticker: str) -> bool:
        hours = get_config()["fetcher"]["freshness_hours"]
        record = FinancialRepository.get_latest(ticker)
        if record is None:
            return False
        age = datetime.utcnow() - record.fetched_at
        return age < timedelta(hours=hours)

    @staticmethod
    def get_all_latest() -> list[FinancialData]:
        with get_session() as s:
            subq = (
                s.query(
                    FinancialData.ticker,
                    func.max(FinancialData.fetched_at).label("max_fetched")
                )
                .group_by(FinancialData.ticker)
                .subquery()
            )
            return (
                s.query(FinancialData)
                .join(
                    subq,
                    (FinancialData.ticker == subq.c.ticker) &
                    (FinancialData.fetched_at == subq.c.max_fetched)
                )
                .all()
            )


class AnalysisRepository:
    """Analiz sonuçları CRUD."""

    @staticmethod
    def upsert(result: dict):
        result["calculated_at"] = datetime.utcnow()
        with get_session() as s:
            stmt = pg_insert(AnalysisResult).values(**result).on_conflict_do_update(
                constraint="uq_analysis_ticker",
                set_={k: v for k, v in result.items() if k != "ticker"}
            )
            s.execute(stmt)

    @staticmethod
    def get_all() -> list[AnalysisResult]:
        with get_session() as s:
            return s.query(AnalysisResult).order_by(
                AnalysisResult.discount_pct.desc()
            ).all()

    @staticmethod
    def get_by_ticker(ticker: str) -> Optional[AnalysisResult]:
        with get_session() as s:
            return (
                s.query(AnalysisResult)
                .filter(AnalysisResult.ticker == ticker)
                .first()
            )

    @staticmethod
    def delete(ticker: str):
        """Sektor atamasi degisip analizor kalmayan hisselerin eski
        AnalysisResult kaydini temizler (GSRAY/BJKAS vakasi, 08 Tem 2026:
        analizorsuz hisseler icin run_single upsert yapmiyordu, eski
        kayit ekranda yanlis sektor/deger ile kalmaya devam ediyordu)."""
        with get_session() as s:
            s.query(AnalysisResult).filter(AnalysisResult.ticker == ticker).delete()

    @staticmethod
    def get_screener(
        sector: str = None,
        max_risk: float = 1.0,
        min_discount: float = 0.0
    ) -> list[AnalysisResult]:
        """
        Screener filtresi.
        Sadece settings.toml'daki aktif ticker'ları döndürür.
        DB'de eski/silinmiş hisseler varsa göstermez.
        """
        active_tickers = set(get_all_tickers())

        with get_session() as s:
            q = s.query(AnalysisResult)

            # Sadece aktif ticker'lar
            q = q.filter(AnalysisResult.ticker.in_(active_tickers))

            if sector and sector != "Tümü":
                q = q.filter(AnalysisResult.sector == sector)
            q = q.filter(AnalysisResult.risk_score <= max_risk)
            # Adil deger hesaplanamayanlar (NULL) filtreye takilmasin;
            # listenin sonunda gorunsun.
            q = q.filter(or_(AnalysisResult.discount_pct >= min_discount,
                             AnalysisResult.discount_pct.is_(None)))
            return q.order_by(AnalysisResult.discount_pct.desc().nullslast()).all()
