# -*- coding: utf-8 -*-
"""端到端验证：真实 exe + 隔离配置（40 只自选股）→ 打开设置窗 → 检查滚动条。

用 DINGPAN_HOME 指向临时目录，绝不碰用户真实配置。
"""
import ctypes, os, subprocess, sys, time
from ctypes import wintypes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src'))
from dingpan import win32 as w32  # noqa: E402

u = w32.user32
EXE = os.path.join(ROOT, 'dist', 'dingpan.exe')
HOME = r'C:\Users\Administrator\AppData\Local\Temp\dingpan_scroll_test'

LB_GETCOUNT, LB_GETTOPINDEX = 0x18B, 0x18E
WM_VSCROLL = 0x115
SB_BOTTOM, SB_TOP = 7, 6
WS_VSCROLL = 0x200000
WM_COMMAND, BM_CLICK = 0x111, 0xF5


def find_windows(timeout=25):
    widget = settings = None
    end = time.time() + timeout
    while time.time() < end:
        widget = u.FindWindowW('DingPanWidget', None)
        if widget:
            settings = u.FindWindowW('DingPanSettings', None)
            if settings:
                return widget, settings
        time.sleep(0.3)
    return widget, settings


def pump(ms):
    end = time.time() + ms / 1000
    msg = wintypes.MSG()
    while time.time() < end:
        while u.PeekMessageW(ctypes.byref(msg), 0, 0, 0, 1):
            u.TranslateMessage(ctypes.byref(msg))
            u.DispatchMessageW(ctypes.byref(msg))
        time.sleep(0.01)


def enum_children(hwnd, cls=None):
    out = []
    u.FindWindowExW.restype = wintypes.HWND
    u.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND,
                                wintypes.LPCWSTR, wintypes.LPCWSTR]
    child = None
    while True:
        child = u.FindWindowExW(hwnd, child, cls, None)
        if not child:
            break
        out.append(child)
    return out


def main():
    env = dict(os.environ)
    env['DINGPAN_HOME'] = HOME
    proc = subprocess.Popen([EXE], env=env)
    try:
        widget, hset = find_windows()
        print('widget=%s settings=%s' % (widget, hset))
        if not widget:
            print('未找到悬浮窗')
            return 1
        if not hset:
            for hid in (1, 2, 3, 4, 5, 6):
                u.SendMessageW(widget, 0x0312, hid, 0)  # WM_HOTKEY
                pump(400)
                hset = u.FindWindowW('DingPanSettings', None)
                if hset:
                    print('hotkey id=%d 打开设置窗' % hid)
                    break
        print('打开后 settings=%s' % hset)
        if not hset:
            print('未找到设置窗')
            return 1
        # 打开「自选管理」页（pid=2），WM_COMMAND(8000+2)
        u.SendMessageW(hset, WM_COMMAND, 8002, 0)
        pump(600)
        lbs = enum_children(hset, 'LISTBOX')
        print('LISTBOX 子控件:', [(hex(h), hex(u.GetWindowLongW(h, w32.GWL_STYLE)))
                                  for h in lbs])
        # 第二个 LISTBOX 是自选列表（第一个是分组）
        if len(lbs) < 2:
            print('列表不足')
            return 1
        lb = lbs[1]
        style = u.GetWindowLongW(lb, w32.GWL_STYLE)
        cnt = u.SendMessageW(lb, LB_GETCOUNT, 0, 0)
        rc = wintypes.RECT(); u.GetClientRect(lb, ctypes.byref(rc))
        print('自选列表 style=%s count=%s client=%sx%s' %
              (hex(style), cnt, rc.right, rc.bottom))
        print('  WS_VSCROLL:', bool(style & WS_VSCROLL))
        u.SendMessageW(lb, WM_VSCROLL, SB_TOP, 0)
        pump(200)
        t0 = u.SendMessageW(lb, LB_GETTOPINDEX, 0, 0)
        u.SendMessageW(lb, WM_VSCROLL, SB_BOTTOM, 0)
        pump(300)
        t1 = u.SendMessageW(lb, LB_GETTOPINDEX, 0, 0)
        print('  滚动: top %s -> %s' % (t0, t1))
        ok = bool(style & WS_VSCROLL) and t1 > t0 and cnt >= 40
        print('自选列表:', 'PASS' if ok else 'FAIL')

        # 切到「显示字段」页（pid=3），验证字段列表同样可滚动
        u.SendMessageW(hset, WM_COMMAND, 8003, 0)
        pump(500)
        lbs2 = enum_children(hset, 'LISTBOX')
        # 切页后其它页控件被隐藏（客户区宽=0），当前页的字段列表宽>0
        def cw(h):
            rc = wintypes.RECT(); u.GetClientRect(h, ctypes.byref(rc)); return rc.right
        visible_lbs = [h for h in lbs2 if cw(h) > 0] if lbs2 else []
        field_lb = visible_lbs[-1] if visible_lbs else None
        fields_count = u.SendMessageW(field_lb, LB_GETCOUNT, 0, 0)
        # 样式位读取有坑（隐藏控件/未声明 restype），改用功能性验证：
        # 塞 40 项进去，看能否真的滚动（这才是用户关心的「显示不全」）
        LB_RESETCONTENT, LB_ADDSTRING = 0x184, 0x180
        u.SendMessageW(field_lb, LB_RESETCONTENT, 0, 0)
        for i in range(40):
            buf = ctypes.c_wchar_p('field %02d' % i)
            u.SendMessageW(field_lb, LB_ADDSTRING, 0, ctypes.cast(buf, ctypes.c_void_p).value)
        u.SendMessageW(field_lb, WM_VSCROLL, SB_TOP, 0)
        pump(200)
        ft0 = u.SendMessageW(field_lb, LB_GETTOPINDEX, 0, 0)
        u.SendMessageW(field_lb, WM_VSCROLL, SB_BOTTOM, 0)
        pump(300)
        ft1 = u.SendMessageW(field_lb, LB_GETTOPINDEX, 0, 0)
        print('  字段列表塞 40 项后滚动: top %s -> %s' % (ft0, ft1))
        ok2 = ft1 > ft0
        print('字段列表:', 'PASS' if ok2 else 'FAIL')
        ok = ok and ok2
        print('总结果:', 'PASS' if ok else 'FAIL')
        return 0 if ok else 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            proc.kill()


if __name__ == '__main__':
    sys.exit(main())
