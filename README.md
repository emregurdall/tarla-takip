# Tarla takip

Sentinel-2 uydu görüntüleriyle tarlaların NDVI (yeşillik), NDRE (klorofil) ve NDMI (yaprak nemi) haritalarını çıkarır, hava durumuyla kök bölgesindeki suyu günlük hesaplar ve sulama zamanı yaklaşınca Telegram'dan haber verir.

- **Harita sayfası:** `https://emregurdall.github.io/tarla-takip/`
- **Otomatik çalışma:** Her gün 10:00'dan 18:00'e kadar her saat başı (Türkiye saati). Tarla ya da sulama kaydettiğinde de hemen çalışır.
- **Tamamen ücretsiz:** GitHub (çalıştırma ve sayfa), Element84 Earth Search (Sentinel-2), Microsoft Planetary Computer (Landsat), Open-Meteo (hava), Telegram.

## Nasıl karar veriyor?

1. **Su bilançosu (erken uyarı).** Sonbahar ekiminde toprak dolu kabul edilir; ilkbahar/yaz ekiminde önceki 120 günün hesabından ne kadar kuru olduğu bulunur. Bitki dönemleri sıcaklık toplamına göre belirlenir. Her gün bitkinin tükettiği su (hava durumundan referans buharlaşma × bitki katsayısı) eklenir, yağış ve senin girdiğin sulamalar düşülür. Eksik, bitkinin zorlanmadan alabileceği suyu (FAO-56 "RAW") geçince **sulama zamanı** olur. Önümüzdeki 7 günün hava tahminiyle **kaç gün kaldığı** önceden hesaplanır.
2. **Uydu.** Her bulutsuz geçişte tarlanın NDVI ve NDMI haritası çıkar. Bitki katsayısı mümkünse uydudaki gerçek yeşillikten alınır, yani hesap senin tarlana göre ayarlanır. Şunlar ayrıca uyarı verir:
   - NDVI'nın kısa sürede düşmesi
   - Yeşillik yerindeyken NDMI'nın düşmesi (su stresinin erken işareti)
   - Tarlanın bir kısmının geri kalanından belirgin şekilde zayıf olması (damlada tıkanan hat, salmada suyun ulaşmadığı uç)

3. **Bitki sağlığı.** Sulamadan bağımsız olarak şunlar da uyarı verir:
   - **Yerel gerileme:** Önceki bulutsuz görüntüye göre tarlanın bir kısmı geri kalanından belirgin şekilde gerilediyse (hastalık, zararlı, dolu, yatma, hayvan/makine hasarı). Haritada *Değişim* katmanında kırmızı görünür.
   - **Klorofil düşüşü (sararma):** Yeşillik yerindeyken kırmızı kenar bandından hesaplanan NDRE düşerse (azot eksikliği, pas gibi yaprak hastalıkları).
   - **Su birikintisi:** Tarlanın bir kısmında su görünürse (haritada mavi).
   - **Geride kalma:** Aynı ürünlü ve en fazla 7 gün arayla ekilmiş tarlalarının belirgin gerisinde kalırsa.
   - **Don ve sıcak:** Önümüzdeki günlerin tahmini, bitkinin o anki evresi için tehlikeli soğuk ya da sıcak gösteriyorsa (eşikler `islem/ayarlar.py`).

   Uydu sorunun **yerini ve zamanını** gösterir, **sebebini** söyleyemez; uyarı gelince yerinde bakmak gerekir.

4. **Susuzluk değerlendirmesi (kanıtlı).** Her tarlanın sayfasında, susuzluğun hangi verilere dayandığı tablo halinde gösterilir:
   - **Su hesabı:** Hava verisi + bitki katsayısı + sulama kayıtlarına göre kök bölgesi doluluğu.
   - **Yaprak sıcaklığı (Landsat 8/9 ısıl, 30 m):** TVDI yöntemi (Sandholt ve ark., 2002). Her görüntüde tarlanın çevresindeki 6 km'lik alanda, aynı yeşillikteki en sıcak pikseller "kuru kenarı", en serin yeşil pikseller "ıslak kenarı" verir; tarlanın yeri 0 (serin, sulu) ile 1 (kuru) arasında ölçülür. 0,6 ve üstü su stresi sayılır. Yeşillik azken (NDVI < 0,35) ya da görüntüde kuru-ıslak sıcaklık farkı 4 °C'den azken (kış, yağış sonrası) kullanılmaz. Veri: Microsoft Planetary Computer, USGS Landsat Collection 2 Level-2.
   - **Yaprak nemi (Sentinel-2 NDMI)** ve **yeşillik (Sentinel-2 NDVI)** eğilimi.

   En az iki bağımsız gösterge susuzluk gösterirse **"Susuzluk başladı"** denir ve Telegram'a kanıtlarıyla birlikte mesaj gider. Isıl görüntü stres gösterirken su hesabı toprağı dolu sayıyorsa (sulama kaydı eksik, damla hattı arızası gibi) ayrıca uyarılır.

5. **Geçmiş yıllarla karşılaştırma.** Program 2018'den bu yana Sentinel-2 arşivini tarla tarla işler ve geçmiş sezonları NDVI eğrisinden kendisi bulur: çıkış (yeşilliğin toprak seviyesinin 0,10 üstüne kalıcı çıktığı gün), en yüksek yeşillik ve sezon sonu. Çıkış Ekim–Şubat ise kış tahılı, Mart–Ağustos ise yaz ürünü sayılır. Not: Earth Search arşivinde 2022 yılı neredeyse boştur; o yılın sezonları eksik çıkabilir. Ekim tarihi çıkıştan geriye tahmin edilir (kış tahılında 18 gün, yaz ürününde 20 gün; 35 sezonun gerçek ekim tarihinden ölçüldü). Tarla sayfasındaki *Geçmiş yıllar* tablosundan her sezonun ürününü ve bildiğin ekim tarihini düzeltebilir, hatalı sezonları dışarıda bırakabilirsin (`docs/veri/sezonlar.json`). Bu sezon, aynı üründeki geçmiş sezonlarla ekimden sonraki gün sayısına göre hizalanıp karşılaştırılır; geçmiş 3+ sezonun hepsinden belirgin gerideyse uyarı gelir.

## Kullanım

- **Tarla eklemek:** Sayfada *+ Tarla ekle*, köşelere sırayla dokun, *Bitir*. Ad, ürün, ekim tarihi, sulama tipi ve toprak türünü gir.
- **Her ekimde** ürünü ve ekim tarihini güncelle. Hasat edince hasat tarihini gir.
- **Sulama kaydı:** Su hesabının doğru olması için önemli. İki yol var:
  - Sayfada tarlaya girip *+ Sulama kaydet*
  - Telegram botuna mesaj: `sula Kuyu yanı 70 dün` (mm ve tarih isteğe bağlı; yazmazsan salmada 70, damlada 30 mm ve bugün sayılır). Bot bir sonraki çalışmada (en geç birkaç saat) onaylar.
- **Telegram'dan durum:** `/durum` yaz; bir sonraki çalışmada tüm tarlaların listesi gelir.

## Bilmen gerekenler

- **Bulut:** Sentinel-2 bölgenin üzerinden birkaç günde bir geçer. Kışın 2–3 hafta temiz görüntü gelmeyebilir; bu sürede su hesabı hava verisiyle devam eder.
- **Çözünürlük:** Bir piksel 10 m × 10 m. Tarla kenarındaki bir piksel genişliğindeki şerit (yol, hendek) hesaba katılmaz.
- **Hesap bir tahmindir:** Toprak türü, kök derinliği ve bitki katsayıları FAO-56 tablolarından yaklaşık değerlerdir (`islem/ayarlar.py`). İlk sezon uyarıları kendi gözlemlerinle karşılaştır; gerekirse ayarları birlikte düzeltiriz.
- **Depo herkese açık:** GitHub'ın ücretsiz sayfa hizmeti için depo "public" olmalı. Yani tarla sınırların ve sonuçlar bağlantıyı bilen herkes tarafından görülebilir. Tarla adlarına kişisel bilgi yazma.
- **Open-Meteo** ücretsiz sürümü ticari olmayan kullanım içindir ve günlük 10.000 istek sınırı vardır. Bu program günde birkaç düzine istek yapar.

## Gübre önerisi

Her saat, ekili her buğday, arpa ve mısır tarlası için bu haftanın gübresini hesaplar.

- **Plan:** Toprak analizi olan tarlalarda (70lik: T2602667, 55lik: T2602668) 7 Aralık 2026 raporundaki damladan gübreleme programı kullanılır. 70lik bu sezon danelik arpa olduğu için rapordaki buğday programı arpaya uyarlandı (toplam ~9,4 kg/da saf azot, fosfor ve potasyum yok). Analizi olmayan tarlalarda yalnızca azot önerilir: silajlık buğday ~13 kg/da, silajlık mısır ~20 kg/da saf azot.
- **Bitki dönemi:** Ekimden beri günlük sıcaklık toplamı (buğday/arpa taban 0 °C, mısır taban 10 °C, üst 30 °C). Uyduda çıkış görüldüyse takvim ona göre kaydırılır. Sapa kalkma, sıcaklık toplamı erken dolsa da Şubat ortasından önce sayılmaz.
- **Gün seçimi (dronla serpme):** Üre, 6–10 mm'lik tek bir yağıştan 1–2 gün önce (ya da yağış öğleden sonra başlıyorsa aynı gün sabah) atılır; soğukta 6 mm yeter. Gün içinde 07–18 arası en az 2 saat kesintisiz rüzgar ≤ 15 km/sa, hamle ≤ 25 km/sa ve yağışsız saat olmalı; öneride bu saat aralığı yazılır. Sağanak (≥35 mm) günleri elenir. Dron kullanıldığı için tarlanın ıslaklığı engel sayılmaz. Salma sulama yakınsa gübre sulamadan hemen önce. Yağış yoksa ve dönem kapanmıyorsa "bekle" der, istersen yağış istemeyen amonyum nitrat seçeneğini verir. Damlada gübre kısa bir sulamayla verilir; her dönemin gübresi iki sulamaya bölünür (arada en az 7 gün).
- **Silajlık buğday/arpa:** Biçim penceresi (süt olum sonu – yumuşak hamur) sıcaklık toplamı ve takvimle tahmin edilir; pencereden 10 gün önce sulama uyarıları kesilir, son sulama / biçim / gecikme haberleri Telegram'dan gider (`SILAJ_BICIM`, ayarlar.py).
- **Uydu ayarı:** Klorofil (NDRE) aynı dönemdeki komşu tarlalardan belirgin düşükse azot %15 artar; danelik arpa sapa kalkmada çok sıksa (NDVI ≥ 0,80) %20 azalır.
- **Kayıt:** Sitede "Önerilen gübreyi verdim" ya da "+ Gübre kaydet". Telegram'da 🧪 Gübre kaydet düğmesi: tarla → gübre → miktar → gün (ya da yazarak `gübre 70lik tamam`, `gübre Evin Önü üre 13 dün`). Fazla verilen azot bir sonraki döneme sayılır; penceresi kaçan dönemin azotunun bir kısmı sonrakine eklenir.
- **Bildirim:** Pazartesi haftalık liste; öneri her değiştiğinde güncelleme (senin kaydın yüzünden değişirse mesaj yok); uygulama günü hatırlatma. Otomatik bildirimler yalnızca 10:00–19:00 arası gider. Telegram'da 📅 Bu hafta gübre ile istediğin an.
- **Telegram botu:** `.github/workflows/bot.yml` sabah başlar, 19:00'a kadar kesintisiz mesaj bekler ve hemen cevap verir; 10:00–18:00 arası her saat başı hesaplamayı da başlatır. Kayıtları `docs/sonuc/tg_gubreler.json` ve `tg_sulamalar.json`'a yazar ve hesaplamayı yeniden başlatır.
- **Damlada karıştırma ve tanklar:** Aynı sulamada verilecek gübreler, birbirini çöktürmüyorsa (kalsiyum–sülfat, kalsiyum–fosfat, fosfat–çinko çifti yoksa) birlikte önerilir ve nedeni yazılır; çöktürenler ayrı sulamaya alınır (`islem/gubre_karisim.py`). 3 × 1 ton tank: Tank 1 azot (üre, amonyum sülfat, amonyum nitrat), Tank 2 potasyum–fosfor (potasyum sülfat, MAP, potasyum nitrat), Tank 3 mikro besin (çinko sülfat, borik asit). Her tank için gübre kg'ı, su litresi ve çözme sırası verilir; bir tank tek dolumda yetmezse fazlası boş tanka ya da 4 gün sonraki sulamaya kalır. Tarla bilgilerine sektör debisi, sektör sayısı ve enjeksiyon debisi girilirse enjeksiyon süresi, sulama suyundaki derişim ve verilen su (mm) da hesaplanır.
- **Fosfor (MAP):** Sulama suyu analizi gelene kadar damladan verilmez (`islem/gubre_ayar.py` içinde `SU_ANALIZI_VAR`).

## Hasat kaydı

Botta 🌾 Hasat kaydet (tarla → gün → toplam ton ya da "58 römork 9") ya da sitede tarla sayfasındaki "Hasatlar" bölümü. Bu sezonun hasadıysa tarlanın hasat tarihi de yazılır; su ve gübre takibi durur. Ton/dekar hesaplanır, önceki hasatlarla karşılaştırılır. Eski yılların hasatları da sitede girilebilir. Kayıtlar: `docs/veri/hasatlar.json` (site), `docs/sonuc/tg_hasatlar.json` (bot).

## Klorofil uyarısı

Tarlanın tamamında NDRE önceki bulutsuz görüntüye göre 0,05 düşerse ve yeşillik yerindeyse uyarır. Aynı uydu geçişinde diğer tarlalarda da benzer düşüş varsa (ışık/pus etkisi) uyarmaz, yorumda belirtir. Ayrıca tarlanın bir kısmında (en az %3 ve 2 dekar) yeşillik yerindeyken klorofil geri kalanına göre belirgin düşerse bölgesel uyarı verir. Çıkış ve olgunlaşma dönemlerinde uyarmaz.

## Ek veri kaynakları

- **Landsat NDVI:** Landsat ısıl görüntüleriyle gelen kırmızı/yakın kızılötesi bantlardan NDVI ve NDMI; Sentinel-2'nin ±3 gün içinde bulutsuz görüntüsü yoksa boşluğu doldurur. Aynı gün (±1) çiftlerinden Landsat–Sentinel sapması hesaplanıp düzeltilir. Su hesabında (bitki katsayısı) kullanılır, uyarılarda kullanılmaz; grafikte içi boş eşkenar dörtgen.
- **Yağış olasılığı:** Open-Meteo çoklu tahmin (ECMWF IFS, ECMWF AIFS, ICON, GFS; ~170 üye). Her modelin olasılığı ayrı hesaplanıp ortalanır. Gübre gün seçiminde ölçüt, o gün ile ertesi günün toplam yağışının eşiği (6/10 mm) geçme olasılığının ≥ %50 olması (verilmiş öneri %40 altına inince geri alınır).
- **Sezon karnesi:** `islem/karne.py`. Ekimden hasada verim, su, gübre ve uydu gelişimi; aynı dönemdeki tarlalarla ve geçmişle karşılaştırma. `docs/sonuc/karneler.json`'da kalıcı saklanır; hasat kaydedilince Telegram'a gider, `karne` ya da `karne 70lik` ile istenir.
- **Boş tarla:** Bota `Çakmar boş` yazınca yeşerme yabancı ot sayılır, 6 ay sorulmaz.
- **Veri kaynağı denetimi:** Bir kaynak uzun süre alınamazsa sitede ve Telegram'da haber verilir. Kod değişince `test/birim_test.py` otomatik çalışır.
- **NASA ECOSTRESS (70 m):** Uzay İstasyonu ısıl kamerası; yalnız yerel 09–17 gündüz geçişleri. Tarla yüzey sıcaklığı, hava farkı ve aynı geçişte yeşil (NDVI ≥ 0,5) komşu tarlalara göre fark. Susuzluk değerlendirmesinde ısıl gösterge: Landsat ya da ECOSTRESS hangisi daha yeniyse. Komşulara göre +3 °C (ya da hava farkı ≥4 °C ve komşulara göre +1,5 °C) stres.
- **NASA GPM IMERG:** ≈10 km uydu yağışı (Late, yoksa Early). Geçmiş günlerde su hesabındaki yağış = hava modeli ile uydu yağışının ortalaması.
- **Yağış sorusu:** Son 7 günde bir gün model ile uydu yağışı en az 15 mm ve 3 kat farklıysa bot düğmelerle sorar (çok / az / arada / bilmiyorum / mm yaz). Cevap o günün yağışını belirler (`docs/sonuc/tg_yagis.json`).
- NASA için GitHub gizli değerleri: `EARTHDATA_USER`, `EARTHDATA_PASS` (Earthdata Login; "NASA GESDISC DATA ARCHIVE" ve LP DAAC uygulamaları onaylı olmalı).

## Toprak gözlemi sorusu

Uydu stres gösterirken (ısıl gösterge ya da iki uydu göstergesi) su hesabı toprağı %60'tan fazla dolu gösteriyorsa bot "toprak nasıl?" diye sorar (aynı olay için bir kez; "bakmadım" denirse ertesi gün, en fazla 3 kez). Cevaplar `docs/sonuc/tg_toprak.json`:
- **Kuru:** o günün sonunda kök bölgesi en az stres sınırına kadar boşalmış sayılır (sulama zamanı). Aynı sezonda tekrar "kuru" denirse tarlanın su tutma değeri %10 düşürülür (`su_tutma_carpan`, en az 0,7); sitede tarla bilgilerinden kaldırılabilir.
- **Islak / su birikmiş:** 5 gün susuzluk ve çelişki uyarısı gönderilmez; fazla su (havasız kök) ve suyu tarladan uzaklaştırma önerisi.
- **Normal nemli:** 5 gün susuzluk uyarısı gönderilmez; yaprakları hastalık, zararlı ve azot eksikliği için kontrol önerisi.

## Kurulum (bir kez)

### 1. GitHub hesabı ve depo
1. <https://github.com/signup> adresinden ücretsiz hesap aç.
2. Sağ üstteki **+** → **New repository**. Ad: `tarla-takip`, **Public** seç, **Create repository**.
3. Dosyaları depoya yükle (Claude yükleyebilir ya da *uploading an existing file* bağlantısıyla sürükleyip bırak; `.github` klasörünün de gittiğinden emin ol).

### 2. Harita sayfasını aç
Depoda **Settings → Pages**. *Source*: **Deploy from a branch**, *Branch*: **main**, klasör: **/docs** → **Save**. 1–2 dakika sonra sayfa `https://emregurdall.github.io/tarla-takip/` adresinde açılır.

### 3. Telegram botu
1. Telegram'da **@BotFather**'ı aç, `/newbot` yaz. İsim ver (ör. *Tarla Takip*), sonra `_bot` ile biten bir kullanıcı adı ver.
2. BotFather'ın verdiği **token**'ı kopyala (`123456:ABC...` gibi).
3. GitHub'da depo → **Settings → Secrets and variables → Actions → New repository secret**. Name: `TELEGRAM_TOKEN`, Secret: token → **Add secret**.
4. Telegram'da kendi botunu aç ve **/start** yaz. Bot seni bir sonraki çalışmada tanır ve "bağlandı" mesajı atar. (İlk /start yazan kişi botun sahibi olur; başkalarının mesajları yok sayılır.)

### 4. Sayfadan kaydetmek için anahtar
Sayfadaki **Ayarlar** penceresindeki adımları izle: GitHub'da *fine-grained* anahtar oluştur (yalnızca bu depo; *Contents* ve *Actions* izinleri *Read and write*), sayfaya yapıştır. Her cihazda bir kez gerekir; sadece bakmak için gerekmez.

### 5. İlk çalıştırma
Tarlaları çizip kaydettiğinde hesaplama kendiliğinden başlar. Son 5 ayın görüntüleri işlendiği için ilk çalışma 5–15 dakika sürebilir. İlerlemeyi depoda **Actions** sekmesinden izleyebilirsin.

## Dosyalar

| Yol | Ne |
|---|---|
| `islem/yaprak.py` | Yaprak analizi: örnek zamanı ve Telegram hatırlatması, sonucun yorumu, sapa kalkma azotunun ayarı (kaynaklar dosyanın başında) |
| `docs/index.html` | Site: Bugün (yapılacak işler), Harita (‹ › ile tarladan tarlaya geçiş), Kaydet, Karne. Uydu karelerinin kenarları yalnızca görünümde yumuşatılır, hesaplar ham değerlerle yapılır |
| `docs/veri/alanlar.geojson` | Tarla sınırları ve bilgileri (sayfa yazar) |
| `docs/veri/sulamalar.json` | Sayfadan girilen sulamalar |
| `docs/sonuc/` | Program çıktıları: `veri.json`, NDVI/NDMI resimleri, Telegram sulamaları, durum |
| `islem/` | Python programı (uydu, hava, su bilançosu, yorum, Telegram) |
| `islem/ayarlar.py` | Ürün, toprak ve uyarı eşikleri |
| `.github/workflows/guncelle.yml` | Zamanlanmış çalışma |
| `test/sahte_test.py` | Sahte verilerle deneme |
