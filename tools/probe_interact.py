"""交互式事件记录探针：自动建轮廓+开面板+调起编辑器，然后【不退出】——
你在 Blender 里亲手操作 10 秒（点帧里的点、拖动、按 Esc），脚本把 modal 收到的
每个事件记录到 _probe_events.txt 后自动保存退出。

用法: "D:/SOFTWEAR/blender-5.2-stock/blender.exe" --python tools/probe_interact.py
打开后请马上到新面板里：①点一下帧里的点 ②按住拖 ③按 Esc。
"""
import os

import bpy

try:
    bpy.ops.preferences.addon_enable(module='bl_ext.user_default.curve_hair')
except Exception:
    pass

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
OUT = os.path.join(ROOT, '_probe_events.txt')
EVENTS = []
HOOKED = [False]


def _log(tag, ev):
    EVENTS.append(f'{tag} type={ev.type} val={ev.value} xy=({ev.mouse_region_x:.0f},{ev.mouse_region_y:.0f})'
                  f' win=({ev.mouse_x:.0f},{ev.mouse_y:.0f})')
    if len(EVENTS) > 400:
        EVENTS.pop(0)


def after(delay):
    def deco(fn):
        fn.delay = delay
        bpy.app.timers.register(fn, first_interval=delay)
        return fn
    return deco


@after(0.8)
def _new_profile():
    bpy.ops.curve_hair.item_new(ptype='profile')


@after(1.6)
def _open_panel():
    area = next(a for a in bpy.context.screen.areas if a.type == 'VIEW_3D')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    with bpy.context.temp_override(area=area, region=region):
        bpy.ops.curve_hair.profile_edit_window()
    print('INTERACT::面板已开, 请到新面板里: 1点帧内点 2拖动 3按Esc', flush=True)


_hook_tries = [0]


def _hook():
    try:
        from bl_ext.user_default.curve_hair import profile_frame as PF
        op = PF.STATE.get('op')
        if op is None:
            _hook_tries[0] += 1
            if _hook_tries[0] < 40:      # ~8 秒内轮询
                return 0.2
            print('INTERACT::编辑器未运行(轮询超时)!', flush=True)
            bpy.app.timers.register(_collect, first_interval=1.0)
            return None
        if getattr(op, '_hooked', False):
            return None
        orig = op.modal

        def wrapped(context, event):
            _log('ev', event)
            return orig(context, event)
        op.modal = wrapped
        op._hooked = True
        HOOKED[0] = True
        print('INTERACT::事件记录已挂上, 请操作(12秒后收)', flush=True)
        bpy.app.timers.register(_collect, first_interval=12.0)
        return None
    except Exception as e:
        print('INTERACT::挂接失败', repr(e)[:120], flush=True)
        return None


@after(3.5)
def _hook_sched():
    bpy.app.timers.register(_hook, first_interval=0.2)


def _collect():
    try:
        with open(OUT, 'w', encoding='utf-8') as f:
            f.write(chr(10).join(EVENTS) if EVENTS else '(modal 未收到任何事件)')
        print('INTERACT::已写', OUT, '共', len(EVENTS), '条', flush=True)
    finally:
        bpy.ops.wm.quit_blender()
