# -*- coding: utf-8 -*-
"""视觉验收：40 只自选股时，设置窗「自选管理」页的滚动条与末行是否可见。"""
import ctypes, os, subprocess, sys, time
from ctypes import wintypes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))
from dingpan import win32 as w32  # noqa: E402

u, g = w32.user32, w32.gdi32
EXE = os.path.join(ROOT, 'dist', 'dingpan.exe')
HOME = r'C:\Users\Administrator\AppData\Local\Temp\dingpan_scroll_test'
OUT = os.path.join(ROOT, 'tools', '..', 'page_shots')
os.makedirs(OUT, exist_ok=True)


def grab(hwnd, path):
    r = wintypes.RECT(); u.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    if w <= 0 or h <= 0:
        return 0
    hdc = u.GetWindowDC(hwnd)
    mdc = g.CreateCompatibleDC(hdc)
    bmp = g.CreateCompatibleBitmap(hdc, w, h)
    g.SelectObject(mdc, bmp)
    ok = u.PrintWindow(hwnd, mdc, 2)
    class BI(ctypes.Structure):
        _fields_ = [('biSize', wintypes.DWORD), ('biWidth', wintypes.LONG),
                    ('biHeight', wintypes.LONG), ('biPlanes', wintypes.WORD),
                    ('biBitCount', wintypes.WORD), ('biCompression', wintypes.DWORD),
                    ('biSizeImage', wintypes.DWORD), ('biXPelsPerMeter', wintypes.LONG),
                    ('biYPelsPerMeter', wintypes.LONG), ('biClrUsed', wintypes.DWORD),
                    ('biClrImportant', wintypes.DWORD)]
    bi = BI(); bi.biSize = ctypes.sizeof(BI); bi.biWidth = w; bi.biHeight = -h
    bi.biPlanes = 1; bi.biBitCount = 32
    buf = ctypes.create_string_buffer(w * h * 4)
    g.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    hdr = b'BM' + (54 + len(buf.raw)).to_bytes(4, 'little') + b'\0\0\0\0' + (54).to_bytes(4, 'little')
    info = (40).to_bytes(4, 'little') + w.to_bytes(4, 'little') + (-h).to_bytes(4, 'little', signed=True) \
        + (1).to_bytes(2, 'little') + (32).to_bytes(2, 'little') + (0).to_bytes(4, 'little') \
        + len(buf.raw).to_bytes(4, 'little') + b'\0' * 16
    open(path, 'wb').write(hdr + info + buf.raw)
    g.DeleteObject(bmp); g.DeleteDC(mdc); u.ReleaseDC(hwnd, hdc)
    return ok


def pump(ms):
    end = time.time() + ms / 1000
    msg = wintypes.MSG()
    while time.time() < end:
        while u.PeekMessageW(ctypes.byref(msg), 0, 0, 0, 1):
            u.TranslateMessage(ctypes.byref(msg)); u.DispatchMessageW(ctypes.byref(msg))
        time.sleep(0.01)


def find_set(timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        w = u.FindWindowW('DingPanWidget', None)
        s = u.FindWindowW('DingPanSettings', None)
        if w and not s:
            for hid in (1, 2, 3, 4, 5, 6):
                u.SendMessageW(w, 0x0312, hid, 0); pump(300)
                s = u.FindWindowW('DingPanSettings', None)
                if s:
                    return s
        if s:
            return s
        time.sleep(0.3)
    return None


def main():
    env = dict(os.environ); env['DINGPAN_HOME'] = HOME
    proc = subprocess.Popen([EXE], env=env)
    try:
        hset = find_set()
        if not hset:
            print('未找到设置窗'); return 1
        u.SendMessageW(hset, 0x0111, 8002, 0)  # 自选管理页
        pump(700)
        p = os.path.join(OUT, 'stocks_40_items.bmp')
        for _ in range(4):
            ok = grab(hset, p)
            if ok:
                break
            pump(300)
        print('截图:', p, 'ok=', ok)
        return 0 if ok else 1
    finally:
        proc.terminate()
        try: proc.wait(timeout=5)
        except Exception: proc.kill()


if __name__ == '__main__':
    sys.exit(main())
