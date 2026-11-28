"""用户真实环境探针（不带 --factory-startup，加载你装的全部扩展）：
自动复现 打开轮廓面板→帧编辑器调起，结果写到 D:/DEEPSEEK/曲线头发插件/_probe_result.txt。
用法: "D:/SOFTWEAR/blender-5.2-stock/blender.exe" --python tools/probe_user_env.py
跑完 Blender 自动退出，把结果发回对话即可。"""
import os
import sys
import time

import bpy

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
OUT = os.path.join(ROOT, '_probe_result.txt')
LOG = []


def P(tag, *a):
    line = f'{tag} ' + ' '.join(str(x) for x in a)
    LOG.append(line)
    print('USERPROBE::' + line, flush=True)


P('enabled_addons', len(bpy.context.preferences.addons))


def after(delay):
    def deco(fn):
        fn.delay = delay
        bpy.app.timers.register(fn, first_interval=delay)
        return fn
    return deco


@after(1.0)
def _make():
    r = bpy.ops.curve_hair.item_new(ptype='profile')
    prof = bpy.context.view_layer.objects.active
    P('profile_new', r, prof.name if prof else None)


@after(1.8)
def _open():
    area = next((a for a in bpy.context.screen.areas if a.type == 'VIEW_3D'), None)
    if area is None:
        P('no_view3d_area')
        _end()
        return
    region = next(r for r in area.regions if r.type == 'WINDOW')
    with bpy.context.temp_override(area=area, region=region):
        r = bpy.ops.curve_hair.profile_edit_window()
    P('panel_open', r)


@after(4.0)
def _check():
    from bl_ext.user_default.curve_hair import profile_frame as PF
    op = PF.STATE.get('op')
    P('editor_running', op is not None)
    if op is not None:
        P('editor_prof', op.prof.name)
    else:
        wm = bpy.context.window_manager
        P('area_ptr_key', bool(wm.get('hc_profile_area_ptr')))
        # 手动调一次记录行为
        try:
            from bl_ext.user_default.curve_hair import profiles as PP
            win, area = PP._find_editor_area(bpy.context)
            reg = PP._view3d_region(area)
            with bpy.context.temp_override(window=win, area=area, region=reg):
                r = bpy.ops.curve_hair.profile_frame_edit('INVOKE_DEFAULT')
            P('manual_invoke', r, 'now_running', PF.STATE.get('op') is not None)
        except Exception as e:
            P('manual_error', repr(e)[:140])
    bpy.app.timers.register(_end, first_interval=1.5)


def _end():
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write(chr(10).join(LOG))
    P('result_written', OUT)
    bpy.ops.wm.quit_blender()
