"""Win32 monitor enumeration and FFmpeg desktop capture."""
import ctypes as ct
from ctypes import wintypes as wt
from dataclasses import dataclass
import shutil
import subprocess


@dataclass(frozen=True)
class Monitor:
    name: str
    x: int
    y: int
    width: int
    height: int
    primary: bool


class MonitorInfo(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("monitor", wt.RECT),
                ("work", wt.RECT), ("flags", wt.DWORD), ("name", wt.WCHAR * 32)]


def monitors():
    user = ct.WinDLL("user32", use_last_error=True)
    user.SetProcessDpiAwarenessContext.argtypes = [wt.HANDLE]
    user.SetProcessDpiAwarenessContext(ct.c_void_p(-4))
    callback_type = ct.WINFUNCTYPE(wt.BOOL, wt.HANDLE, wt.HDC,
                                  ct.POINTER(wt.RECT), wt.LPARAM)
    user.GetMonitorInfoW.argtypes = [wt.HANDLE, ct.POINTER(MonitorInfo)]
    user.EnumDisplayMonitors.argtypes = [wt.HDC, ct.POINTER(wt.RECT), callback_type, wt.LPARAM]
    results = []

    @callback_type
    def visit(handle, _dc, _rect, _data):
        info = MonitorInfo(size=ct.sizeof(MonitorInfo))
        if not user.GetMonitorInfoW(handle, ct.byref(info)):
            return False
        r = info.monitor
        results.append(Monitor(info.name, r.left, r.top, r.right-r.left,
                               r.bottom-r.top, bool(info.flags & 1)))
        return True

    if not user.EnumDisplayMonitors(None, None, visit, 0):
        raise ct.WinError(ct.get_last_error())
    return sorted(results, key=lambda m: (not m.primary, m.name))


ENCODERS = {
    "h264_nvenc": ["-preset", "p1", "-tune", "ull", "-zerolatency", "1", "-rc", "cbr", "-rc-lookahead", "0", "-delay", "0", "-forced-idr", "1"],
    "h264_amf": ["-usage", "ultralowlatency", "-quality", "speed"],
    "h264_qsv": ["-preset", "veryfast", "-async_depth", "1", "-look_ahead", "0"],
    "libx264": ["-preset", "ultrafast", "-tune", "zerolatency"],
}


def capture_command(ffmpeg, monitor, args, encoder, dxgi=None):
    command = [ffmpeg, "-hide_banner", "-loglevel", "warning", "-nostdin"]
    direct = dxgi is not None and encoder in ("h264_nvenc", "h264_amf")
    if dxgi is not None:
        adapter, output = dxgi
        command += ["-init_hw_device", f"d3d11va=desktop:{adapter}",
                    "-filter_hw_device", "desktop", "-filter_complex",
                    f"ddagrab=output_idx={output}:framerate={args.fps}:draw_mouse=1" +
                    ("" if direct else ",hwdownload,format=bgra")]
    else:
        command += ["-f", "gdigrab", "-framerate", str(args.fps), "-draw_mouse", "1",
                    "-offset_x", str(monitor.x), "-offset_y", str(monitor.y),
                    "-video_size", f"{monitor.width}x{monitor.height}", "-i", "desktop"]
    if not direct:
        command += ["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2,scale=out_color_matrix=bt709:out_range=tv",
                    "-pix_fmt", "yuv420p"] if dxgi is None else []
        if dxgi is not None:
            command[command.index("-filter_complex") + 1] += ",scale=out_color_matrix=bt709:out_range=tv,format=yuv420p"
    return command + ["-an", "-c:v", encoder, *ENCODERS[encoder], "-bf", "0", "-g", str(args.gop),
                      "-b:v", args.bitrate, "-fps_mode", "passthrough", "-colorspace", "bt709", "-color_primaries", "bt709",
                      "-color_trc", "bt709", "-color_range", "tv", "-flush_packets", "1",
                      "-f", "h264", "pipe:1"]


class Capture:
    name = "windows"

    def __init__(self, monitor, args):
        self.monitor = monitor
        self.args = args
        self.ffmpeg = shutil.which("ffmpeg")
        if not self.ffmpeg:
            raise RuntimeError("Install FFmpeg and add it to PATH")
        self.process = None
        self.encoders = list(ENCODERS) if args.encoder == "auto" else [args.encoder]
        self.index = 0
        dxgi = dxgi_output(monitor) if monitor.width % 2 == monitor.height % 2 == 0 else None
        self.candidates = ([(encoder, dxgi) for encoder in self.encoders] if dxgi else [])
        self.candidates += [(encoder, None) for encoder in self.encoders]

    def start_capture(self):
        encoder, dxgi = self.candidates[self.index]
        print(f"Starting {'Desktop Duplication' if dxgi else 'GDI'} capture with {encoder}", flush=True)
        self.process = subprocess.Popen(capture_command(self.ffmpeg, self.monitor, self.args, encoder, dxgi),
                                        stdout=subprocess.PIPE, bufsize=0)
        return self.process.stdout

    def try_next(self):
        self.index = min(self.index + 1, len(self.candidates) - 1)

    def stop_capture(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
            self.process.stdout.close()
            self.process = None


class OutputDescription(ct.Structure):
    _fields_ = [("name", wt.WCHAR * 32), ("rect", wt.RECT),
                ("attached", wt.BOOL), ("rotation", wt.DWORD), ("monitor", wt.HANDLE)]


def dxgi_output(monitor):
    """Find the adapter and output indices by display name, never by list order."""
    import uuid
    factory = ct.c_void_p()
    iid = (ct.c_ubyte * 16).from_buffer_copy(uuid.UUID("770aae78-f26f-4dba-a829-253c83d1b387").bytes_le)
    create = ct.WinDLL("dxgi").CreateDXGIFactory1
    create.argtypes = [ct.c_void_p, ct.POINTER(ct.c_void_p)]
    if create(ct.byref(iid), ct.byref(factory)) < 0:
        return None

    def call(obj, slot, result, types, *args):
        vtable = ct.cast(obj, ct.POINTER(ct.POINTER(ct.c_void_p))).contents
        return ct.WINFUNCTYPE(result, ct.c_void_p, *types)(vtable[slot])(obj, *args)

    def release(obj):
        call(obj, 2, wt.ULONG, [])

    def enumerate_objects(parent, slot):
        index = 0
        while True:
            obj = ct.c_void_p()
            if call(parent, slot, ct.c_long, [wt.UINT, ct.POINTER(ct.c_void_p)], index, ct.byref(obj)) < 0:
                break
            try:
                yield index, obj
            finally:
                release(obj)
            index += 1

    try:
        for adapter_index, adapter in enumerate_objects(factory, 12):
            for output_index, output in enumerate_objects(adapter, 7):
                desc = OutputDescription()
                if call(output, 7, ct.c_long, [ct.POINTER(OutputDescription)], ct.byref(desc)) >= 0:
                    if desc.attached and desc.name == monitor.name:
                        # Desktop Duplication exposes rotated surfaces; use GDI
                        # for portrait until a GPU rotation path is available.
                        return (adapter_index, output_index) if desc.rotation == 1 else None
    finally:
        release(factory)
    return None
