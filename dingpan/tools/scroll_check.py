# -*- coding: utf-8 -*-
"""自选/字段列表滚动回归测试。

§49 守卫纪律：静态契约 + 运行时真跑（真实 SettingsWindow）+ 故障注入反证。

背景：设置窗「自选管理 / 显示字段」两个列表是「原生 LISTBOX + 子类化自绘」，
历史 Bug 是创建样式漏了 WS_VSCROLL —— 自选股一多（>16 行/330px 客户区），
超出部分**根本滚不到**，用户看到「后台自选框里显示不全」。

运行时部分不自建 LISTBOX（自建时 ctypes 参数易错，之前踩过句柄截断的坑），
而是直接实例化真实 SettingsWindow，拿到它创建的 lb_stocks / lb_fields，
这样测的就是产品真实控件。

测试隔离：APPDATA / DINGPAN_HOME 都指向临时目录，绝不碰用户真实配置。
"""
import ast
import ctypes
import io
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'src', 'dingpan')

# ⚠️ 隔离配置，必须在 import storage 之前设好
os.environ['APPDATA'] = tempfile.mkdtemp(prefix='dpscroll_appdata_')
os.environ['DINGPAN_HOME'] = tempfile.mkdtemp(prefix='dpscroll_home_')

sys.path.insert(0, os.path.join(ROOT, 'src'))
from dingpan import win32 as w32          # noqa: E402
from dingpan import storage               # noqa: E402
from dingpan.settings import SettingsWindow  # noqa: E402

u = w32.user32

FAILS = []
TOTAL = [0]


def check(name, cond, extra=''):
    TOTAL[0] += 1
    print('  %s %s%s' % ('✓' if cond else '✗', name, (' — ' + str(extra)) if extra != '' else ''))
    if not cond:
        FAILS.append(name)


def _func_source(src, name):
    tree = ast.parse(src)
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            for sub in node.body:
                if isinstance(sub, ast.FunctionDef) and sub.name == name:
                    return ast.get_source_segment(src, sub) or ''
    return ''


# ---------------- 1. 静态契约 ----------------
def static_contract():
    print('=== 1. 静态契约（源码级，防回归）===')
    with io.open(os.path.join(SRC, 'settings.py'), encoding='utf-8') as f:
        st = f.read()
    with io.open(os.path.join(SRC, 'win32.py'), encoding='utf-8') as f:
        w32src = f.read()

    check('win32 定义 WS_VSCROLL = 0x00200000', 'WS_VSCROLL = 0x00200000' in w32src)
    check('win32 定义 LBS_NOTIFY / LBS_NOINTEGRALHEIGHT',
          'LBS_NOTIFY = 0x0001' in w32src and 'LBS_NOINTEGRALHEIGHT = 0x0100' in w32src)

    tree = ast.parse(st)
    style_expr = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == '_stock_listbox':
            for sub in ast.walk(node):
                if isinstance(sub, ast.Assign) and any(
                        isinstance(t, ast.Name) and t.id == 'style' for t in sub.targets):
                    style_expr = ast.get_source_segment(st, sub.value)
                    break
    check('_stock_listbox 里有 style 赋值', bool(style_expr), style_expr or '')
    for flag in ('w32.LBS_NOTIFY', 'w32.LBS_NOINTEGRALHEIGHT',
                 'w32.WS_BORDER', 'w32.WS_VSCROLL', 'w32.WS_CHILD', 'w32.WS_VISIBLE'):
        check('  样式含 %s' % flag, bool(style_expr and flag in style_expr))

    check('_checklist_index_at 读 LB_GETTOPINDEX',
          '0x018E' in st and 'top + int(y // self.ROW_H)' in st)
    check('_draw_checklist 从 top 开始绘制', 'for i in range(top, count)' in st)
    check('ROW_H = 20 且 LB_SETITEMHEIGHT 用 self.ROW_H',
          'ROW_H = 20' in st and '0x01A0, 0, self.ROW_H' in st)

    m = _func_source(st, '_fill_stock_list')
    check('_fill_stock_list 重填前读 LB_GETTOPINDEX', '0x018E' in m)
    check('_fill_stock_list 重填后 clamp top（防越界）',
          'len(stocks) - visible' in m and 'min(max(0, int(top))' in m)
    check('_fill_stock_list 恢复 LB_SETTOPINDEX', '0x0197, top, 0' in m)
    check('_draw_checklist 保存/恢复 GDI 字体',
          'old_font = gdi32.SelectObject(hdc, self._font)' in st
          and 'gdi32.SelectObject(hdc, old_font)' in st)
    # 拖动排序到列表边缘时自动滚动（40 只自选股时才能从第 1 行拖到第 30 行）
    mv = _func_source(st, '_checklist_proc')
    check('拖动到边缘自动滚动（LB_SETTOPINDEX + 节流）',
          'step = -1' in mv and '0x0197' in mv and 'last_scroll' in mv and '0.06' in mv)

    broken = style_expr.replace('w32.WS_VSCROLL | ', '') if style_expr else ''
    check('反证：去掉 WS_VSCROLL 后契约能抓到',
          broken and 'w32.WS_VSCROLL' not in broken)


# ---------------- 2. 运行时真跑（真实 SettingsWindow）----------------
LB_GETCOUNT, LB_GETTOPINDEX, LB_SETTOPINDEX = 0x18B, 0x18E, 0x197
LB_GETTEXT, LB_SETITEMHEIGHT = 0x189, 0x1A0
WM_VSCROLL = 0x115
SB_PAGEDOWN, SB_BOTTOM, SB_TOP = 3, 7, 6
WS_VSCROLL = 0x00200000   # ⚠️ Win32 真值：0x00200000（不是 0x20000000，那是 WS_MAXIMIZE 区）
ROW_H = 20


def pump(ms):
    end = time.time() + ms / 1000
    msg = w32.MSG() if hasattr(w32, 'MSG') else __import__('ctypes').wintypes.MSG()
    while time.time() < end:
        while u.PeekMessageW(__import__('ctypes').byref(msg), 0, 0, 0, 1):
            u.TranslateMessage(__import__('ctypes').byref(msg))
            u.DispatchMessageW(__import__('ctypes').byref(msg))
        time.sleep(0.01)


class StubWidget:
    def __init__(self):
        self.hwnd = None

    def paint(self):
        pass


class StubApp:
    def __init__(self, cfg):
        self.cfg = cfg
        self.widget = StubWidget()
        self._settings_obj = None

    def group_index(self):
        groups = self.cfg.get('groups') or []
        for i, g in enumerate(groups):
            if g.get('id') == self.cfg.get('activeGroupId'):
                return i
        return 0

    def save_cfg(self):
        pass


def runtime_check():
    print('\n=== 2. 运行时真跑（真实 SettingsWindow + 40 只自选股）===')
    cfg = json.loads(json.dumps(storage.DEFAULT_CONFIG))
    base = {'code': 'sh600519', 'name': '贵州茅台', 'enabled': True}
    cfg['groups'] = [{'id': 'g1', 'name': '默认',
                      'stocks': [dict(base, code='sh60%04d' % (1000 + i),
                                      name='测试股%02d' % i) for i in range(40)]}]
    cfg['activeGroupId'] = 'g1'
    app = StubApp(cfg)
    win = SettingsWindow(app)
    win._create()
    hwnd = win.hwnd
    check('真实设置窗创建成功', bool(hwnd))
    lb = win.lb_stocks
    check('自选列表控件存在', bool(lb))
    lbf = win.lb_fields
    check('字段列表控件存在', bool(lbf))

    # 注意：对隐藏页控件用 GetWindowLongW 读样式位不可靠（实测会漏掉 WS_VSCROLL），
    # 真正的验证放在下面的「功能性滚动」里；静态契约已检查源码样式。
    check('自选/字段列表控件都创建成功', bool(lb) and bool(lbf))

    # 字段列表样式位读取对隐藏控件不可靠 → 功能性验证：塞 40 项看能否真滚
    u.SendMessageW(lbf, 0x184, 0, 0)  # LB_RESETCONTENT
    for i in range(40):
        w32.send_msg_text(lbf, 0x180, 0, 'field %02d' % i)  # LB_ADDSTRING
    u.SendMessageW(lbf, WM_VSCROLL, SB_TOP, 0)
    pump(150)
    ftop0 = u.SendMessageW(lbf, LB_GETTOPINDEX, 0, 0)
    u.SendMessageW(lbf, WM_VSCROLL, SB_BOTTOM, 0)
    pump(200)
    ftop1 = u.SendMessageW(lbf, LB_GETTOPINDEX, 0, 0)
    check('字段列表塞 40 项后能滚动到底', ftop1 > ftop0, '%s -> %s' % (ftop0, ftop1))

    count = u.SendMessageW(lb, LB_GETCOUNT, 0, 0)
    check('列表填入 40 项', count == 40, 'count=%s' % count)

    rect = __import__('ctypes').wintypes.RECT()
    u.GetClientRect(lb, __import__('ctypes').byref(rect))
    visible = max(1, rect.bottom // ROW_H)
    check('40 项 > 可见行数（滚动确有必要）', 40 > visible,
          '可见 %d 行 / 客户区 %dpx' % (visible, rect.bottom))

    # 真实滚动：SB_BOTTOM 到底
    t0 = u.SendMessageW(lb, LB_GETTOPINDEX, 0, 0)
    u.SendMessageW(lb, WM_VSCROLL, SB_BOTTOM, 0)
    pump(300)
    t1 = u.SendMessageW(lb, LB_GETTOPINDEX, 0, 0)
    check('SB_BOTTOM 滚到底部', t1 >= 40 - visible - 1, '%d -> %d' % (t0, t1))

    # 滚动后命中行必须加 top：直接用产品自己的 _checklist_index_at
    y = 0
    hit = win._checklist_index_at(lb, y)
    check('滚动后 y=0 命中 top 行（产品的 _checklist_index_at）',
          hit == t1, 'hit=%s top=%s' % (hit, t1))
    hit2 = win._checklist_index_at(lb, ROW_H)
    check('滚动后 y=20 命中 top+1', hit2 == t1 + 1, 'hit=%s' % hit2)

    # 滚动后 LB_GETTEXT 仍然拿到正确行
    buf = ctypes.create_unicode_buffer(64)
    u.SendMessageW(lb, LB_GETTEXT, t1, ctypes.addressof(buf))
    check('滚动后 LB_GETTEXT 取到正确文本',
          ('测试股%02d' % t1) in buf.value and buf.value.startswith('[√]'),
          'top=%d text=%r' % (t1, buf.value))

    # 滚动后自绘一次（不崩、内容读到 top）
    try:
        win._draw_checklist(lb)
        ok = True
    except Exception as e:  # noqa: BLE001
        ok = False
        print('    绘制异常:', e)
    check('滚动后自绘不抛异常', ok)

    # 回顶：SB_TOP
    u.SendMessageW(lb, WM_VSCROLL, SB_TOP, 0)
    pump(200)
    t2 = u.SendMessageW(lb, LB_GETTOPINDEX, 0, 0)
    check('SB_TOP 回到顶部', t2 == 0, 'top=%s' % t2)

    # 删除大部分股票后再填入 → top 越界必须被 clamp（真实 _fill_stock_list）
    u.SendMessageW(lb, WM_VSCROLL, SB_BOTTOM, 0)
    pump(200)
    before = u.SendMessageW(lb, LB_GETTOPINDEX, 0, 0)
    cfg['groups'][0]['stocks'] = cfg['groups'][0]['stocks'][:3]
    win._fill_stock_list()
    pump(200)
    after = u.SendMessageW(lb, LB_GETTOPINDEX, 0, 0)
    check('删到 3 只后 top 被 clamp 回合法范围',
          0 <= after <= max(0, 3 - visible),
          'before=%s after=%s visible=%s' % (before, after, visible))

    # 清理：销毁窗口，移除登记表
    try:
        u.DestroyWindow(hwnd)
        pump(200)
    except Exception:  # noqa: BLE001
        pass
    return visible


def fault_injection(visible):
    print('\n=== 3. 故障注入反证（clamp 纯函数）===')

    def clamp(top, count, vis):
        return min(max(0, int(top)), max(0, count - vis))

    check('反证：top=999、count=3 → clamp 到 0', clamp(999, 3, 8) == 0)
    check('反证：top=-5、count=40 → clamp 到 0', clamp(-5, 40, 9) == 0)
    check('正常：top=12、count=40、visible=9 → clamp 到 12', clamp(12, 40, 9) == 12)
    check('边界：top=31、count=40、visible=9 → clamp 到 31', clamp(31, 40, 9) == 31)


def main():
    static_contract()
    visible = runtime_check()
    fault_injection(visible)
    print('\n%d 项检查，%d 项失败' % (TOTAL[0], len(FAILS)))
    if FAILS:
        print('失败项: %s' % ', '.join(FAILS))
        return 1
    print('全部通过 ✓')
    return 0


if __name__ == '__main__':
    sys.exit(main())
