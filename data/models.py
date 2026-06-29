"""
data/models.py
SQLAlchemy ORM modelleri. Tüm finansal veri buradan yönetilir.
"""
from datetime import datetime
from sqlalchemy import (
    Column, String, Float, DateTime, Text, Integer, UniqueConstraint
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class Stock(Base):
    """Hisse ana tablosu."""
    __tablename__ = "stocks"

    id         = Column(Integer, primary_key=True, autoincrement=True)
    ticker     = Column(String(20), unique=True, nullable=False, index=True)
    name       = Column(String(200))
    sector     = Column(String(50))
    updated_at = Column(DateTime, default=datetime.utcnow)

    def __repr__(self):
        return f"<Stock {self.ticker} [{self.sector}]>"


class FinancialData(Base):
    """
    Hisse başına finansal veriler.
    Her ticker için tek satır tutulur (UPSERT mantığı).
    """
    __tablename__ = "financial_data"

    id     = Column(Integer, primary_key=True, autoincrement=True)
    ticker = Column(String(20), nullable=False, index=True)
    period = Column(String(20), nullable=False)   # ör. "2024-12-31"

    # Fiyat & Piyasa
    market_price   = Column(Float)
    market_cap     = Column(Float)
    shares_outstanding = Column(Float)

    # Bilanço
    total_assets       = Column(Float)
    total_liabilities  = Column(Float)
    equity             = Column(Float)
    total_debt         = Column(Float)
    cash               = Column(Float)
    current_assets     = Column(Float)
    current_liabilities= Column(Float)
    inventory          = Column(Float)

    # Gelir Tablosu
    revenue        = Column(Float)
    gross_profit   = Column(Float)
    operating_income = Column(Float)
    net_income     = Column(Float)
    ebitda         = Column(Float)

    # Nakit Akışı
    operating_cashflow = Column(Float)
    capex              = Column(Float)
    free_cashflow      = Column(Float)

    # Oranlar (yfinance'dan direkt gelen)
    pe_ratio    = Column(Float)
    pb_ratio    = Column(Float)
    ps_ratio    = Column(Float)
    roe         = Column(Float)
    beta        = Column(Float)
    npl_ratio   = Column(Float)   # Bankacılık: Takipteki Kredi Oranı
    car         = Column(Float)   # Bankacılık: Sermaye Yeterlilik Rasyosu

    # GYO özel
    nav                  = Column(Float)   # Net Varlik Degeri (manuel veya hesaplanmis)
    investment_property  = Column(Float)   # Yatirim Amacli Gayrimenkuller (borsapy XI_29)

    # Gelir tablosu - detay kalemler
    net_income_parent    = Column(Float)   # Ana Ortaklik Paylari (azinlik haric)
    net_income_minority  = Column(Float)   # Azinlik Paylari
    deferred_tax         = Column(Float)   # Ertelenmis Vergi Geliri (Gideri) - non-cash
    core_operating_income = Column(Float)  # Esas Faaliyet Kari = FAA.KARI - Diger Faal.Gel/Gid
    investment_income    = Column(Float)   # Yatirim Faaliyetlerinden Gelirler (tek seferlik)

    # Hesaplanmis karlılık metrikleri
    roa                  = Column(Float)   # Return on Assets = net_income / total_assets
    roe_calc             = Column(Float)   # Return on Equity = net_income_parent / equity
    roic                 = Column(Float)   # Return on Invested Capital

    # Meta
    fetch_source        = Column(String(50), default="yfinance")
    fetched_at          = Column(DateTime, default=datetime.utcnow)
    raw_notes           = Column(Text)   # NaN/eksik alan logları
    data_source_detail  = Column(String(100))  # "yfinance", "borsapy", "yfinance+borsapy", "borsapy_failed->yfinance"

    __table_args__ = (
        UniqueConstraint("ticker", "period", name="uq_ticker_period"),
    )

    def __repr__(self):
        return f"<FinancialData {self.ticker} {self.period}>"


class AnalysisResult(Base):
    """
    Hesaplama motorunun ürettiği sonuçlar.
    Her çalıştırmada UPSERT edilir.
    """
    __tablename__ = "analysis_results"

    id              = Column(Integer, primary_key=True, autoincrement=True)
    ticker          = Column(String(20), nullable=False, index=True)
    sector          = Column(String(50))

    fair_value      = Column(Float)    # Hesaplanan adil fiyat
    market_price    = Column(Float)    # Hesaplama anındaki piyasa fiyatı
    discount_pct    = Column(Float)    # İskonto % (pozitif = ucuz)
    risk_score      = Column(Float)    # 0-1 arası (1 = yüksek risk)
    risk_label      = Column(String(20))  # "Düşük" / "Orta" / "Yüksek"

    valuation_method = Column(String(50))  # Kullanılan değerleme yöntemi
    score_breakdown  = Column(Text)        # JSON: risk bileşenleri detayı
    data_quality     = Column(String(50))  # "Tam" / "Kısmi" / "Yetersiz"

    calculated_at   = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("ticker", name="uq_analysis_ticker"),
    )

    def __repr__(self):
        return f"<AnalysisResult {self.ticker} fair={self.fair_value} risk={self.risk_score}>"

