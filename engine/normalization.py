"""
engine/normalization.py
Tüm risk bileşenlerini 0-1 arasına normalize eden yardımcı modül.
Yüksek değer = yüksek risk.
"""


def clamp(value: float, min_val: float = 0.0, max_val: float = 1.0) -> float:
    return max(min_val, min(max_val, value))


def normalize_ratio(value: float, low: float, high: float) -> float:
    """
    value'yu [low, high] aralığına göre 0-1'e çeker.
    value <= low → 0 (düşük risk), value >= high → 1 (yüksek risk).
    """
    if value is None:
        return 0.5   # bilinmiyorsa nötr
    if high == low:
        return 0.5
    return clamp((value - low) / (high - low))


def normalize_inverse(value: float, low: float, high: float) -> float:
    """
    Düşük değer = yüksek risk (ör. doluluk oranı, CAR).
    value >= high → 0 (iyi), value <= low → 1 (riskli).
    """
    return 1.0 - normalize_ratio(value, low, high)


# ─── Sektör Bazlı Normalizasyon Fonksiyonları ────────────────────────────────

def norm_beta(beta: float) -> float:
    """Beta: 0-3 aralığı referans."""
    return normalize_ratio(beta, 0.5, 2.5)


def norm_debt_equity(ratio: float) -> float:
    """Borç/Özkaynak: 0.5-3.0 referans."""
    return normalize_ratio(ratio, 0.5, 3.0)


def norm_nav_discount(discount: float) -> float:
    """
    NAV İskontosu: 0 = piyasa fiyatı = NAV, 1 = tam değerinde.
    Yüksek iskonto = düşük risk (ucuz). Burada tersine çevir:
    İskonto büyükse risk düşüktür → inverse normalization.
    Ancak burada 'risk' değil 'iskonto riski' (yani iskonto kapanmazsa risk):
    0 iskonto → yüksek değerleme riski (pahalı) → 1
    100% iskonto → potansiyel değer tuzağı riski → 0.5
    Sektör için 0-0.7 aralığı referans.
    """
    return normalize_ratio(discount, 0.0, 0.7)


def norm_doluluk(rate: float) -> float:
    """GYO doluluk oranı: yüksek doluluk = düşük risk."""
    return normalize_inverse(rate, 0.5, 0.95)


def norm_npl(npl: float) -> float:
    """Takipteki kredi oranı: %1-10 referans."""
    return normalize_ratio(npl, 0.01, 0.10)


def norm_car(car: float) -> float:
    """Sermaye yeterlilik rasyosu: yüksek = iyi."""
    return normalize_inverse(car, 0.08, 0.20)


def norm_roe_volatility(roe: float) -> float:
    """ROE volatilitesi proxy: düşük ROE = yüksek risk."""
    return normalize_inverse(roe, 0.0, 0.25)


def norm_cash_burn(fcf: float, revenue: float) -> float:
    """Nakit yakma: FCF/Revenue oranı. Negatif = kötü."""
    if revenue is None or revenue == 0:
        return 0.5
    ratio = (fcf or 0) / revenue
    # -0.3 den 0.1 e normalize (negatif FCF → yüksek risk)
    return normalize_ratio(-ratio, -0.1, 0.3)


def norm_current_ratio(current_ratio: float) -> float:
    """Cari oran: 1'in altı riskli."""
    return normalize_inverse(current_ratio, 0.5, 2.0)


def norm_inventory_turnover(days: float) -> float:
    """Stok devir hızı (gün): yüksek gün = risk."""
    return normalize_ratio(days, 30, 180)


def norm_margin_volatility(margin: float) -> float:
    """Net marj volatilitesi proxy: düşük marj = risk."""
    return normalize_inverse(margin, -0.05, 0.15)


def norm_ebitda_growth_vol(ebitda_margin: float) -> float:
    """FAVÖK büyüme volatilitesi proxy."""
    return normalize_inverse(ebitda_margin, 0.0, 0.20)


def norm_commodity_sensitivity(beta: float) -> float:
    """Emtia hassasiyeti beta ile proxy edilir."""
    return normalize_ratio(beta, 0.5, 2.0)


def norm_debt_ebitda(ratio: float) -> float:
    """Borç/FAVÖK: 0-6 referans."""
    return normalize_ratio(ratio, 1.0, 6.0)


def norm_peg(peg: float) -> float:
    """PEG oranı: 0-3 referans. Yüksek PEG = değerleme riski."""
    return normalize_ratio(peg, 0.5, 3.0)
