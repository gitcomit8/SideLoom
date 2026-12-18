"""SideLoom Windows host using the original Tandem wire protocol."""
import argparse
import ctypes as ct
from ctypes import wintypes as wt
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "linux"))
import about
import qr
import secure_link
import tandemd as stream
from phone_input import PhoneInput
from display import Capture, ENCODERS, monitors
from input import Keyboard, Pointer, TouchSurface


def pairing_uri(args, hosts):
    key = secure_link.ensure_pairing_key()
    cert, _ = secure_link.certificate_paths()
    query = urlencode(dict(h=",".join(hosts), p=args.port, n=socket.gethostname()[:24],
                           k=key, f=secure_link.b64url(secure_link.certificate_fingerprint(cert)),
                           v=secure_link.PROTOCOL_VERSION), safe=",")
    scheme = "tandem" if args.compatible_qr else "sideloom"
    return f"{scheme}://c?" + query


def addresses(args):
    hosts = list(args.address or [])
    if not hosts:
        for entry in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            address = entry[4][0]
            if not address.startswith("127.") and address not in hosts:
                hosts.append(address)
    if args.usb:
        adb = shutil.which("adb")
        if not adb:
            raise RuntimeError("ADB is required for --usb")
        subprocess.run([adb, "reverse", f"tcp:{args.port}", f"tcp:{args.port}"], check=True)
        hosts.insert(0, "127.0.0.1")
    if not hosts:
        raise RuntimeError("No local IPv4 address found; specify --address or --usb")
    return hosts[:5]


def parse_capture(pipe, broadcaster, stop, restart, monitor):
    import msvcrt
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    kernel.PeekNamedPipe.argtypes = [wt.HANDLE, wt.LPVOID, wt.DWORD,
                                    wt.LPVOID, ct.POINTER(wt.DWORD), wt.LPVOID]
    handle = msvcrt.get_osfhandle(pipe.fileno())
    def emit(nal):
        kind, first = stream._nal_header(nal)
        broadcaster.feed(kind, nal, first)
    splitter = stream.AnnexBSplitter(emit, broadcaster.stream_corrupted)
    heartbeat = time.monotonic()
    last_chunk = heartbeat
    first_byte = False
    while not stop.is_set() and not restart.is_set():
        available = wt.DWORD()
        if not kernel.PeekNamedPipe(handle, None, 0, None, ct.byref(available), None):
            return "eof"
        if available.value:
            chunk = pipe.read(min(available.value, 1 << 20))
            if not chunk:
                return "eof"
            first_byte = True
            splitter.push(chunk)
            last_chunk = time.monotonic()
        else:
            if time.monotonic() - last_chunk >= 0.003:
                splitter.flush_tail()
            stop.wait(0.001)
        if not first_byte and time.monotonic() - last_chunk >= 4:
            return "eof"
        if time.monotonic() - heartbeat > 0.5:
            broadcaster.tick()
            if monitor not in monitors():
                raise RuntimeError("Selected display changed or disconnected; restart SideLoom")
            heartbeat = time.monotonic()
    return "stopped"


def main():
    parser = argparse.ArgumentParser(description="SideLoom for Windows", formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--version", action="version", version=f"SideLoom {about.VERSION}\n{about.CREDIT}\n{about.LICENSE}")
    parser.add_argument("--list-displays", action="store_true")
    parser.add_argument("--display", type=int, help="display number from --list-displays")
    parser.add_argument("--allow-primary", action="store_true", help="allow mirroring the primary display")
    parser.add_argument("--fps", type=int, choices=range(1, 121), default=60, metavar="1-120")
    parser.add_argument("--bitrate", default="20M")
    parser.add_argument("--encoder", choices=["auto", *ENCODERS], default="auto")
    parser.add_argument("--port", type=int, choices=range(1, 65536), default=5000, metavar="PORT")
    parser.add_argument("--address", action="append", help="IP address to include in the pairing QR")
    parser.add_argument("--usb", action="store_true", help="enable USB debugging transport via ADB")
    parser.add_argument("--no-input", action="store_true")
    parser.add_argument("--compatible-qr", action="store_true",
                        help="pair with the original Tandem Android client")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("the Windows host requires Windows 10 or 11")
    displays = monitors()
    for i, display in enumerate(displays, 1):
        print(f"{i}. {display.name}: {display.width}x{display.height} at ({display.x}, {display.y})" +
              (" (primary)" if display.primary else ""))
    if args.list_displays:
        return
    if args.display is None:
        args.display = int(input("Select the extended display number: "))
    if not 1 <= args.display <= len(displays):
        parser.error("invalid display number")
    monitor = displays[args.display-1]
    if monitor.primary and not args.allow_primary:
        parser.error("select an extended display, or explicitly pass --allow-primary")
    args.width, args.height = (monitor.width + monitor.width % 2, monitor.height + monitor.height % 2)
    args.fps_max, args.fps_why = args.fps, ""
    args.gop, args.scale, args.quality, args.codec = args.fps, 1.0, "high", "h264"
    args.side = "left" if monitor.x < 0 else "right" if monitor.x > 0 else "up" if monitor.y < 0 else "down"
    capture = Capture(monitor, args)
    gatekeeper = secure_link.Gatekeeper.from_files()
    hosts = addresses(args)
    stop, restart = threading.Event(), threading.Event()
    surface = pointer = keyboard = None
    phone_input = broadcaster = None
    listener = None
    rate_control = None
    try:
        if not args.no_input:
            try:
                surface = TouchSurface(monitor)
            except OSError as error:
                print(f"Touch unavailable: {error}")
            pointer = Pointer(monitor)
            keyboard = Keyboard()
        phone_input = PhoneInput(surface, "Touch injection unavailable or disabled", pointer=pointer, keyboard=keyboard)
        broadcaster = stream.Broadcaster(stream.build_banner_payload(args, "windows"), phone_input)
        broadcaster.keyframes = stream.KeyframeSource(capture, restart.set)
        rate_control = stream.device_fit.DeviceFit(
            lambda: (args.width, args.height), restart.set, stream.log,
            rate_changed=lambda: stream.agreed_fps(args, broadcaster)[0] != args.fps)
        broadcaster.on_phone_rates = rate_control.on_rate
        listener = threading.Thread(target=stream.accept_loop, args=("0.0.0.0", args.port, broadcaster, gatekeeper, stop), daemon=True)
        listener.start()
        client_name = "Tandem" if args.compatible_qr else "SideLoom"
        print(f"SideLoom {about.VERSION}\n{about.CREDIT}\nScan this QR with the {client_name} Android app:")
        for line in qr.render_halfblocks(qr.encode(pairing_uri(args, hosts)), quiet=4):
            print("\033[30;107m" + line + "\033[0m")
        print("Press Ctrl+C to stop.", flush=True)
        failures = 0
        while not stop.is_set():
            started = time.monotonic()
            pipe = capture.start_capture()
            reason = parse_capture(pipe, broadcaster, stop, restart, monitor)
            capture.stop_capture()
            if stop.is_set():
                break
            restart.clear()
            broadcaster.stream_restarted()
            rate, why, reason_text = stream.agreed_fps(args, broadcaster)
            if rate != args.fps:
                args.fps, args.fps_why, args.gop = rate, why, rate
                stream.log(stream.fps_line(args, reason_text))
                broadcaster.set_banner(stream.build_banner_payload(args, "windows"))
            failures = failures + 1 if time.monotonic() - started < 10 and reason == "eof" else 0
            if reason == "eof" and failures:
                capture.try_next()
            if failures >= len(capture.candidates) + 2:
                raise RuntimeError("FFmpeg repeatedly failed to capture the selected display")
            stop.wait(0.2)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        if rate_control:
            rate_control.stop()
        if listener:
            listener.join(timeout=4)
        capture.stop_capture()
        if broadcaster:
            broadcaster.close_all()
        if phone_input:
            phone_input.close()
        if surface:
            surface.close()
        if pointer:
            pointer.close()
        if keyboard:
            keyboard.close()
        if args.usb:
            subprocess.run(["adb", "reverse", "--remove", f"tcp:{args.port}"], check=False)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"SideLoom: {error}", file=sys.stderr)
        sys.exit(1)
