# Çalışma raporları

`status.json`, ilk **başarılı tam** Actions denetiminde oluşturulur. Son başarılı çalışmanın zamanı, kaynak sayıları ve yayımlanan katalog sürümünü içerir. Bu dosyanın olmaması ilk tam koşunun henüz tamamlanmadığı anlamına gelebilir.

Ayrıntılı `last_run.json` git geçmişine eklenmez; ilgili Actions koşusunun `katalog-denetim-*` artifact'ına yüklenir. Başarısız veya yalnız örnek (`--sample-channels`) çalışma başarılı tam koşu zamanını güncellemez.

Başarılı iş tüm yayınların açıldığı anlamına gelmez. Kaynak bazında başarısızlıklar son sağlam kataloğu silmeden raporlanır. GitHub runner erişimi gerçek TV bağlantısından farklı olabilir.
