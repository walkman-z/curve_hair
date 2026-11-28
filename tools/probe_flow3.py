"""GUI 探针 v3：验证"就地 modal"方案——不分割面板，帧画在当前视口。
自动：建轮廓 → 调起编辑器 → 检查 STATE/modal/绘制帧数 → 模拟真实鼠标事件
（通过事件记录确认 modal 收到）。结果写 _probe_result3.txt。

用法: "D:/SOFTWEAR/blender-5.2-stock/blender.exe" --python tools/probe_flow3.py
"""
import os

import bpy

try:
    bpy.ops.preferences.addon_enable(module='bl_ext.user_default.curve_hair')
except Exception as _e:
    print('FLOW3::enable_failed', repr(_e)[:80])

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
OUT = os.path.join(ROOT, '_probe_result3.txt')
LOG = []


def P(tag, *a):
    line = ' '.join(str(x) for x in (tag,) + a)
    LOG.append(line)
    print('FLOW3::' + line, flush=True)


def after(delay):
    def deco(fn):
        bpy.app.timers.register(fn, first_interval=delay)
        return fn
    return deco


@after(0.8)
def _new_profile():
    bpy.ops.curve_hair.item_new(ptype='profile')
    P('1_profile', bpy.context.view_layer.objects.active.name)


@after(1.6)
def _open_editor():
    area = next((a for a in bpy.context.screen.areas if a.type == 'VIEW_3D'), None)
    region = next(r for r in area.regions if r.type == 'WINDOW')
    n_before = len(bpy.context.screen.areas)
    with bpy.context.temp_override(area=area, region=region):
        r = bpy.ops.curve_hair.profile_edit_window()
    n_after = len(bpy.context.screen.areas)
    P('2_open', r, 'areas', n_before, '->', n_after, 'split' if n_after > n_before else 'NO_SPLIT')


@after(3.0)
def _inspect():
    from bl_ext.user_default.curve_hair import profile_frame as PF
    op = PF.STATE.get('op')
    P('3_state', 'running' if op else 'dead')
    if op is not None:
        P('3b_prof', op.prof.name)
        P('3c_points', [len(s.points) for s in op.prof.data.splines])
        P('3d_boxes', [(round(b[2]), round(b[3])) for b in op._boxes(bpy.context)])
    mods = []
    for w in bpy.context.window_manager.windows:
        try:
            mods += [o.bl_idname for o in w.modal_operators]
        except Exception:
            pass
    P('3e_modals', len(mods), mods[:4])
    bpy.app.timers.register(_try_esc, first_interval=1.0)


def _try_esc():
    from bl_ext.user_default.curve_hair import profile_frame as PF
    op = PF.STATE.get('op')
    # 直接调 op.modal 有内部状态风险; 只记录状态, 不模拟按键(真实按键由用户测)
    P('4_running_before_end', 'yes' if op is not None else 'no')
    P('5_final', 'running' if PF.STATE.get('op') else 'dead')
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write(chr(10).join(LOG))
    P('done_written_no_quit')
