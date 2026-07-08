
def _normalized_net_income(fd):
    base_ni = getattr(fd, "net_income_parent", None) or fd.net_income
    if not base_ni:
        return None
    deferred = getattr(fd, "deferred_tax", None) or 0
    adj_ni = base_ni - deferred
    inv_inc = getattr(fd, "investment_income", None) or 0
    op_inc  = fd.operating_income or 0
    if inv_inc > 0 and op_inc > 0 and inv_inc > op_inc * 2:
        adj_ni = adj_ni - inv_inc
    return adj_ni if adj_ni > 0 else None

"""
engine/sectors.py
16 sektör analizörü - BIST resmi sınıflandırmasına göre.

Yeni sektörler: Yazılım, Telekomünikasyon, Otomotiv, Kimya, Gıda,
TüketiciElektronik, Çimento, İnşaat, Turizm, Ulaşım, SağlıkEğitim, Madencilik, Sigorta

THY düzeltmesi: UFRS16 operasyonel kira borcu ayrıştırıldı
LOGO düzeltmesi: Yazılım için sektör medyan F/K kullanılıyor
"""
from typing import Optional

from data.models import FinancialData
from engine.base import BaseSectorAnalyzer
from engine.normalization import (
    norm_beta, norm_debt_equity, norm_nav_discount,
    norm_roe_volatility, norm_cash_burn,
    norm_current_ratio, norm_inventory_turnover, norm_margin_volatility,
    norm_ebitda_growth_vol, norm_commodity_sensitivity, norm_debt_ebitda,
    clamp, normalize_inverse
)
from config.loader import get_multiples


def _get_shares(fd: FinancialData) -> Optional[float]:
    """shares_outstanding cross-check: market_cap/price ile %50+ sapma varsa düzelt."""
    if not (fd.shares_outstanding and fd.shares_outstanding > 0):
        return None
    shares = fd.shares_outstanding
    if fd.market_cap and fd.market_price and fd.market_price > 0:
        implied = fd.market_cap / fd.market_price
        if implied > 0 and (shares / implied < 0.5 or shares / implied > 2.0):
            return implied
    return shares


def _calc_net_debt(fd: FinancialData, ebitda: float, cap_x: float = 10.0) -> float:
    """
    Net borç hesabı.

    Öncelik sırası:
    1. total_debt - cash  (finansal borç, en doğru)
    2. total_liabilities * 0.40 - cash  (tüm pasifin ~%40'ı finansal borç, kaba proxy)
    3. current_liabilities * 1.5 - cash  (sadece kv varsa, tahmin)
    4. 0  (hiçbir şey yoksa nötr)

    Neden total_liabilities direkt kullanmıyoruz:
    - total_liabilities = finansal borç + ticari borç + karşılıklar + ertelenmiş gelir...
    - Ticari borçlar "bedava" finansman, net borca dahil etmek adil fiyatı bastırır
    - %60 faktörü: BIST'te ortalama ticari/diğer yük oranı ~%35-45

    Güvenlik katmanları:
    - Net borç max EBITDA * cap_x (UFRS16, kira vb. şişmeyi önler)
    - Net nakit avantajı max EBITDA * 2.0 (sonsuz kalmaz, gerçekçi)
    """
    cash = fd.cash or 0

    # Yöntem seçimi:
    # Problem: yfinance/borsapy total_debt = total_liabilities veriyor (UFRS16)
    # Çözüm: total_debt == total_liabilities ise güvenilmez, 0.40 faktörü uygula
    #
    # Yöntem 1: total_debt GÜVENILIR ise kullan
    #   -> total_debt < total_liabilities * 0.95 ise gerçek finansal borç
    #   -> Aksi halde (esit veya cok yakin) total_liabilities * 0.40 kullan
    #
    # Yöntem 2: total_liabilities * 0.40
    #   Operasyonel yukumlulukler (ticari borc, ertelenmiş gelir, UFRS16 kira)
    #   toplam yukumluluklerim ~%55-60'ini olusturur; gercek finansal borc ~%40
    #
    # Yöntem 3: current_liabilities proxy

    td = fd.total_debt
    tl = fd.total_liabilities

    if td is not None and td > 0 and tl is not None and tl > 0:
        # DB'de total_debt = total_liabilities ise (borsapy/yfinance sorunu):
        # Gercek finansal borcu tahmin et:
        #   Toplam varlik - ozkaynak = toplam yukumluluk
        #   Bunun icinde ticari borc, ertelenmiş gelir, UFRS16 kira var.
        #   Yfinance Long Term Debt + Short Term Debt = gercek finansal borc
        #   Biz bunu ayiramiyoruz; equity/assets orani ile proxy:
        #     fin_debt = total_assets * (1 - equity/total_assets) * 0.45
        #   %45: BIST sirketlerinde finansal borcun toplam pasife orani
        if td >= tl * 0.95:
            # total_debt == total_liabilities -> UFRS16/borsapy proxy sorunu
            ta = fd.total_assets
            eq = fd.equity
            if ta and eq and ta > 0:
                # Toplam pasif = TA - EQ; bunun %45'i finansal borc tahmini
                fin_debt_est = (ta - eq) * 0.45
            else:
                fin_debt_est = tl * 0.40
            raw = fin_debt_est - cash
        else:
            # total_debt < total_liabilities -> gercek finansal borc
            raw = td - cash
    elif td is not None and td > 0:
        raw = td - cash
    elif tl is not None and fd.equity is not None:
        fin_debt_est = tl * 0.40
        raw = fin_debt_est - cash
    elif fd.current_liabilities is not None:
        est_fin = fd.current_liabilities * 1.5
        raw = est_fin - cash
    else:
        raw = 0.0

    if raw >= 0:
        # Net borç: EBITDA * cap_x üstüne çıkmasın
        return min(raw, ebitda * cap_x)
    else:
        # Net nakit: max EBITDA * 2 kadar avantaj (2 yıllık nakit)
        return max(raw, -(ebitda * 2.0))


def _ev_ebitda_fair(fd: FinancialData, multiple: float, net_debt_cap_x: float = 10.0) -> Optional[float]:
    """
    EV/EBITDA adil fiyat hesabı.
    Net borç _calc_net_debt ile hesaplanır (yfinance total_debt kullanılmaz).

    EBITDA Sanity Check:
      EBITDA/Revenue > %50 ise veri kirli kabul edilir (kur farkı, yeniden değerleme,
      tek seferlik kalemler gelir tablosuna karışmış olabilir).
      Bu durumda EV/EBITDA yerine EV/Revenue (PS bazlı) fallback devreye girer.
      Eşik %50: normal sektörlerde EBITDA marjı bu seviyeyi geçmez;
      yüksek marjlı yazılım/telekimde bile %50 üstü nadir.
    """
    shares = _get_shares(fd)
    if not (fd.ebitda and fd.ebitda > 0 and shares):
        return None

    # --- EBITDA Sanity Check ---
    if fd.revenue and fd.revenue > 0:
        ebitda_margin = fd.ebitda / fd.revenue
        if ebitda_margin > 0.50:
            # EBITDA sismis gorunuyor - EV/Revenue fallback
            # Revenue cok daha zor manipule edilir
            # PS carpani olarak multiple * 0.15 kullan (EV/EBITDA * tipik marj proxy)
            ps_proxy = multiple * 0.12  # ornek: EV/EBITDA=7x, tipik marj=%12 -> PS~0.84x
            net_cash = -(_calc_net_debt(fd, fd.ebitda, net_debt_cap_x))
            fair = (fd.revenue / shares) * ps_proxy + max(net_cash, 0) / shares
            return fair
    # --- Normal EV/EBITDA ---
    net_debt = _calc_net_debt(fd, fd.ebitda, net_debt_cap_x)
    equity_value = fd.ebitda * multiple - net_debt

    if equity_value <= 0:
        return None

    fair = equity_value / shares
    return fair


def _ps_fair(fd: FinancialData, multiple: float, cap_lo=0.2, cap_hi=5.0) -> Optional[float]:
    """P/S adil fiyat hesabı."""
    shares = _get_shares(fd)
    if not (fd.revenue and fd.revenue > 0 and shares):
        return None
    fair = (fd.revenue / shares) * multiple
    return fair


def _std_risk(fd: FinancialData, de_w=0.5, ebitda_w=0.3, beta_w=0.2) -> tuple[float, dict]:
    """Standart sanayi risk skoru: D/E + FAVOK marji + Beta."""
    de = (fd.total_debt / fd.equity) if (fd.total_debt and fd.equity and fd.equity > 0) else 1.0
    em = (fd.ebitda / fd.revenue) if (fd.ebitda and fd.ebitda > 0 and fd.revenue and fd.revenue > 0) else 0.0
    bn = norm_beta(fd.beta or 1.0)
    score = norm_debt_equity(de) * de_w + norm_ebitda_growth_vol(em) * ebitda_w + bn * beta_w
    return clamp(score), {"D/E": round(de,3), "FAVOK_marj": round(em,3), "Beta_norm": round(bn,3)}


# ─── 1. BANKACILIK ────────────────────────────────────────────────────────────

class BankaAnaliz(BaseSectorAnalyzer):
    SECTOR_NAME = "Bankacılık"
    VALUATION_METHOD = "P/B & ROE"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        m = get_multiples("Bankacılık")
        shares = _get_shares(fd)
        if not (fd.equity and shares):
            return None
        bvps = fd.equity / shares
        roe_factor = clamp(fd.roe / m.get("roe_target", 0.15), 0.7, 1.3) if fd.roe else 1.0
        fair = bvps * m.get("pb", 1.2) * roe_factor
        return fair

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        # NPL/CAR verisi kaynaklardan gelmiyor; sabit varsayilanlarla skor bilgi
        # tasimiyordu. Eldeki gercek verilerle risk: kaldirac (OzK/Aktif, Basel
        # kaldirac orani benzeri) + ROE + beta. Not: bankada KV borc/ozkaynak
        # anlamsizdir (mevduat dogasi geregi kisa vadelidir).
        lev = (fd.equity / fd.total_assets) if (fd.equity and fd.total_assets and fd.total_assets > 0) else 0.10
        lev_risk = normalize_inverse(lev, 0.05, 0.15)   # <%5 -> 1 (riskli), >%15 -> 0
        roe_vol  = norm_roe_volatility(fd.roe or 0.10)
        beta_n   = norm_beta(fd.beta or 1.0)
        score = lev_risk * 0.40 + roe_vol * 0.35 + beta_n * 0.25
        return clamp(score), {"OzK/Aktif": round(lev,4), "Kaldirac_risk": round(lev_risk,3),
                               "ROE_vol": round(roe_vol,3), "Beta_norm": round(beta_n,3),
                               "ROE": round(fd.roe,3) if fd.roe else "N/A"}


# ─── 2. SİGORTA ───────────────────────────────────────────────────────────────

class SigortaAnaliz(BaseSectorAnalyzer):
    """Sigorta: P/B bazlı, ROE düzeltmeli. Bankaya benzer ama çarpanlar farklı."""
    SECTOR_NAME = "Sigorta"
    VALUATION_METHOD = "P/B & ROE (Sigorta)"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        m = get_multiples("Sigorta")
        shares = _get_shares(fd)
        if not (fd.equity and shares):
            return None
        bvps = fd.equity / shares
        roe_factor = clamp(fd.roe / m.get("roe_target", 0.18), 0.6, 1.5) if fd.roe else 1.0
        fair = bvps * m.get("pb", 1.5) * roe_factor
        return fair

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        # Sigortacida total_debt buyuk olcude teknik karsiliklardir; D/E
        # yaniltici. Kaldirac: OzK/Aktif.
        lev = (fd.equity / fd.total_assets) if (fd.equity and fd.total_assets and fd.total_assets > 0) else 0.20
        lev_risk = normalize_inverse(lev, 0.10, 0.30)
        roe_vol  = norm_roe_volatility(fd.roe or 0.12)
        beta_n   = norm_beta(fd.beta or 0.8)
        score = lev_risk * 0.35 + roe_vol * 0.35 + beta_n * 0.30
        return clamp(score), {"OzK/Aktif": round(lev,4), "Kaldirac_risk": round(lev_risk,3),
                               "ROE_vol": round(roe_vol,3), "Beta_norm": round(beta_n,3)}


# ─── 3. GYO ──────────────────────────────────────────────────────────────────

class GYOAnaliz(BaseSectorAnalyzer):
    SECTOR_NAME = "GYO"
    VALUATION_METHOD = "NAV Iskontosu (dinamik)"

    _DISC_MAX = 0.40
    _DISC_MIN = 0.20

    @staticmethod
    def _rental_discount(fd: FinancialData) -> tuple[float, str]:
        """
        Kira geliri yogunluguna gore dinamik NAV iskontosu.

        Kurallar (sirayla uygulanir):
          1. Op marji < 0          -> %40 (zarar, gelir yok)
          2. YAG/TA < %30          -> %40 (proje/konut GYO, EKGYO gibi)
          3. Cap proxy < %2        -> %40 (gelir uretmeyen portfoy)
          4. YAG yok + OpMrj < %15 -> %40 (muhtemelen proje satisi)
          5. Formul: clamp(0.40 - cap_proxy*2, 0.20, 0.40)

        cap_proxy = revenue / total_assets
        YAG       = investment_property (Yatirim Amacli Gayrimenkuller)
        """
        rev = fd.revenue
        ta  = fd.total_assets
        op  = fd.operating_income
        yag = getattr(fd, "investment_property", None)

        if not (rev and ta and ta > 0):
            return 0.40, "VeriYok->%40"

        cap_proxy = rev / ta
        op_margin = (op / rev) if (op and rev > 0) else 0.0
        yag_ta    = (yag / ta) if (yag and yag > 0 and ta > 0) else None

        # Kural 1: Faaliyet zarari
        if op_margin < 0:
            return 0.40, f"ZararliOp({op_margin*100:.0f}%)->%40"

        # Kural 2: Portfoy kira uretmiyor (proje/konut GYO)
        if yag_ta is not None and yag_ta < 0.30:
            return 0.40, f"YAG/TA={yag_ta*100:.0f}%<30->%40"

        # Kural 3: Gelir uretmeyen portfoy
        if cap_proxy < 0.02:
            return 0.40, f"CapProxy={cap_proxy*100:.1f}%<2->%40"

        # Kural 4: YAG bilinmiyor + dusuk marj -> muhtemelen proje satisi
        if yag_ta is None and op_margin < 0.15:
            return 0.40, f"YAGYok,OpMrj={op_margin*100:.0f}%<15->%40"

        # Formul: disc = clamp(0.40 - cap_proxy*2, 0.20, 0.40)
        disc    = max(GYOAnaliz._DISC_MIN, min(GYOAnaliz._DISC_MAX, 0.40 - cap_proxy * 2))
        yag_str = f",YAG/TA={yag_ta*100:.0f}%" if yag_ta else ""
        return disc, f"CapProxy={cap_proxy*100:.1f}%,OpMrj={op_margin*100:.0f}%{yag_str}->%{disc*100:.0f}"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        disc, _ = self._rental_discount(fd)
        shares = _get_shares(fd)
        nav = fd.nav if (fd.nav and fd.nav > 0) else (
              (fd.equity / shares) if (fd.equity and shares) else None)
        if nav:
            return nav * (1 - disc)
        return None

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        disc, disc_acik = self._rental_discount(fd)

        if fd.total_debt and fd.equity and fd.equity > 0:
            de = fd.total_debt / fd.equity
        elif fd.total_liabilities and fd.equity and fd.equity > 0:
            de = fd.total_liabilities / fd.equity
        else:
            de = 1.5
        de_norm = norm_debt_equity(de)

        nav_disc = 0.0
        nav_prim_risk = 0.0
        if fd.nav and fd.market_price and fd.nav > 0:
            nav_disc = (fd.nav - fd.market_price) / fd.nav
            if nav_disc < 0:
                nav_prim_risk = clamp(abs(nav_disc) / 1.0)
        effective_nav_risk = max(norm_nav_discount(max(nav_disc, 0)), nav_prim_risk)

        loss_penalty = 0.25 if (fd.net_income is not None and fd.net_income < 0) else 0.0

        score = de_norm * 0.4 + effective_nav_risk * 0.4 + 0.5 * 0.2 + loss_penalty
        return clamp(score), {
            "D/E":           round(de, 3),
            "D/E_norm":      round(de_norm, 3),
            "NAV_isk":       round(nav_disc, 3),
            "NAV_prim_risk": round(nav_prim_risk, 3),
            "ZararCeza":     round(loss_penalty, 3),
            "KiraIskontosu": disc_acik,
            "Agirliklar":    "D/E*0.4 + NAVRisk*0.4 + Doluluk*0.2 + ZararCeza"
        }



# ─── 4. HOLDİNG ──────────────────────────────────────────────────────────────

class HoldingAnaliz(BaseSectorAnalyzer):
    """BVPS * (1 - iskonto). D/A kullanılır, konsolide D/E yanıltıcı."""
    SECTOR_NAME = "Holding"
    VALUATION_METHOD = "Holding Iskontosu (BVPS)"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        disc = get_multiples("Holding").get("holding_discount", 0.30)
        shares = _get_shares(fd)
        if fd.equity and shares:
            fair = (fd.equity / shares) * (1 - disc)
            return fair
        return None

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        da = (fd.total_debt / fd.total_assets) if (fd.total_debt and fd.total_assets and fd.total_assets > 0) else 0.3
        da_norm = clamp((da - 0.1) / 0.5)
        beta_n  = norm_beta(fd.beta or 1.0)
        score = da_norm * 0.5 + beta_n * 0.3 + 0.4 * 0.2
        return clamp(score), {"Borc/Varlik": round(da,3), "D/A_norm": round(da_norm,3), "Beta_norm": round(beta_n,3)}


# ─── 5. TEKNOLOJİ (Donanım/Elektronik) ───────────────────────────────────────

class TeknolojiAnaliz(BaseSectorAnalyzer):
    """
    Medyan F/K x normalize EPS.
    Onceki PEG*20 formulu buyumeyi her sirket icin sabit %20 varsayip
    fiilen F/K 30 adil carpani uretiyordu; kaldirildi.
    Fallback: EV/EBITDA; o da yoksa net nakit sartiyla EV/Satis.
    """
    SECTOR_NAME = "Teknoloji"
    VALUATION_METHOD = "Median FK x EPS / EV-EBITDA"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        m = get_multiples("Teknoloji")
        shares = _get_shares(fd)
        fk_med = m.get("fk_medyan", 10.0)

        # Normalize net kar: ertelenmis vergi + tek seferlik yatirim gelirleri ayiklanir
        norm_ni = _normalized_net_income(fd)
        if norm_ni and norm_ni > 0 and shares:
            fair = fk_med * (norm_ni / shares)
            return fair

        if fd.ebitda and fd.ebitda > 0:
            return _ev_ebitda_fair(fd, m.get("ev_ebitda_fallback", 12.0))

        net_cash = (fd.cash or 0) - (fd.total_debt or 0)
        if fd.revenue and fd.revenue > 0 and shares and net_cash > 0:
            fair = (fd.revenue / shares) * m.get("ev_sales_fallback", 1.5) + net_cash / shares
            return fair
        return None

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        beta_n = norm_beta(fd.beta or 1.2)
        cash_n = norm_cash_burn(fd.free_cashflow or 0, fd.revenue or 1)
        loss_p = 0.0
        if fd.net_income and fd.net_income < 0:
            loss_p = 0.2
        if fd.ebitda and fd.ebitda < 0:
            loss_p = 0.4
        score = beta_n * 0.4 + cash_n * 0.4 + 0.5 * 0.2 + loss_p
        return clamp(score), {"Beta_norm": round(beta_n,3), "NakitYakma": round(cash_n,3), "ZararCeza": round(loss_p,3)}


# ─── 6. YAZILIM ──────────────────────────────────────────────────────────────

class YazilimAnaliz(BaseSectorAnalyzer):
    """
    Yazılım şirketleri için özel model.
    Adil fiyat: Sektör medyan F/K × EPS (LOGO gibi yüksek büyüme hisseleri
    için PEG değil medyan F/K kullanılır, bu daha gerçekçi sonuç verir).
    Fallback: EV/EBITDA (yüksek çarpan, yazılım doğası gereği).
    """
    SECTOR_NAME = "Yazılım"
    VALUATION_METHOD = "Median FK x EPS"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        m = get_multiples("Yazilim")
        shares = _get_shares(fd)
        fk_med = m.get("fk_medyan", 18.0)

        # Normalize net kar kullan (ertelenmis vergi + yatirim gelirleri duzeltmesi)
        norm_ni = _normalized_net_income(fd)
        if norm_ni and norm_ni > 0 and shares:
            eps  = norm_ni / shares
            fair = fk_med * eps
            return fair

        if fd.ebitda and fd.ebitda > 0:
            return _ev_ebitda_fair(fd, m.get("ev_ebitda_fallback", 15.0))

        ebitda_neg = (fd.ebitda is None) or (fd.ebitda <= 0)
        if ebitda_neg:
            net_cash = (fd.cash or 0) - (fd.total_debt or 0)
            if fd.revenue and fd.revenue > 0 and shares and net_cash > 0:
                fair = (fd.revenue / shares) * m.get("ev_sales_fallback", 3.0) + net_cash / shares
                return fair
            return None
        return None

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        beta_n = norm_beta(fd.beta or 1.0)
        cash_n = norm_cash_burn(fd.free_cashflow or 0, fd.revenue or 1)
        loss_p = 0.0
        if fd.net_income and fd.net_income < 0:
            loss_p = 0.2
        score = beta_n * 0.35 + cash_n * 0.45 + 0.4 * 0.2 + loss_p
        return clamp(score), {"Beta_norm": round(beta_n,3), "NakitYakma": round(cash_n,3),
                               "FCF": round(fd.free_cashflow,0) if fd.free_cashflow else "N/A"}


# ─── 7. TELEKOMÜNİKASYON ─────────────────────────────────────────────────────

class TelekomAnaliz(BaseSectorAnalyzer):
    """Telekom: EV/EBITDA (olgun sektör, yüksek amortisman). P/S fallback."""
    SECTOR_NAME = "Telekomünikasyon"
    VALUATION_METHOD = "EV/EBITDA"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        m = get_multiples("Telekomunikasyon")
        fv = _ev_ebitda_fair(fd, m.get("ev_ebitda", 5.5))
        if fv:
            return fv
        return _ps_fair(fd, m.get("ps", 1.2))

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        score, bd = _std_risk(fd, de_w=0.4, ebitda_w=0.4, beta_w=0.2)
        return score, bd


# ─── 8. ENERJİ ───────────────────────────────────────────────────────────────

class EnerjiAnaliz(BaseSectorAnalyzer):
    SECTOR_NAME = "Enerji"
    VALUATION_METHOD = "EV/EBITDA"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        # Yenilenebilir enerji sirketi borclanarak yatirim yapar
        # net_debt_cap_x=12: AYDEM gibi yatirim yogun sirketler icin daha genis cap
        return _ev_ebitda_fair(fd, get_multiples("Enerji").get("ev_ebitda", 6.0), net_debt_cap_x=12.0)

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        de = (fd.total_debt / fd.ebitda) if (fd.total_debt and fd.ebitda and fd.ebitda > 0) else 0.0
        com = norm_commodity_sensitivity(fd.beta or 1.0)
        bn  = norm_beta(fd.beta or 1.0)
        score = norm_debt_ebitda(de) * 0.5 + com * 0.3 + bn * 0.2
        return clamp(score), {"Borc/FAVOK": round(de,3), "Emtia": round(com,3), "Beta": round(bn,3)}


# ─── 9. PERAKENDE ─────────────────────────────────────────────────────────────

class PerakendeAnaliz(BaseSectorAnalyzer):
    SECTOR_NAME = "Perakende"
    VALUATION_METHOD = "P/S & Marjlar"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        m = get_multiples("Perakende")
        shares = _get_shares(fd)
        if not (fd.revenue and fd.revenue > 0 and shares):
            return None
        # Zarar eden sirkette marj tabani (0.3) zarari kara cevirip yaniltici
        # 'ucuz' sinyali uretir (TKNSA vakasi) -> adil deger hesaplanmaz.
        if fd.net_income is not None and fd.net_income < 0:
            return None
        margin_factor = 1.0
        if fd.net_income is not None and fd.revenue > 0:
            t = m.get("margin_target", 0.05)
            margin_factor = clamp((fd.net_income / fd.revenue) / t if t > 0 else 1.0, 0.3, 2.0)
        fair = (fd.revenue / shares) * m.get("ps", 0.4) * margin_factor
        return fair

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        cr = (fd.current_assets / fd.current_liabilities) if (fd.current_assets and fd.current_liabilities and fd.current_liabilities > 0) else 1.0
        inv_d = (fd.inventory / (fd.revenue / 365)) if (fd.inventory and fd.revenue and fd.revenue > 0) else 60.0
        marj  = (fd.net_income / fd.revenue) if (fd.net_income and fd.revenue and fd.revenue > 0) else 0.0
        score = norm_current_ratio(cr) * 0.3 + norm_inventory_turnover(inv_d) * 0.4 + norm_margin_volatility(marj) * 0.3
        return clamp(score), {"Cari_oran": round(cr,3), "Stok_gun": round(inv_d,1), "Net_marj": round(marj,3)}


# ─── 10. OTOMOTİV ─────────────────────────────────────────────────────────────

class OtomotivAnaliz(BaseSectorAnalyzer):
    """Otomotiv: EV/EBITDA + P/S hibrit. Döngüsel sektör."""
    SECTOR_NAME = "Otomotiv"
    VALUATION_METHOD = "EV/EBITDA & P/S"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        m = get_multiples("Otomotiv")
        ev_fv = _ev_ebitda_fair(fd, m.get("ev_ebitda", 5.0))
        ps_fv = _ps_fair(fd, m.get("ps", 0.5))
        candidates = [v for v in [ev_fv, ps_fv] if v is not None]
        if candidates:
            fair = sum(candidates) / len(candidates)
            return fair
        return None

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        score, bd = _std_risk(fd, 0.5, 0.3, 0.2)
        return score, bd


# ─── 11. SANAYİ (Ana Metal/Çelik) ────────────────────────────────────────────

class SanayiAnaliz(BaseSectorAnalyzer):
    SECTOR_NAME = "Sanayi"
    VALUATION_METHOD = "EV/EBITDA"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        # DCF bacagi kaldirildi: tek yillik FCF cok gurultulu ve sabit
        # r=%15/g=%8 (TL bazinda gercekci degil) FCF x 14.3 carpaniyla
        # adil degeri sisiriyordu.
        return _ev_ebitda_fair(fd, get_multiples("Sanayi").get("ev_ebitda", 5.0))

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        score, bd = _std_risk(fd, 0.5, 0.3, 0.2)
        return score, bd


# ─── 12. KİMYA ────────────────────────────────────────────────────────────────

class KimyaAnaliz(BaseSectorAnalyzer):
    SECTOR_NAME = "Kimya"
    VALUATION_METHOD = "EV/EBITDA"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        return _ev_ebitda_fair(fd, get_multiples("Kimya").get("ev_ebitda", 7.0))

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        score, bd = _std_risk(fd, 0.4, 0.3, 0.3)
        return score, bd


# ─── 13. GIDA ─────────────────────────────────────────────────────────────────

class GidaAnaliz(BaseSectorAnalyzer):
    """Gıda: EV/EBITDA. Savunmacı sektör, yüksek çarpan."""
    SECTOR_NAME = "Gıda"
    VALUATION_METHOD = "EV/EBITDA"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        return _ev_ebitda_fair(fd, get_multiples("Gida").get("ev_ebitda", 9.0))

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        marj  = (fd.net_income / fd.revenue) if (fd.net_income and fd.revenue and fd.revenue > 0) else 0.0
        de    = (fd.total_debt / fd.equity) if (fd.total_debt and fd.equity and fd.equity > 0) else 1.0
        beta_n = norm_beta(fd.beta or 0.7)
        score = norm_margin_volatility(marj) * 0.4 + norm_debt_equity(de) * 0.4 + beta_n * 0.2
        return clamp(score), {"Net_marj": round(marj,3), "D/E": round(de,3), "Beta_norm": round(beta_n,3)}


# ─── 14. TÜKETİCİ ELEKTRONİĞİ ────────────────────────────────────────────────

class TuketiciElektronikAnaliz(BaseSectorAnalyzer):
    """
    TuketiciElektronik: EV/EBITDA + P/S hibrit.
    VESTL gibi yuksek borclu sirketler icin net_debt_cap_x=5 (daha tutucu).
    Net borcun EBITDA'nin 5 katini gecmemesi saglanir; yuksek borclu sirketler
    adil fiyati baskiyla gosterir (dogru davranis), P/S fallback devreye girmez.
    """
    SECTOR_NAME = "TuketiciElektronik"
    VALUATION_METHOD = "EV/EBITDA & P/S"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        m = get_multiples("TuketiciElektronik")
        # net_debt_cap_x=5: yuksek borclu VESTL gibi hisselerde EV negatife dustugunde
        # P/S'e gecme, None don (borclu sirketin ucuz gorunmesini engelle)
        ev_fv = _ev_ebitda_fair(fd, m.get("ev_ebitda", 6.0), net_debt_cap_x=5.0)
        if ev_fv is not None:
            return ev_fv
        # Sadece net nakit pozisyonunda P/S kullan
        net_cash = (fd.cash or 0) - (fd.total_debt or 0)
        if net_cash > 0:
            ps_fv = _ps_fair(fd, m.get("ps", 0.6))
            return ps_fv
        # Net borc var, EV negatif -> Veri Yetersiz (borclu sirket ucuz gorunmesin)
        return None

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        score, bd = _std_risk(fd, 0.4, 0.3, 0.3)
        return score, bd


# ─── 15. ÇİMENTO ─────────────────────────────────────────────────────────────

class CimentoAnaliz(BaseSectorAnalyzer):
    SECTOR_NAME = "Cimento"
    VALUATION_METHOD = "EV/EBITDA"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        return _ev_ebitda_fair(fd, get_multiples("Cimento").get("ev_ebitda", 6.0))

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        score, bd = _std_risk(fd, 0.4, 0.4, 0.2)
        return score, bd


# ─── 16. İNŞAAT ──────────────────────────────────────────────────────────────

class InsaatAnaliz(BaseSectorAnalyzer):
    """İnşaat: EV/EBITDA + P/S. Döngüsel, yüksek kaldıraç riski."""
    SECTOR_NAME = "Insaat"
    VALUATION_METHOD = "EV/EBITDA & P/S"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        m = get_multiples("Insaat")
        ev_fv = _ev_ebitda_fair(fd, m.get("ev_ebitda", 7.0))
        ps_fv = _ps_fair(fd, m.get("ps", 0.8))
        candidates = [v for v in [ev_fv, ps_fv] if v is not None]
        if candidates:
            fair = sum(candidates) / len(candidates)
            return fair
        return None

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        de = (fd.total_debt / fd.equity) if (fd.total_debt and fd.equity and fd.equity > 0) else 1.0
        cr = (fd.current_assets / fd.current_liabilities) if (fd.current_assets and fd.current_liabilities and fd.current_liabilities > 0) else 1.0
        beta_n = norm_beta(fd.beta or 1.2)
        score = norm_debt_equity(de) * 0.5 + norm_current_ratio(cr) * 0.3 + beta_n * 0.2
        return clamp(score), {"D/E": round(de,3), "Cari_oran": round(cr,3), "Beta_norm": round(beta_n,3)}


# ─── 17. TURİZM ──────────────────────────────────────────────────────────────

class TurizmAnaliz(BaseSectorAnalyzer):
    """Turizm/Otel: isletmeci oteller EV/EBITDA; degeri gayrimenkulunde olan
    varlik agirlikli oteller NAV (GYO benzeri, ozkaynak uzerinden) ile degerlenir.
    Ayrim kosulu: ciro/aktif devir hizi. BIST turizm kalibrasyonu: isletmeciler
    > 0.5, varlik agirlikli oteller < 0.07 devirde kumeleniyor; esik 0.20.
    """
    SECTOR_NAME = "Turizm"
    VALUATION_METHOD = "EV/EBITDA veya NAV (varlik agirlikli)"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        m = get_multiples("Turizm")
        shares = _get_shares(fd)

        # Varlik devri: dusukse deger operasyonda degil gayrimenkuldedir
        turnover = (fd.revenue / fd.total_assets) if (
            fd.revenue and fd.total_assets and fd.total_assets > 0) else None

        nav_fair = None
        if fd.equity and fd.equity > 0 and shares:
            nav_fair = (fd.equity / shares) * (1 - m.get("nav_discount", 0.5))

        route_nav = nav_fair is not None and (
            (turnover is not None and turnover < m.get("nav_route_turnover", 0.20))
            or turnover is None  # ciro verisi yoksa ozkaynak bazli degerle
        )
        if route_nav:
            return nav_fair

        fv = _ev_ebitda_fair(fd, m.get("ev_ebitda", 8.0))
        if fv:
            return fv
        return _ps_fair(fd, m.get("ps", 1.0))

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        de     = (fd.total_debt / fd.equity) if (fd.total_debt and fd.equity and fd.equity > 0) else 1.0
        em     = (fd.ebitda / fd.revenue) if (fd.ebitda and fd.ebitda > 0 and fd.revenue and fd.revenue > 0) else 0.0
        beta_n = norm_beta(fd.beta or 1.3)
        marj_n = clamp(1.0 - (em - 0.05) / 0.25)
        score  = norm_debt_equity(de) * 0.35 + beta_n * 0.3 + marj_n * 0.35
        return clamp(score), {"D/E": round(de,3), "EBITDA_marj": round(em,3), "Marj_risk": round(marj_n,3)}


# ─── 18. HAVAYOLU ─────────────────────────────────────────────────────────────

class HavayoluAnaliz(BaseSectorAnalyzer):
    """
    UFRS 16 düzeltmesi: net borç = min(gercek, EBITDA*8).
    THY gibi büyük filolu şirketlerde kira borçları equity_value'yu sıfırın altına çekiyor.
    """
    SECTOR_NAME = "Havayolu"
    VALUATION_METHOD = "EV/EBITDA (Havacilik)"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        m = get_multiples("Havayolu")
        fv = _ev_ebitda_fair(fd, m.get("ev_ebitda", 7.0), net_debt_cap_x=8.0)
        if fv:
            return fv
        return _ps_fair(fd, m.get("ps", 0.5))

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        de     = (fd.total_debt / fd.ebitda) if (fd.total_debt and fd.ebitda and fd.ebitda > 0) else 0.0
        de_n   = clamp((de - 2.0) / 6.0)
        yakit  = norm_commodity_sensitivity(fd.beta or 1.2)
        em     = (fd.ebitda / fd.revenue) if (fd.ebitda and fd.ebitda > 0 and fd.revenue and fd.revenue > 0) else 0.0
        marj_n = clamp(1.0 - (em - 0.05) / 0.20)
        score  = de_n * 0.4 + yakit * 0.3 + marj_n * 0.3
        return clamp(score), {"Borc/EBITDA": round(de,3), "Yakit": round(yakit,3),
                               "EBITDA_marj": round(em,3), "Not": "UFRS16 cap EBITDA*8"}


# ─── 19. ULAŞIM / LOJİSTİK ───────────────────────────────────────────────────

class UlasimAnaliz(BaseSectorAnalyzer):
    SECTOR_NAME = "Ulasim"
    VALUATION_METHOD = "EV/EBITDA"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        m = get_multiples("Ulasim")
        # Zarar eden sirkette EV/EBITDA yanıltıcı "ucuz" sinyali üretebilir
        # (Perakende'deki TKNSA vakasindaki mantik, HOROZ incelemesi
        # 08 Tem 2026) -> adil deger hesaplanmaz.
        if fd.net_income is not None and fd.net_income < 0:
            return None
        fv = _ev_ebitda_fair(fd, m.get("ev_ebitda", 7.0))
        if fv:
            return fv
        return _ps_fair(fd, 0.6)

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        score, bd = _std_risk(fd, 0.4, 0.3, 0.3)
        return score, bd


# ─── 20. SAĞLIK / EĞİTİM / SPOR ─────────────────────────────────────────────

class SaglikEgitimAnaliz(BaseSectorAnalyzer):
    """Savunmacı sektör, yüksek EV/EBITDA. Spor kulüpleri için marka değeri var."""
    SECTOR_NAME = "SaglikEgitim"
    VALUATION_METHOD = "EV/EBITDA"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        m = get_multiples("SaglikEgitim")
        fv = _ev_ebitda_fair(fd, m.get("ev_ebitda", 10.0))
        if fv:
            return fv
        return _ps_fair(fd, 1.5)

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        score, bd = _std_risk(fd, 0.3, 0.4, 0.3)
        return score, bd


# ─── 21. MADENCİLİK ──────────────────────────────────────────────────────────

class MadencilikAnaliz(BaseSectorAnalyzer):
    """Emtia fiyatına bağlı. EV/EBITDA + beta yüksek risk."""
    SECTOR_NAME = "Madencilik"
    VALUATION_METHOD = "EV/EBITDA"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        return _ev_ebitda_fair(fd, get_multiples("Madencilik").get("ev_ebitda", 5.0))

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        de     = (fd.total_debt / fd.equity) if (fd.total_debt and fd.equity and fd.equity > 0) else 1.0
        com    = norm_commodity_sensitivity(fd.beta or 1.5)
        beta_n = norm_beta(fd.beta or 1.5)
        score  = norm_debt_equity(de) * 0.3 + com * 0.4 + beta_n * 0.3
        return clamp(score), {"D/E": round(de,3), "Emtia_hassas": round(com,3), "Beta_norm": round(beta_n,3)}



# --- SAVUNMA -----------------------------------------------------------------

class SavunmaAnaliz(BaseSectorAnalyzer):
    """Savunma sanayi: EV/EBITDA. Siparis birikimi gorunurlugu nedeniyle
    sanayi carpaninin ustunde prim (varsayilan 8x, toml'dan ayarlanabilir)."""
    SECTOR_NAME = "Savunma"
    VALUATION_METHOD = "EV/EBITDA (Savunma)"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        return _ev_ebitda_fair(fd, get_multiples("Savunma").get("ev_ebitda", 8.0))

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        score, bd = _std_risk(fd, 0.4, 0.4, 0.2)
        return score, bd


# -- 22. GİRİŞİM SERMAYESİ ────────────────────────────────────────────────────

class GirisimAnaliz(BaseSectorAnalyzer):
    """
    Girişim Sermayesi Yatırım Ortaklığı (GSYO).

    Holdingden farkı: portföy doğrudan pazarlanmış şirket hisseleri,
    halka açık ya da değil. NAV bazlı değerleme ama iskonto daha düşük
    (daha likit/şeffaf portföy varsayımı).

    HDFGS (Hedef GirIsim): portföydeki şirketler henüz halka açık değil,
    dolayısıyla daha yüksek belirsizlik → %20 iskonto.

    Değerleme: BVPS * (1 - nav_discount)
    Risk: Portföy konsantrasyonu (beta) + kaldıraç düşük (gsyo'lar az borçlanır)
    """
    SECTOR_NAME = "GirIsim"
    VALUATION_METHOD = "NAV Iskontosu (GSYO)"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        disc = get_multiples("GirIsim").get("nav_discount", 0.20)
        shares = _get_shares(fd)
        if fd.equity and shares:
            bvps = fd.equity / shares
            fair = bvps * (1 - disc)
            return fair
        return None

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        # GSYO'larda borç genellikle düşük, beta ve portföy konsantrasyonu önemli
        beta_n = norm_beta(fd.beta or 1.2)
        da = (fd.total_debt / fd.total_assets) if (fd.total_debt and fd.total_assets and fd.total_assets > 0) else 0.1
        da_norm = clamp((da - 0.05) / 0.3)
        # Portföy likiditesi: özkaynak/varlık oranı yüksekse daha az risk
        eq_ratio = (fd.equity / fd.total_assets) if (fd.equity and fd.total_assets and fd.total_assets > 0) else 0.5
        eq_norm = clamp(1.0 - eq_ratio)  # yüksek özkaynak = düşük risk = düşük skor
        score = beta_n * 0.4 + da_norm * 0.3 + eq_norm * 0.3
        return clamp(score), {
            "Beta_norm": round(beta_n, 3),
            "Borc/Varlik": round(da, 3),
            "OzK/Varlik": round(eq_ratio, 3),
            "Agirliklar": "Beta*0.4 + D/A*0.3 + EqRatio*0.3",
            "Not": "GSYO: portfoy NAV iskontosu (%20)"
        }

# ─── 23. SPOR ─────────────────────────────────────────────────────────────────

class SporAnaliz(BaseSectorAnalyzer):
    """
    Spor kulupleri (GSRAY, FENER vb.): kronik zarar ve sik negatif ozkaynak
    nedeniyle BVPS/F-K guvenilmez -> kullanilmaz. Gelir buyuk olcude yayin,
    sponsorluk ve transfer gelirinden geldigi icin P/S (marka degeri ayarli)
    kullanilir. Net kar volatilitesi yuksek oldugundan (transfer donemi
    etkisi) risk tarafinda D/E yerine Borc/Gelir ve cari oran agirlikli.
    08 Tem 2026: Spor grubu olusturuldu, GSRAY ve FENER buraya tasindi
    (onceden analizor yoktu, settings.toml'da sektor atamasi zaten mevcuttu).
    """
    SECTOR_NAME = "Spor"
    VALUATION_METHOD = "P/S (Marka Degeri Ayarli)"

    def calculate_fair_value(self, fd: FinancialData) -> Optional[float]:
        m = get_multiples("Spor")
        shares = _get_shares(fd)
        if not (fd.revenue and fd.revenue > 0 and shares):
            return None
        ps = m.get("ps", 1.2)
        # Karlilik ayari: agir/surekli zarar marka degerini de asindirir,
        # ama transfer donemi kaynakli tek seferlik zarar cezalandirilmaz.
        # marj -0.30 (agir zarar) -> 0.6x | 0.0 (basabas) -> 1.0x | +0.10 -> 1.2x
        marj_factor = 1.0
        if fd.net_income is not None and fd.revenue > 0:
            marj = fd.net_income / fd.revenue
            marj_factor = clamp(1.0 + marj * 2.0, 0.6, 1.3)
        return (fd.revenue / shares) * ps * marj_factor

    def calculate_risk_score(self, fd: FinancialData) -> tuple[float, dict]:
        # Ozkaynak sik negatif/guvenilmez -> kaldirac D/E yerine Borc/Gelir.
        dr = (fd.total_debt / fd.revenue) if (fd.total_debt and fd.revenue and fd.revenue > 0) else 1.0
        dr_norm = clamp(dr / 1.5)
        cr = (fd.current_assets / fd.current_liabilities) if (
            fd.current_assets and fd.current_liabilities and fd.current_liabilities > 0) else 1.0
        cr_norm = norm_current_ratio(cr)
        marj = (fd.net_income / fd.revenue) if (fd.net_income and fd.revenue and fd.revenue > 0) else -0.15
        marj_norm = clamp(1.0 - (marj + 0.15) / 0.30)
        score = dr_norm * 0.4 + cr_norm * 0.3 + marj_norm * 0.3
        return clamp(score), {"Borc/Gelir": round(dr, 3), "Cari_oran": round(cr, 3),
                               "Net_marj": round(marj, 3)}


# ─── Factory ──────────────────────────────────────────────────────────────────

SECTOR_ANALYZERS = {
    "Bankacılık":         BankaAnaliz(),
    "Sigorta":            SigortaAnaliz(),
    "GYO":                GYOAnaliz(),
    "Holding":            HoldingAnaliz(),
    "Teknoloji":          TeknolojiAnaliz(),
    "Yazılım":            YazilimAnaliz(),
    "Telekomünikasyon":   TelekomAnaliz(),
    "Enerji":             EnerjiAnaliz(),
    "Perakende":          PerakendeAnaliz(),
    "Otomotiv":           OtomotivAnaliz(),
    "Sanayi":             SanayiAnaliz(),
    "Kimya":              KimyaAnaliz(),
    "Gıda":               GidaAnaliz(),
    "TuketiciElektronik": TuketiciElektronikAnaliz(),
    "Cimento":            CimentoAnaliz(),
    "Insaat":             InsaatAnaliz(),
    "Turizm":             TurizmAnaliz(),
    "Havayolu":           HavayoluAnaliz(),
    "Ulasim":             UlasimAnaliz(),
    "SaglikEgitim":       SaglikEgitimAnaliz(),
    "Spor":               SporAnaliz(),
    "Madencilik":         MadencilikAnaliz(),
    "Savunma":            SavunmaAnaliz(),
    "GirIsim":            GirisimAnaliz(),
}


def get_analyzer(sector: str) -> Optional[BaseSectorAnalyzer]:
    return SECTOR_ANALYZERS.get(sector)




