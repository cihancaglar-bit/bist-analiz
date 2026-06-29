import sys
sys.path.insert(0, ".")
import yfinance as yf

h = yf.Ticker("MRGYO.IS")
bs = h.balance_sheet

print("=== MRGYO Bilanço tüm satırlar ===")
if bs is not None and not bs.empty:
    col = bs.columns[0]
    print(f"Dönem: {col}")
    for idx in bs.index:
        try:
            val = bs.loc[idx, col]
            if hasattr(val, 'item'):
                val = val.item()
            if val and abs(float(val)) > 1000:
                print(f"  '{idx}': {float(val):,.0f}")
        except:
            pass
else:
    print("Boş")

print()
# borsapy
import borsapy as bp
h2 = bp.Ticker("MRGYO")
bs2 = h2.balance_sheet
print("=== MRGYO borsapy Bilanço ===")
if bs2 is not None and not bs2.empty:
    col2 = bs2.columns[0]
    for idx in bs2.index:
        try:
            val = bs2.loc[idx, col2]
            if hasattr(val, 'item'):
                val = val.item()
            print(f"  '{idx}': {float(val):,.0f}")
        except:
            pass
