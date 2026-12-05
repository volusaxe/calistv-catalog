# Çalış TV — kanal kataloğu ve otomatik bakım

Bu depo, Çalış TV'nin sürümlü kanal JSON'unu ve zamanlanmış bakım işini barındırır. Uygulama/cihaz logu, kullanıcı bilgisi veya APK imzalama anahtarı içermez.

## Adresler

- Katalog: https://raw.githubusercontent.com/volusaxe/calistv-catalog/main/channels.json
- Son başarılı iş özeti (ilk başarılı tam çalışmadan sonra): https://raw.githubusercontent.com/volusaxe/calistv-catalog/main/reports/status.json
- İş akışı: `.github/workflows/catalog-update.yml`

**Bu dosyaların depoya yüklenmesi, Actions işinin çalışması ve TV uygulamasının bu endpoint'e bağlanması ayrı adımlardır.** Paket hazırlanmış olması, işin hesapta veya TV'de devrede olduğu anlamına gelmez.

## Otomasyon kapsamı

Her 6 saatte bir iptv-org Türkçe M3U listesi alınır. Mevcut yerel kanal kimlikleri/numaraları korunur. İncelenmiş katalog sürümü 1796456903: 188 kanal, 39 aktif olarak hazırlanmış kayıt, 44 birincil/yedek URL. Önceki 33 aktif kaydın kaynakları aynen korunmuştur. TV4, Ekotürk, PowerTürk TV (katalog adı: Powerturk TV), Cine 1, Kanal 15 ve France 24 English, 5 Aralık 2026 UTC tarihli iki turlu manifest/medya/canlı ilerleme ve kaynak-kökeni incelemesiyle manuel kapsam genişletmesine alınmıştır. Pasif 149 kanal ve yeni bilinmeyen kanallar kendiliğinden etkinleştirilmez. Bu dosyanın yerelde hazırlanması uzak depoda yayımlandığını veya TV’ye uygulandığını kanıtlamaz.

`policy.json`, 39 incelenmiş aktif kanal için önceden kaynak kökeni incelenmiş **kanala özel** HTTPS origin/path kapsamlarını içerir. Upstream tvg-id bu yerel kimliğe eşlenir. Bu kapsam içindeki yeni HLS adresi iki ayrı manifest→medya→canlı ilerleme kontrolünden geçerse eklenebilir. Bilinen kanalın ana kaynağı başarısız ve izinli alternatif iki kontrolü de geçiyorsa alternatif öne alınabilir. Başarısız veya listeden kaybolmuş mevcut adresler otomatik silinmez.

- Bilinmeyen kimlik, yeni origin, kapsam dışı yol ve özel Referer/User-Agent isteyen kaynak inceleme raporuna ayrılır.
- Path kapsamları CDN genelinde wildcard değildir; kanala özel dizinle sınırlıdır. Kanal başına tahsisli TRT hostlarında root kapsamı kullanılabilir. Bloomberg Europe için yalnız tam `eu.m3u8` yolu izinlidir; US/bölgesel feed'e otomatik dönüşmez.
- Yeni query parametreleri/kimlik doğrulama tokenları kabul edilmez; yalnız politikadaki sabit kamuya açık değerler kabul edilir.
- Önceden doğrulanmış DASH yedekleri korunur, ancak bu bakım aracı DASH canlı medya denetimi yapmaz; yeni DASH adresi eklemez veya DASH'ı taze test edilmiş göstermez.
- Testi geçen her URL bağımsız yedek sayılmaz. Aynı hosttaki farklı kalite adresleri aynı sunucu arızasına karşı koruma sağlamaz.

**Yeni köken/kimlik insan incelemesi gerektirir, rutin çalışma için sahibin her seferinde onayı gerekmez.** Kaynak incelemesi tüm yayıncıların yeniden dağıtım iznini veya hukuki uygunluğunu garanti etmez. Paywall/DRM/oturum/erişim koruması aşılmaz.

## Son kapsam genişletmesi

- Cine 1’in eski isim tabanlı kısıt etiketi tek başına ücretli yayın kanıtı değildi. Yalnız güncel resmî sitede açıkça yayımlanan belirli HTTPS canlı kaynak incelendi; başka Cine kayıtları topluca açılmadı. Cine 1 manifest yolu tam eşleşmeyle sınırlıdır.
- Ekotürk: yayıncı sayfası → yayıncı iframe’i → göreli HLS kaynağı. Kanal 15: yayıncı sayfasının bağlı JS varlığı → kanalın açık embed oynatıcısı → kanala özel CDN yolu. CDN’nin diğer kanal listesi genel yetki kabul edilmedi.
- France 24 English yalnız İngilizce feed yollarına sınırlandırılmıştır; Fransızca veya başka dil otomatik yedek olamaz. İki URL aynı yayıncı altyapısındadır, bağımsız CDN garantisi değildir.
- Bu kapsamın 7 adresi üretim otomasyonunun gerçek host/path kurallarıyla da iki ek canlı örnekten geçti. Kısa teknik test; cihazda decode, ayrı ses parçası veya kesintisiz çalışma kanıtı değildir.
- Süreli oturum/token kaynaklarına genel izin eklenmedi. TV8/Kanal 7 gibi manifesti açılıp medya isteği hata veren kayıtlar etkinleştirilmedi. Sıkıştırma yanıtı nedeniyle test aracının doğrulayamadığı mevcut kaynak yalnız bu nedenle silinmedi.

## Koruyucu sınırlar

- HTTPS, sertifika doğrulama, her yönlendirmede izinli host ve kamuya açık IP kontrolü; DNS doğrulanan IP'ye sabitlenerek bağlantı kurulur, TLS SNI orijinal hosttur.
- Sınırlı yanıt/segment baytları ve süreler; en çok 4 eşzamanlı kaynak, her probe için en çok 9 HTTP isteği.
- Segmentin sınırlı başlangıcı örneklenir; sürekli video kaydı yapılmaz. Şifreli HLS anahtarları indirilmez.
- Boş/HTML/aşırı küçülmüş M3U ve olağandışı toplu değişiklik yayınlamayı durdurur.
- Yeni kaynak sayısı, toplam kanal başına kaynak ve tek koşudaki değişiklik sayısı sınırlıdır.
- Geçerli JSON şeması ve kararlı ID/numara/isim/kategori/aktiflik kontrolünden sonra atomik dosya değişimi; yalnız başarılı koşu commit edilir.
- İşler seri çalışır. Git push çakışmasında force-push yapılmaz; sonraki koşu tekrar dener.
- Her gerçek katalog değişiminde catalogVersion +1 olur. Sırf saat değişti diye katalog sürümü artmaz. Başarılı iş özeti ayrı güncellenir.
- Git geçmişi önceki katalogları saklar. Güvenli geri dönüş: eski içeriği geri alırken **catalogVersion mevcut sürümden büyük** yapılmalıdır; Android eski sürüm numarasını reddeder.

## Kurulum

1. Bu deponun `main` dalına paket içeriğini, klasör yollarını koruyarak yükle. ZIP dosyasını tek başına depoya yüklemek kurulum değildir.
2. `.github/workflows/catalog-update.yml` dosyasının gerçekten bu yolda bulunduğunu kontrol et.
3. Actions sekmesinde gerekirse iş akışlarını etkinleştir.
4. **CalisTV katalog guncelleme → Run workflow → main → Run workflow** ile ilk tam denetimi başlat.
5. Yeşil işin yalnız `tests` değil **Kaynaklari denetle ve katalogu yayinla** job'unu da başarıyla tamamladığını ve `reports/status.json` dosyasının oluştuğunu kontrol et. Dosya yükleme olayı yalnız testleri çalıştırır; güncelleme işi için ilk manuel çalıştırma veya schedule gerekir.
6. Push 403 hatası varsa Settings → Actions → General → Workflow permissions bölümündeki hesap/depo kısıtlarını incele. Kod yalnız bu depoya yazma izni ister. Branch protection veya kuruluş politikası engelliyorsa kaldırmadan önce güvenlik etkisini değerlendir; PAT paylaşma.

Workflow, test job'unda yalnız okuma; güncelleme job'unda contents:write kullanır. Kişisel erişim anahtarı veya ek secret gerekmez. GitHub'ın otomatik `GITHUB_TOKEN` değeri yalnız yayınlama adımına aktarılır; kaynak denetimi HTTPS isteklerine eklenmez. Actions bileşenleri 5 Aralık 2026'da kontrol edilen commit SHA'larına sabitlenmiştir.

## Takvim ve hizmet sınırları

Cron: `23 */6 * * *` (UTC); hedef Türkiye saatleri 03:23, 09:23, 15:23, 21:23. GitHub zamanlanmış işleri geciktirebilir veya hizmet/politika nedeniyle durdurabilir; kesin saat ve sonsuza dek bakım gerektirmeyen hizmet garantisi yoktur. Public depolarda 60 gün depo etkinliği yoksa schedule devre dışı kalabilir. Bu işin başarılı özet commit'leri normalde depo etkinliği üretir, fakat bunu koşulsuz bir süreklilik garantisi sayma. Başarısız çalışma bildirimlerini hesap bildirim ayarlarından açabilirsin.

Resmî takvim davranışı: https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule

## Rapor / test

Ayrıntılı aday ve kaynak sonuçları Actions çalışmasının `katalog-denetim-*` artifact'ındadır (14 gün). Tam URL yerine hash ve host raporlanır. `reports/status.json` son başarılı tam koşuyu gösterir; iş sonradan başarısızsa bu dosyanın zamanı eskir. Başarısız koşu eski başarılı zamanı güncellemez.

Kısa canlı HTTP/HLS/medya ilerleme kontrolleri; gerçek video/ses decode, ayrı audio rendition'larının tamamı, kanal logosunun insan gözüyle kimliği veya Türkiye cihazında uzun süreli kesintisiz oynatma kanıtı değildir. GitHub runner'ının coğrafi erişimi Türkiye'deki TV'den farklı olabilir; 403 tek başına kanal silme nedeni olmaz.

Yerel test (Python 3.12):

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python scripts/update_catalog.py --sample-channels 3
```

`--sample-channels` katalog veya başarılı tam iş özetini yayımlamaz. Tam bakım: `python scripts/update_catalog.py`.

Bu sürüm katalog imzası üretmez; bütünlük güveni GitHub hesabı, HTTPS, izinli endpoint ve şema/sürüm kontrollerine dayanır. Hesap güvenliği için 2FA kullan. İmza doğrulaması ayrıca uygulanmadan imzalı katalog diye sunulmamalıdır.
