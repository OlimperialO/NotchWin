# NotchWin

Windows 10/11 için macOS tarzı **çentik (notch)** ve **dock** uygulaması.

[![Tanıtım videosunu izle](docs/images/video-onizleme.jpg)](https://github.com/OlimperialO/NotchWin/releases/download/v1.0/NotchWin-tanitim.mp4)

*▶️ Tanıtım videosunu izlemek için resme tıklayın.*

## Özellikler
- Ekranın üst ortasında saat gösteren çentik; üzerine gelince açılır
- Müzik kontrolü: albüm kapağı, şarkı adı, ilerleme çubuğu, dalga animasyonu
- Ses çubuğu, pano geçmişi, dosya rafı, sayaç ve takvim sekmesi
- Bildirim önizlemesi ve ses çıkışı değişim göstergesi
- Cam efektli dock: büyüyen simgeler, canlı pencere önizlemesi, rozetler, sürükle-bırak
- Özel Başlat paneli, tema (Sistem / Koyu / Açık) ve vurgu rengi
- Tam ekranda otomatik gizlenme, çoklu ekran desteği, `Ctrl+Alt+N` kısayolu

## Ekran görüntüleri

| Müzik | Pano geçmişi |
|---|---|
| ![Müzik](docs/images/centik-muzik.jpg) | ![Pano](docs/images/centik-pano.jpg) |
| **Dosya rafı** | **Zamanlayıcı** |
| ![Dosya rafı](docs/images/centik-dosya-rafi.jpg) | ![Zamanlayıcı](docs/images/centik-zamanlayici.jpg) |

| Dock | Başlat paneli | Hızlı ayarlar |
|---|---|---|
| ![Dock](docs/images/dock.jpg) | ![Başlat paneli](docs/images/baslat-paneli.jpg) | ![Hızlı ayarlar](docs/images/hizli-ayarlar.jpg) |

## Kurulum
**[⬇️ NotchWinKurulum.exe indir](https://github.com/OlimperialO/NotchWin/releases/latest)** — indirip çalıştırın, kurulum sihirbazı gerisini halleder.

Kaynaktan çalıştırmak için (Python 3.10+):
```
pip install -r requirements.txt
pythonw notch.py
```

Exe oluşturmak için `build.bat` dosyasını çalıştırın; `NotchWin.exe` ve `NotchWinKurulum.exe` oluşur.

## Lisans
Bu proje [GNU GPL v3.0](LICENSE) lisansı ile dağıtılmaktadır.
