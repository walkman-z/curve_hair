"""验证 v0.24.7 入口：未打 hc_profile 标记的普通轮廓 + 倒角曲线 → 一键编辑。
用法: blender.exe --factory-startup --python tools/probe_edit_profile.py
结果写 _probe_edit.txt。"""
import os

import bpy

try:
    bpy.ops.preferences.addon_enable(module='bl_ext.user_default.curve_hair')
except Exception:
    pass

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
OUT = os.path.join(ROOT, '_probe_edit.txt')
LOG = []


def P(*a):
    line = ' '.join(str(x) for x in a)
    LOG.append(line)
    print('EDIT::' + line, flush=True)


def after(d):
    def deco(fn):
        bpy.app.timers.register(fn, first_interval=d)
        return fn
    return deco


@after(0.8)
def _setup():
    # 轮廓：普通曲线，不打 hc_profile
    pc = bpy.data.curves.new('自定义轮廓', type='CURVE')
    pc.dimensions = '2D'
    sp = pc.splines.new('POLY')
    sp.points.add(3)
    for i, (x, y) in enumerate([(0.5, 0), (0, 0.2), (-0.5, 0), (0, -0.2)]):
        sp.points[i].co = (x, y, 0, 1)
    sp.use_cyclic_u = True
    prof = bpy.data.objects.new('自定义轮廓', pc)
    bpy.context.scene.collection.objects.link(prof)
    # 头发曲线：倒角物体
    hc = bpy.data.curves.new('头发', type='CURVE')
    hs = hc.splines.new('POLY')
    hs.points.add(1)
    hs.points[0].co = (0, 0, 0, 1)
    hs.points[1].co = (0, 1, 0, 1)
    hair = bpy.data.objects.new('头发', hc)
    bpy.context.scene.collection.objects.link(hair)
    hc.bevel_mode = 'OBJECT'
    hc.bevel_object = prof
    bpy.context.view_layer.objects.active = hair
    hair.select_set(True)
    P('setup', prof.name, 'profile_has_tag=', bool(prof.get('hc_profile')))


@after(1.6)
def _run():
    area = next((a for a in bpy.context.screen.areas if a.type == 'VIEW_3D'), None)
    region = next(r for r in area.regions if r.type == 'WINDOW')
    with bpy.context.temp_override(area=area, region=region):
        try:
            r = bpy.ops.curve_hair.edit_curve_profile(profile='自定义轮廓')
            P('invoke', r)
        except Exception as e:
            P('invoke_err', repr(e)[:120])


@after(3.2)
def _check():
    from bl_ext.user_default.curve_hair import profile_frame as PF
    op = PF.STATE.get('op')
    P('state', 'running' if op else 'dead')
    if op is not None:
        P('editing', op.prof.name, 'pts', [len(s.points) for s in op.prof.data.splines])
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write(chr(10).join(LOG))
    P('done')
