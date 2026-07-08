"""
fetcher/borsapy_fetcher.py
borsapy ile Is Yatirim kaynakli TRL finansal veri cekimi.

Sektor bazli financial_group:
  - Bankacilik / Sigorta  ->  UFRS  (BDDK formati)
  - Diger tum hisseler    ->  XI_29 (sanayi/genel)

Is Yatirim API satir adlari Windows-1254 bozuk encoding ile Python str olarak gelir.
Eslesme ASCII-safe substring ile yapilir.
"""
import math
import logging
import pandas as pd
from typing import Optional

logger = logging.getLogger(__name__)

_FG_INDUSTRIAL = "XI_29"
_FG_BANK       = "UFRS"
_UFRS_SECTORS  = {"Bankacilik", "Bankacılık", "Sigorta"}

_ticker_fg_cache: dict[str, str] = {}


def _get_financial_group(ticker_is: str) -> str:
    if ticker_is in _ticker_fg_cache:
        return _ticker_fg_cache[ticker_is]
    try:
        from config.loader import get_sector
        sector = get_sector(ticker_is)
        fg = _FG_BANK if sector in _UFRS_SECTORS else _FG_INDUSTRIAL
    except Exception:
        fg = _FG_INDUSTRIAL
    _ticker_fg_cache[ticker_is] = fg
    return fg


def _safe(value) -> Optional[float]:
    if value is None:
        return None
    try:
        f = float(value)
        return None if (math.isnan(f) or math.isinf(f)) else f
    except (TypeError, ValueError):
        return None


def _get_row(df, *keys) -> Optional[float]:
    """Tam satir adi eslesme (XI_29 icin)."""
    if df is None or df.empty:
        return None
    col = df.columns[0]
    for key in keys:
        if key in df.index:
            try:
                return _safe(float(df.loc[key, col]))
            except Exception:
                continue
    return None


def _sum_ascii_rows(df, *subs) -> Optional[float]:
    """
    ASCII-safe substring esleme, TUM eslesen satirlarin toplami.
    XI_29 formatinda 'Finansal Borclar' hem KV hem UV yukumluluk
    bolumunde ayni etiketle tekrar eder (duplicate index) -> loc()
    Series dondurup float() patlar. Pozisyonel iterasyonla topla.
    """
    if df is None or df.empty:
        return None
    col = df.columns[0]
    total = None
    for i, idx in enumerate(df.index):
        low = idx.encode("ascii", "ignore").lower()
        if any(sub.encode("ascii", "ignore").lower() in low for sub in subs):
            try:
                v = float(df.iloc[i][col])
            except Exception:
                continue
            if v == v:  # NaN degil
                total = (total or 0) + v
    return total


def _find_row(df, *substrings, skip_zero: bool = True) -> Optional[float]:
    """
    ASCII-safe substring eslesme (UFRS icin).
    skip_zero=True: 0.0 degerli satirlari atlar (toplam satirlarini bulmak icin).
    """
    if df is None or df.empty:
        return None
    col = df.columns[0]
    for sub in substrings:
        sub_up = sub.upper()
        for idx in df.index:
            if sub_up in idx.upper():
                try:
                    val = _safe(float(df.loc[idx, col]))
                    if val is None:
                        continue
                    if skip_zero and val == 0.0:
                        continue
                    return val
                except Exception:
                    pass
    return None


# ---------------------------------------------------------------------------
# XI_29 (sanayi) parser
# ---------------------------------------------------------------------------

def _extract_industrial(bs, inc, cf, fi) -> dict:
    equity       = _get_row(bs, "Ozkaynaklar", "Ana Ortakliga Ait Ozkaynaklar",
                                "Özkaynaklar", "Ana Ortaklığa Ait Özkaynaklar")
    total_assets = _get_row(bs, "TOPLAM VARLIKLAR")
    kv           = _get_row(bs, "Kisa Vadeli Yukumlulukler", "Kısa Vadeli Yükümlülükler")
    uv           = _get_row(bs, "Uzun Vadeli Yukumlulukler", "Uzun Vadeli Yükümlülükler")
    total_liab   = (kv + uv) if (kv and uv) else (
                   (total_assets - equity) if (total_assets and equity) else None)
    cash         = _get_row(bs, "  Nakit ve Nakit Benzerleri")
    inv_property = _get_row(bs, "  Yatirim Amacli Gayrimenkuller",
                                "  Yatırım Amaçlı Gayrimenkuller")
    revenue      = _get_row(inc, "Satis Gelirleri", "Satış Gelirleri")
    gross_profit = _get_row(inc, "BRUT KAR (ZARAR)", "BRÜT KAR (ZARAR)")
    op_income    = _get_row(inc, "FAALIYET KARI (ZARARI)", "FAALİYET KARI (ZARARI)")
    net_income   = _get_row(inc, "Ana Ortaklik Paylari", "DONEM KARI (ZARARI)",
                                 "Ana Ortaklık Payları", "DÖNEM KARI (ZARARI)")
    amort        = _get_row(cf, "Amortisman Giderleri", "  Amortisman & Itfa Paylari",
                                "  Amortisman & İtfa Payları")
    ebitda       = (op_income + abs(amort)) if (op_income and amort) else None
    op_cf        = _get_row(cf, " Isletme Faaliyetlerinden Kaynaklanan Net Nakit",
                                " İşletme Faaliyetlerinden Kaynaklanan Net Nakit")
    capex        = _get_row(cf, "  Sabit Sermaye Yatirimlari", "  Sabit Sermaye Yatırımları")
    free_cf      = _get_row(cf, "Serbest Nakit Akim", "Serbest Nakit Akım")

    # --- Detay kalemler (ASCII-safe substring eslesme) ---
    def _find_ascii(df, *subs):
        """ASCII encode sonrasi substring ara - encoding bozuklugu icin."""
        if df is None or df.empty: return None
        col_ = df.columns[0]
        for sub in subs:
            sb = sub.encode("ascii", "ignore").lower()
            for idx in df.index:
                if sb in idx.encode("ascii", "ignore").lower():
                    try:
                        v = float(df.loc[idx, col_])
                        if str(v) != "nan": return v
                    except: pass
        return None

    net_inc_parent   = _find_ascii(inc, "Ana Ortakl")
    net_inc_minority = _find_ascii(inc, "Aznlk Pay", "Azinlik Pay")
    deferred_tax     = _find_ascii(inc, "ertelenm")
    inv_income       = _find_ascii(inc, "yatrm faaliyetlerinden gelir", "Yatirim Faaliyetlerinden Gelir")
    # Esas faaliyet kari = Faaliyet kari - diger faaliyet gelirleri + diger faaliyet giderleri
    # Yani yatırım gelirlerinden arındırılmış saf operasyonel kar
    diger_faal_gel   = _get_row(inc, "Diger Faaliyet Gelirleri", "Diğer Faaliyet Gelirleri")
    diger_faal_gid   = _get_row(inc, "Diger Faaliyet Giderleri", "Diğer Faaliyet Giderleri")
    if op_income and diger_faal_gel and diger_faal_gid:
        core_op = op_income - (diger_faal_gel or 0) - abs(diger_faal_gid or 0)
    elif op_income:
        core_op = op_income
    else:
        core_op = None

    # ROA, ROE, ROIC
    shares_val = _safe(getattr(type('', (), {'last_price': None, 'shares': None})(), 'shares', None))
    roa  = (net_inc_parent / total_assets) if (net_inc_parent and total_assets and total_assets > 0) else None
    roe_c = (net_inc_parent / equity) if (net_inc_parent and equity and equity > 0) else None
    invested_capital = (equity + (total_liab or 0)) if equity else None
    roic = (op_income / invested_capital) if (op_income and invested_capital and invested_capital > 0) else None

    # total_debt = total_liab kullanmak yanlis: ticari borc, karsiliklar,
    # ertelenmis gelir gibi faizsiz kalemleri de "borc" sayip D/E ve D/A
    # risk metriklerini sistematik olarak sisiriyordu (AGHOL vakasi, 08 Tem
    # 2026 incelemesi). Gercek finansal borc = "Finansal Borclar" satiri
    # (KV + UV toplami). Bulunamazsa total_liab'a geri don (NaN toleransi).
    fin_debt = _sum_ascii_rows(bs, "finansal bor")
    total_debt = fin_debt if fin_debt is not None else total_liab

    return dict(
        total_assets=total_assets, total_liabilities=total_liab, equity=equity,
        total_debt=total_debt, cash=cash, current_assets=None, current_liabilities=kv,
        inventory=None, investment_property=inv_property, revenue=revenue, gross_profit=gross_profit,
        operating_income=op_income, net_income=net_income, ebitda=ebitda,
        operating_cashflow=op_cf, capex=capex, free_cashflow=free_cf,
        # Detay ve karlılık kalemleri
        net_income_parent=net_inc_parent,
        net_income_minority=net_inc_minority,
        deferred_tax=deferred_tax,
        core_operating_income=core_op,
        investment_income=inv_income,
        roa=roa,
        roe_calc=roe_c,
        roic=roic,
    )


# ---------------------------------------------------------------------------
# UFRS (banka/sigorta) parser
# ---------------------------------------------------------------------------

def _extract_ufrs(bs, inc, cf, fi) -> dict:
    """
    BDDK UFRS banka/sigorta bilan co parseri.
    Is Yatirim API satirlari UTF-8 encoded olarak gelir ama bazi Turkce
    karakterler bozuk gorunur. ASCII kisim her zaman saglamdir.

    Banka bilan cosu satir ornekleri (repr):
      'AKTIF TOPLAMI'  (AKT\\xc4\\xb0F TOPLAMI)   -> toplam aktif
      'PASIF TOPLAMI'  (PAS\\xc4\\xb0F TOPLAMI)   -> toplam pasif (= aktif)
      'XVI. ZKAYNAKLAR' (XVI. \\xc3\\x96ZKAYNAKLAR) -> ozkaynak
      'I. NAKIT DEGERLER...' ilk satir            -> nakit
    """
    # Toplam aktif: "TOPLAMI" ASCII olarak her iki satirda gecuyor
    total_assets = _find_row(bs, "TOPLAMI", skip_zero=True)

    # Ozkaynak:
    # - Banka BDDK: 'XVI. \xd6ZKAYNAKLAR' -> ASCII parca "ZKAYNAKLAR"
    # - Bazi bankalar (ALBRK): tek satir '\xd6ZKAYNAK' -> "ZKAYNAK"
    # - Sigorta: ' \xd6zsermaye Toplam\xc4\xb1' -> "ZSERMAYE TOPLAM" veya "SERMAYE TOPLAM"
    equity = _find_row(bs, "ZKAYNAKLAR", "ZSERMAYE TOPLAM", "SERMAYE TOPLAM",
                           "ZKAYNAK", skip_zero=True)

    total_liab = (total_assets - equity) if (total_assets and equity) else None

    # Nakit: ilk satir 'I. NAK\xc4\xb0T DE\xc4\x9eERLER VE MERKEZ BANKASI'
    # 'MERKEZ BANKASI' ASCII olarak her zaman mevcuttur
    cash = _find_row(bs, "MERKEZ BANKASI", skip_zero=True)

    # Gelir tablosu:
    # --- Banka ---
    # Net faiz geliri: 'III. NET FA\xc4\xb0Z GEL\xc4\xb0R\xc4\xb0/G\xc4\xb0DER\xc4\xb0 (I - II)'
    # --- Sigorta (katilim/geleneksel) ---
    # ' A- Hayat D\xc4\xb1\xc5\x9f\xc4\xb1 Teknik Gelir' veya ' A- Hayat Teknik Gelir'
    # ya da 'TEKNIK GELIR TOPLAMI' / 'TOPLAM GELIR'
    revenue = _find_row(inc,
        "III. NET FA",          # banka: net faiz geliri
        "TEKNIK GELIR",         # sigorta: teknik gelir
        "PRIM GELIRI",          # sigorta: prim geliri
        "GELIR TOPLAMI",        # sigorta genel
        skip_zero=False)
    gross_profit = revenue

    # Net faaliyet kari
    op_income = _find_row(inc,
        "XI. NET FA",           # banka
        "TEKNIK DENGE",         # sigorta
        "FAALIYET KARI",        # genel
        skip_zero=False)

    # Net donem kari
    net_income = _find_row(inc,
        "XXIII. NET",           # banka BDDK formati
        "23.1 ",                # banka grup hissesi
        "DONEM NET KARI",       # genel
        "DONEM KARI",           # genel
        "NET KAR",              # sigorta
        skip_zero=False)

    return dict(
        total_assets=total_assets, total_liabilities=total_liab, equity=equity,
        total_debt=total_liab, cash=cash, current_assets=None, current_liabilities=None,
        inventory=None, investment_property=None, revenue=revenue, gross_profit=gross_profit,
        operating_income=op_income, net_income=net_income, ebitda=None,
        operating_cashflow=None, capex=None, free_cashflow=None,
    )


# ---------------------------------------------------------------------------
# Ana fetch fonksiyonu
# ---------------------------------------------------------------------------

def fetch_borsapy(ticker_is: str) -> Optional[dict]:
    """
    ticker_is: 'THYAO.IS' formatinda.
    Returns: yfinance ile uyumlu alan adlarina sahip dict, ya da None.
    """
    ticker = ticker_is.replace(".IS", "")
    financial_group = _get_financial_group(ticker_is)

    try:
        import borsapy as bp
        from borsapy._providers.isyatirim import IsYatirimProvider

        h        = bp.Ticker(ticker)
        fi       = h.fast_info
        provider = IsYatirimProvider()

        bs  = provider.get_financial_statements(ticker, "balance_sheet", financial_group=financial_group)
        inc = provider.get_financial_statements(ticker, "income_stmt",   financial_group=financial_group)

        # Cashflow: banka/sigortada Is Yatirim yayinlamiyor, hata normal
        try:
            cf = provider.get_financial_statements(ticker, "cashflow", financial_group=financial_group)
        except Exception as e:
            logger.debug(f"[borsapy] {ticker} cashflow yok ({e}), devam ediliyor")
            cf = pd.DataFrame()

        fields = _extract_ufrs(bs, inc, cf, fi) if financial_group == _FG_BANK \
                 else _extract_industrial(bs, inc, cf, fi)

        market_price = _safe(fi.last_price)
        market_cap   = _safe(fi.market_cap)
        shares       = _safe(fi.shares)

        equity = fields.get("equity")
        nav    = (equity / shares) if (equity and shares and shares > 0) else None

        logger.info(
            f"[borsapy] {ticker} ({financial_group}): "
            f"aktif={fields.get('total_assets')}, ozkaynak={equity}, net_kar={fields.get('net_income')}"
        )

        return {
            "market_price":        market_price,
            "market_cap":          market_cap,
            "shares_outstanding":  shares,
            **fields,
            "pe_ratio":            _safe(fi.pe_ratio),
            "pb_ratio":            _safe(fi.pb_ratio),
            "ps_ratio":            None,
            "roe":                 None,
            "beta":                None,
            "npl_ratio":           None,
            "car":                 None,
            "nav":                 nav,
            "fetch_source":        "borsapy",
        }

    except Exception as e:
        logger.warning(f"[borsapy] {ticker} ({financial_group}) basarisiz: {e}")
        return None




