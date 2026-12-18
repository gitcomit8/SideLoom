# SideLoom

SideLoom is a Windows port of [Tandem by Saharsh Baiju](https://github.com/saharshbaiju/tandem), designed to use an Android phone or tablet as an extended display with low-latency native H.264 streaming.

## Windows setup (development build)

Install Windows 10 or 11, Python 3.11 or newer, FFmpeg with Desktop Duplication and H.264 encoders, and OpenSSL. Make `ffmpeg.exe` and `openssl.exe` available on PATH. For USB debugging, install Android platform tools (`adb.exe`) too.

A real additional display requires a Windows indirect display driver. Install a compatible signed virtual display driver separately (for example, [Virtual Display Driver](https://github.com/VirtualDrivers/Virtual-Display-Driver/releases)), enable its monitor, and select **Extend these displays** in Windows Settings > System > Display. Set the virtual monitor resolution to match your phone and choose its refresh rate there. A physical secondary display can also be streamed.

From the project directory in Windows Terminal:

```powershell
.\windows\sideloom.cmd --list-displays
.\windows\sideloom.cmd --display 2
```

Replace 2 with the virtual display number shown by the first command. A QR code will appear in the terminal. Allow incoming connections to Python on your private network if prompted by Windows Firewall. Scan the QR code with the SideLoom Android app. Ctrl+C stops the host. The separately managed virtual display remains installed and enabled until you disable it in Windows.

USB debugging transport:

```powershell
.\windows\sideloom.cmd --display 2 --usb
```

The phone must have USB debugging enabled and authorize the computer. Wi-Fi and USB tethering use the same TLS connection over IP. If the QR omits the address of the desired network adapter, pass `--address <computer-ip>`.

## Android app

If you already have the original Tandem client installed, you can test the Windows host using `--compatible-qr`.

With JDK 17 and Android SDK 36 installed, build from source:

```powershell
cd android
.\gradlew.bat assembleDebug
```

Install `app\build\outputs\apk\debug\app-debug.apk` on your phone. The app has a distinct package ID and can coexist with upstream Tandem. It supports Android 8 and newer.

## Performance

- Desktop Duplication captures the selected monitor through D3D11. Where supported, NVENC and AMF accept GPU textures directly. Intel Quick Sync and software encoding can use downloaded frames.
- Automatic fallback tries hardware encoders and then software encoding, with GDI capture as a compatibility path if Desktop Duplication fails.
- The defaults are 60 FPS, 20 Mbit/s H.264, no B-frames, and one-second keyframe intervals. Phone-reported decoder and display capabilities can lower the stream rate automatically. The wire protocol, TLS pairing, GOP resynchronization and Android MediaCodec decoder are inherited from Tandem.
- Touch, pointer and keyboard messages are handled with Windows input APIs. `--no-input` disables remote input.

Try `--fps 60 --bitrate 25M --encoder h264_nvenc` on an NVIDIA GPU, or omit `--encoder` to allow automatic selection. Windows capture and encoding latency depend on the driver, GPU, virtual display and transport. The upstream Linux latency figures have not yet been reproduced or measured on Windows.

## Development status

The Windows host and Android rebrand are implemented in source. Windows hardware validation, an integrated signed display driver, automatic virtual monitor creation/removal, phone-driven resolution and orientation changes, and packaged Windows releases remain outstanding.

The original Linux host and reference documentation remain in `linux/` and `docs/`.

## License and attribution

Based on Tandem by Saharsh Baiju · [github.com/saharshbaiju/tandem](https://github.com/saharshbaiju/tandem). Distributed under [GPL-3.0](LICENSE) with the additional terms in [NOTICE](NOTICE).

Windows capture references: [Microsoft indirect display driver overview](https://learn.microsoft.com/en-us/windows-hardware/drivers/display/indirect-display-driver-model-overview), [FFmpeg Desktop Duplication](https://ffmpeg.org/pipermail/ffmpeg-cvslog/2022-July/133050.html), and [FFmpeg capture device documentation](https://ffmpeg.org/ffmpeg-devices.html).
