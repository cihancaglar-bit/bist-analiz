"""
engine/base.py
Tüm sektör analizörlerinin türediği abstract sınıf.
Strategy Pattern: yeni sektör → yeni sınıf, mevcut kod değişmez.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional
import json

from data.models import FinancialData


@dataclass
class AnalysisOutput:
    ticker:           str
    sector:           str
    fair_value:       Optional[float]
    market_price:     Optional[float]
    discount_pct:     Optional[float]   # pozitif = ucuz, negatif = pahalı
    risk_score:       float             # 0-1
    risk_label:       str               # "Düşük" / "Orta" / "Yüksek"
    valuation_method: str
    score_breakdown:  dict = field(default_factory=dict)
    data_quality:     str = "Tam"       # "Tam" / "Kısmi" / "Yetersiz"

    def risk_label_from_score(self):
        if self.risk_score < 0.33:
            return "Düşük"
        elif self.risk_score < 0.66:
            return "Orta"
        return "Yüksek"

    def score_breakdown_json(self) -> str:
        return json.dumps(self.score_breakdown, ensure_ascii=False)

    def to_repo_dict(self) -> dict:
        return {
            "ticker":           self.ticker,
            "sector":           self.sector,
            "fair_value":       self.fair_value,
            "market_price":     self.market_price,
            "discount_pct":     self.discount_pct,
            "risk_score":       self.risk_score,
            "risk_label":       self.risk_label_from_score(),
            "valuation_method": self.valuation_method,
            "score_breakdown":  self.score_breakdown_json(),
            "data_quality":     self.data_quality,
        }


class BaseSectorAnalyzer(ABC):
    """
    Her sektör bu sınıfı extend eder.
    Sadece calculate_fair_value() ve calculate_risk_score() implement edilir.
    """

    SECTOR_NAME: str = "Bilinmeyen"
    VALUATION_METHOD: str = "Bilinmeyen"

    def analyze(self, fd: FinancialData) -> AnalysisOutput:
        """Ana giriş noktası. Override etme, alt metodları implement et."""
        missing = self._check_data_quality(fd)
        quality = "Tam" if not missing else ("Kısmi" if len(missing) < 4 else "Yetersiz")

        fair_value = self.calculate_fair_value(fd)
        risk_score, breakdown = self.calculate_risk_score(fd)

        mp = fd.market_price
        discount = None
        if fair_value and mp and mp > 0:
            discount = round((fair_value - mp) / mp * 100, 2)

        return AnalysisOutput(
            ticker=fd.ticker,
            sector=self.SECTOR_NAME,
            fair_value=round(fair_value, 4) if fair_value else None,
            market_price=mp,
            discount_pct=discount,
            risk_score=round(risk_score, 4),
            risk_label="",   # to_repo_dict içinde doldurulur
            valuation_method=self.VALUATION_METHOD,
            score_breakdown=breakdown,
            data_quality=quality,
        )

    @abstractmethod
    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        """Adil fiyat hesabı. None dönebilir (veri yetersizse)."""
        ...

    @abstractmethod
    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        """
        Risk skoru ve bileşen kırılımı.
        Returns: (0-1 arası skor, {"bileşen": değer, ...})
        """
        ...

    def _check_data_quality(self, fd: FinancialData) -> list[str]:
        """None olan kritik alanları listeler."""
        critical = ["market_price", "equity", "revenue", "net_income"]
        return [f for f in critical if getattr(fd, f) is None]
