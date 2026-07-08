# CLAUDE OTURUM NOTU — Bist_Analiz (09 Tem 2026)

Yeni oturumdaki Claude icin devir notu. Kullanici: Cihan. Proje:
`C:\Users\cihan\OneDrive\Masaüstü\bist_analiz` (venv: `.\venv\Scripts\python.exe`, Python 3.14, PostgreSQL, Tkinter UI).
GitHub: cihancaglar-bit/bist-analiz. 08 Tem oturumunun degisiklikleri + bu oturumun
degisiklikleri birlikte COMMIT EDILDI ve PUSH EDILDI (bkz. Git bolumu).

## 09 Tem 2026 oturumunda yapilanlar (hepsi dogrulandi, calisiyor)

**Excel export incelemesi (`bist_screener_20260708_2001.xlsx`) ile bulunan ve duzeltilen hatalar:**

1. **`fetcher/borsapy_fetcher.py` — total_debt sistemik hatasi.** Hem `_extract_industrial` (XI_29)
   hem `_extract_ufrs` (banka/sigorta) parser'lari `total_debt = total_liabilities` olarak
   hardcode ediyordu (ticari borc/karsiliklar/ertelenmis gelir de "borc" sayiliyordu ->
   D/E, D/A risk metrikleri sistematik sisirilmisti). Is Yatirim verisinde gercek
   **"Finansal Borclar"** satiri (KV+UV, index'te iki kez tekrarlanan) zaten vardi ama hic
   kullanilmiyordu. `_sum_ascii_rows()` helper eklendi (pozisyonel iterasyon, duplicate
   index sorunu cozuldu), `_extract_industrial` artik gercek finansal borcu kullaniyor
   (bulunamazsa total_liab'a fallback). **Sadece XI_29 (sanayi) tarafi duzeltildi**,
   UFRS (Bankacilik/Sigorta) BILEREK dokunulmadi (farkli kaldirac metodolojisi kullaniyorlar,
   `sectors.py` icinde bunu belirten yorum var). Full re-fetch sonrasi **242/265 hissede**
   total_debt artik total_liabilities'ten farkli (fix etkili). AGHOL ornegi: borc 401.7 Mia ->
   166.5 Mia, risk_score 0.514 -> 0.201.

2. **`fetcher/data_fetcher.py` — current_assets/cash tutarsizlik sanity check.** ENKAI.IS'te
   `current_assets` (6.4 Mia) `cash`'ten (58.9 Mia) kucukti — muhtemelen yfinance'in bazi
   kalemleri farkli kur/birimde donmesinden (ENKA fiilen USD raporluyor). Genel kural eklendi:
   `current_assets < cash` ise ikisi de (`current_assets`, `current_liabilities`) None'a
   cekiliyor, asagi akan risk hesaplari bozuk veriyle calismiyor.

3. **`engine/sectors.py` — Ulasim (HOROZ) zarar guard'i.** Perakende'deki TKNSA mantiginin
   ayni: `UlasimAnaliz.calculate_fair_value`'da net kar negatifse `fair_value = None`
   (HOROZ -68M zarara ragmen EV/EBITDA ile +113% "ucuz" gorunuyordu).

4. **Turizm NAV routing (08 Tem'in 12. maddesi) — kod dogruydu, DB stale'di.** AVTUR/MERIT
   hala -94% gosteriyordu cunku kod degisikliginden sonra `run_all()` tekrar calistirilmamisti.
   **Tum evren (265 hisse) `fetch_all(force=True)` + `run_all()` ile yeniden cekildi/hesaplandi**
   (261/261 fetch ok, 261/265 analiz ok, 0 hata). Sonuc: AVTUR -94.4% -> -7.6%, MERIT -94.9% -> +56.7%,
   ikisi de dogru NAV yontemiyle. **14 Turizm hissesinin tamami manuel olarak turnover/route_nav
   uzerinden dogrulandi** — hicbirinde routing hatasi kalmadi. MAALT (-71.9%) ve AYCES (-80.6%)
   hala ekstrem ama bu gercek sinyal (piyasa fiyati NAV-iskontolu defter degerinin 1.8x-2.6x
   uzerinde) — kod hatasi degil.

**Yeni sektor: Spor**

5. `engine/sectors.py`'e **`SporAnaliz`** eklendi (`SECTOR_ANALYZERS["Spor"]`). GSRAY ve FENER
   `settings.toml`'da zaten "Spor" sektorune atanmisti, sadece analizor yoktu. Formul:
   ozkaynak sik negatif/guvenilmez oldugundan (FENER equity: -1.46 Mia) BVPS/F-K yerine
   **Gelir/Hisse x P/S x karlilik-ayari** (`ps=1.2`, `settings.toml`'a eklendi; agir zarar
   0.6x'e, kara yakinlik 1.0-1.3x'e cekiyor). Risk: D/E yerine **Borc/Gelir** + cari oran +
   net marj (negatif ozkaynakta D/E anlamsiz). GSRAY: fair=1.01 (+2.0%, risk 0.59). FENER:
   fair=1.66 (-46.2%, risk 0.56).
   - `ui/app.py` `SECTOR_LIST`'e "Spor" eklendi (dropdown'da yoktu).

6. **Stale AnalysisResult hatasi (genel).** GSRAY incelenirken bulundu, BJKAS.IS'te de vardi:
   sektor "Diger"e donse/analizor kalksa bile eski `AnalysisResult` satiri DB'de kaliyor,
   ekranda yanlis sektor+deger ile gorunmeye devam ediyordu (BJKAS +346% "ucuz" gosteriyordu,
   aslinda hic analiz edilmiyordu). `AnalysisRepository.delete(ticker)` eklendi,
   `runner.py`'de `analyzer is None` durumunda cagriliyor. BJKAS/TSPOR artik temiz (kayit yok).

## Acik konular / bekleyen kararlar (tasindi + guncellendi)
- FORTE +644%: F/K 2.6'da fiyatlaniyor, `_normalized_net_income` tek seferlik geliri
  yakalayamamis olabilir -> hala HENUZ DOKUNULMADI, incelemeye deger.
- Turizm NAV = muhasebe ozkaynagi (ekspertiz NAD degil); maliyet bedeliyle tasiyan otelciler
  pahali gorunur (MAALT, AYCES). MARTI tam tersi (+254.9%, defterin cok altinda) — bu da
  ayni sinirlamanin ters yonu olabilir (muhasebe degeri gercek piyasa degerini yansitmiyor
  olabilir), henuz derinlemesine incelenmedi.
- EPLAS.IS, LIDFA.IS hala 'Diger' + analizorsuz (bilerek, dokunulmadi).
- Banka/Sigorta (UFRS) total_debt=total_liab hala ayni — BILEREK dokunulmadi (madde 1'e bak).

## Git / GitHub guvenligi
- `config/settings.toml` git'te TAKIP EDILIYOR (gitignore'a alinmadi, bilincli tercih —
  `.gitignore` icinde bunu belirten yorum var). **Ilk commit'te sifre zaten
  `"YOUR_DB_PASSWORD"` placeholder'i ile commitlenmisti — gercek sifre HICBIR ZAMAN
  GitHub'a gitmedi.** Calisan kopyada gercek sifre (`config/settings.toml` icinde) sadece
  LOKAL, commit edilmeden once daima placeholder'a cevrilip push sonrasi geri yazildi.
- **Yeni oturumdaki Claude icin kural:** `settings.toml` degisikligi commit edilecekse,
  once password satirini `"YOUR_DB_PASSWORD"` yap, commit/push et, SONRA calisan kopyada
  gercek sifreyi geri yaz. Asla gercek sifreyi stage/commit etme.
- Remote'ta bir GitHub PAT (personal access token) URL icine gomulu duruyor
  (`git remote -v` ile gorunuyor) — bu repo icerigi degil, sadece lokal git config,
  push edilen dosyalara karismiyor ama yine de hassas, bashka yerde paylasilmamali.

## Teknik konvansiyonlar (onemli, degismedi)
- Dosya duzenleme: Turkce karakterli dosyalarda PowerShell string replace YERINE ascii
  `_patch_*.py` script yaz (FileSystem write) -> venv python ile calistir -> `ast.parse`
  dogrula -> sil. `utf-8-sig` oku, BOM'suz `utf-8` yaz, `assert count==1`.
- Her modul degisikliginden sonra ilgili `__pycache__` temizle.
- Konsol cp1254: Turkce cikti icin `cmd /c "python x.py > _out.txt 2>&1"; Get-Content _out.txt
  -Encoding UTF8` kalibi; script basina `sys.stdout = io.TextIOWrapper(sys.stdout.buffer,
  encoding='utf-8')`.
- DB dogrulama kalibi: `FinancialRepository.get_latest(t)`, `AnalysisRepository.get_by_ticker(t)`;
  analiz: `run_all()` / `run_single(t)` (fetch etmez, DB'den hesaplar); fetch: `fetch_single(t,
  force=True)` / `fetch_all(force=True)` (force=True ile 24h tazelik kontrolu atlanir).
  Evren `stocks` tablosu, `config/settings.toml [sectors.mapping]`'den gelir.
- Screener Piyasa Fiyati `AnalysisResult`'tan gelir -> fiyat guncellenince run_all da
  kosmali (UI'daki "Hisseleri Guncelle" ikisini de yapar). Fetch seviyesindeki duzeltmeler
  (orn. total_debt, current_assets sanity check) SADECE bir sonraki fetch'te devreye girer —
  run_all tek basina eski FinancialData'yi degistirmez, once force=True fetch gerekir.
