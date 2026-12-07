# NewGo Globe — Instagram + TikTok otomasyonu

Her sabah 06:00'da (TR) günün 3 carousel gönderisini Claude ile üretir, lisanslı fotoğraflarla
çizer ve belirlenen saatlerde Instagram'a (carousel + hikaye), ~30 dk sonra TikTok'a (foto kaydırma) gönderir.
Pazartesi sabahları performans raporu yazar ve Instagram token'ını yeniler.

```
06:00  generate  -> Claude (konu+metin, web aramasıyla kaynaklı) -> Pexels görselleri -> 1080x1350 kareler
08:45  publish-instagram -> R2'ye yükle -> carousel + hikaye
09:15  publish-tiktok    -> aynı görseller, foto gönderi (taslak ya da doğrudan)
...    (12:40 ve 21:10 için aynısı; hafta sonu 10:30 / 13:30 / 21:30)
Pzt    report + token yenileme -> data/report.md
```

## Kurulum (bir kerelik)

1. **Özel GitHub deposu** aç, bu klasörün içeriğini yükle.
2. **Instagram**: hesabı İşletme hesabına çevir. developers.facebook.com'da uygulama aç,
   "Instagram API with Instagram Login" ekle, `instagram_business_basic` ve
   `instagram_business_content_publish` izinlerini ver. Uzun ömürlü token + Instagram kullanıcı ID'sini al.
3. **TikTok**: developers.tiktok.com'da uygulama aç, Login Kit + Content Posting API ekle
   (`video.publish`, `video.upload` kapsamları). Kendi hesabınla OAuth yapıp `refresh_token` al.
   Görsel alan adını (ör. cdn.newgoglobe.com) "URL properties" altında doğrula.
   Denetimden geçene kadar `config.yaml` içinde `post_mode: MEDIA_UPLOAD` kalsın
   (gönderi TikTok gelen kutuna düşer, uygulamada "Yayınla"ya basarsın).
4. **Cloudflare R2** kovası aç, herkese açık özel alan adı bağla, S3 API anahtarı oluştur.
5. **Pexels** (ücretsiz) ve **Anthropic** API anahtarı al.
6. Depo → Settings → Secrets and variables → Actions → şu sırları ekle:

| Secret | Nereden |
|---|---|
| ANTHROPIC_API_KEY | console.anthropic.com |
| PEXELS_API_KEY | pexels.com/api |
| IG_ACCESS_TOKEN, IG_USER_ID | Meta geliştirici paneli |
| TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET, TIKTOK_REFRESH_TOKEN | TikTok geliştirici paneli |
| S3_ENDPOINT, S3_ACCESS_KEY, S3_SECRET_KEY | Cloudflare R2 |
| GH_PAT | GitHub → Fine-grained token, bu depoda "Secrets: write" |

7. `config.yaml` içinde `storage.public_base_url` değerini kendi alan adınla değiştir.
8. Actions sekmesinde iş akışını etkinleştir → "Run workflow" → `generate` ile ilk testi yap.
   `queue/<tarih>/` altında kareleri gör, sonra `publish-instagram` ile elle bir yayın dene.

## Günlük kullanım

- **Onaylı mod**: `require_approval: true` yaparsan gönderiler sen `queue/<tarih>/<saat>/post.json`
  içinde `"approved": true` yapana kadar yayınlanmaz (GitHub mobil uygulamasından düzenlenebilir).
- **Hikaye anketi**: Instagram API'si anket/etiket eklemeye izin vermez. Her gönderinin
  `post.json` dosyasında `story_poll` hazır gelir; anketi akşam elle 30 saniyede eklersin.
- **Saat değiştirmek**: `config.yaml > slots` ve `automation.yml` içindeki cron satırlarını birlikte değiştir
  (cron UTC'dir, TR saatinden 3 çıkar).
- **Önizleme (API'siz)**: `python src/main.py preview ornek.json gorsel_klasoru --out onizleme`

## Maliyet (aylık, tahmini)

Anthropic ~5–15 $ (90 gönderi, web aramalı) · R2 ücretsiz katman · Pexels ücretsiz · GitHub Actions
özel depoda ~1.000 dk (ücretsiz kotanın içinde).

## Kurallar

- Başka hesapların görsellerini indirip kullanmaz; sadece Pexels lisanslı fotoğraflar ya da kendi AI görselin.
- Kaynaksız madde içeren gönderi kuyruğa girmez.
- AI görsel kullanırsan (`images.provider: ai`) Instagram'da AI etiketi otomatik açılır.
- Yazı tipi: Inter (SIL Open Font License).
