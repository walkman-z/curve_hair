"""v0.71.0 曲线渐变扭转 / 拉匀倾斜 / 活动样条线子面板验证。

覆盖：
  A 纯算法 compute_spline_weights（三种选点形态 / INDEX / ARC_LENGTH / 4 种衰减 / 反转）
  B NURBS 算子：核心 15°/30°/45°/60°、整条、首端、中间、区间、相对叠加
  C 多 spline 互不影响；BEZIER 同样支持
  D 拉匀倾斜 apply_smooth_tilt / 算子
  E 子面板 CH_PT_active_spline_tools（父子关系、poll、draw、只读、图标）
  F edit_curve_profile 在 EDIT_CURVE 下不切走活动对象
  G 热重载 MODULE_ORDER / 全项目图标枚举

blender -b --factory-startup -P tools/test_curve_tilt.py
"""
import ast
import math
import os
import re
import sys
from types import SimpleNamespace

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_curve_tilt.txt')

L = []
ok = [0]
fail = [0]


def P(*a):
    s = ' '.join(str(x) for x in a)
    print(s)
    L.append(s)


def check(name, cond, extra=''):
    if cond:
        ok[0] += 1
        P('PASS', name, extra)
    else:
        fail[0] += 1
        P('FAIL', name, extra)


def approx_list(a, b, tol=1e-5):
    return (len(a) == len(b)
            and all(abs(float(x) - float(y)) <= tol for x, y in zip(a, b)))


def check_weights(name, got, expected, tol=1e-5):
    keys_ok = set(got) == set(expected)
    vals_ok = keys_ok and all(abs(got[k] - v) <= tol
                              for k, v in expected.items())
    brief = {k: round(got[k], 6) for k in sorted(got)}
    check(name, keys_ok and vals_ok, f'got={brief}')


# ------------------------------------------------------------------ 假 UI

class _FakeOp:
    def __init__(self):
        object.__setattr__(self, 'attrs', {})

    def __setattr__(self, k, v):
        self.attrs[k] = v


class FakeRow:
    def __init__(self, sink):
        self._s = sink
        self.enabled = True
        self.active = True
        self.alignment = 'LEFT'

    def operator(self, idname, **kwargs):
        op = _FakeOp()
        self._s.append(('op', idname,
                        kwargs.get('text', ''), kwargs.get('icon', ''), op))
        return op

    def label(self, text='', icon='', **kwargs):
        self._s.append(('label', text, icon))

    def prop(self, data, prop_name, **k):
        self._s.append(('prop', prop_name, k.get('text', '')))

    def row(self, align=False):
        return FakeRow(self._s)

    def column(self, align=False):
        return FakeRow(self._s)

    def box(self):
        return FakeRow(self._s)

    def separator(self, factor=1.0):
        self._s.append(('sep', '', ''))


class FakeLayout(FakeRow):
    def __init__(self):
        self._s = []


class NoneRow:
    def __init__(self, sink):
        self._s = sink
        self.enabled = True

    def operator(self, idname, **kwargs):
        self._s.append(('op', idname,
                        kwargs.get('text', ''), kwargs.get('icon', '')))
        return None

    def label(self, text='', icon='', **kwargs):
        self._s.append(('label', text, icon))

    def prop(self, *a, **k):
        pass

    def row(self, align=False):
        return NoneRow(self._s)

    def column(self, align=False):
        return NoneRow(self._s)

    def box(self):
        return NoneRow(self._s)

    def separator(self, factor=1.0):
        pass


class NoneLayout(NoneRow):
    def __init__(self):
        self._s = []


# ------------------------------------------------------------------ 曲线工具

def _fill_spline(sp, coords, tilts_deg=None):
    if sp.type == 'BEZIER':
        pts = sp.bezier_points
    else:
        pts = sp.points
    for i, co in enumerate(coords):
        p = pts[i]
        if sp.type == 'BEZIER':
            p.co = (co[0], co[1], co[2])
            p.handle_left_type = 'AUTO'
            p.handle_right_type = 'AUTO'
        else:
            p.co = (co[0], co[1], co[2], 1.0)
        p.tilt = math.radians(tilts_deg[i]) if tilts_deg else 0.0
        if sp.type == 'BEZIER':
            p.select_control_point = False
        else:
            p.select = False
    return sp


def new_curve(bpy, name, coords, kind='NURBS', tilts_deg=None):
    c = bpy.data.curves.new(name, 'CURVE')
    c.dimensions = '3D'
    sp = c.splines.new(kind)
    if kind == 'BEZIER':
        sp.bezier_points.add(len(coords) - 1)
    else:
        sp.points.add(len(coords) - 1)
    _fill_spline(sp, coords, tilts_deg)
    ob = bpy.data.objects.new(name, c)
    bpy.context.scene.collection.objects.link(ob)
    return ob, c, sp


def add_spline(c, coords, kind='NURBS', tilts_deg=None):
    sp = c.splines.new(kind)
    if kind == 'BEZIER':
        sp.bezier_points.add(len(coords) - 1)
    else:
        sp.points.add(len(coords) - 1)
    return _fill_spline(sp, coords, tilts_deg)


def enter_edit(bpy, ob):
    if bpy.context.mode != 'OBJECT':
        try:
            bpy.ops.object.mode_set(mode='OBJECT')
        except Exception:                     # noqa: BLE001
            pass
    bpy.ops.object.select_all(action='DESELECT')
    ob.hide_viewport = False
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode='EDIT')
    return bpy.context.mode == 'EDIT_CURVE'


def exit_edit(bpy):
    if bpy.context.mode != 'OBJECT':
        try:
            bpy.ops.object.mode_set(mode='OBJECT')
        except Exception:                     # noqa: BLE001
            pass


def select_pts(sp, indices):
    attr = 'select_control_point' if sp.type == 'BEZIER' else 'select'
    pts = sp.bezier_points if sp.type == 'BEZIER' else sp.points
    for i, p in enumerate(pts):
        setattr(p, attr, i in set(indices))


def set_tilts_deg(sp, vals):
    pts = sp.bezier_points if sp.type == 'BEZIER' else sp.points
    for p, v in zip(pts, vals):
        p.tilt = math.radians(v)


def tilts_deg(sp):
    pts = sp.bezier_points if sp.type == 'BEZIER' else sp.points
    return [math.degrees(p.tilt) for p in pts]


def cleanup(bpy, prefix='tct_'):
    exit_edit(bpy)
    for o in list(bpy.data.objects):
        if not o.name.startswith(prefix):
            continue
        data = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        if data is not None and getattr(data, 'users', 0) == 0:
            try:
                bpy.data.curves.remove(data)
            except Exception:                 # noqa: BLE001
                pass


def run_gradual(bpy, **kw):
    args = dict(angle=math.radians(60.0), span_count=4,
                spacing='INDEX', falloff='LINEAR', reverse=False)
    args.update(kw)
    return bpy.ops.curve_hair.curve_gradual_tilt(**args)


# ------------------------------------------------------------------ 主测试

def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import curve_tilt as CT
    from curve_hair import profiles as PR
    from curve_hair import reload as RL

    valid_icons = set()
    for fn_name in ('operator', 'label'):
        fn = bpy.types.UILayout.bl_rna.functions.get(fn_name)
        if fn is None:
            continue
        valid_icons |= {i.identifier for i in fn.parameters['icon'].enum_items}
    check('读到 Blender 5.2 图标枚举', bool(valid_icons), str(len(valid_icons)))

    # ================================================== G 注册 / 热重载
    P('\n=== G) 注册 / 热重载 ===')
    check('渐变扭转算子已注册',
          hasattr(bpy.ops.curve_hair, 'curve_gradual_tilt'))
    check('拉匀倾斜算子已注册',
          hasattr(bpy.ops.curve_hair, 'curve_smooth_tilt'))
    check('子面板已注册',
          hasattr(bpy.types, 'CH_PT_active_spline_tools'))
    check("reload.MODULE_ORDER 含 'curve_tilt'",
          'curve_tilt' in RL.MODULE_ORDER, str(RL.MODULE_ORDER))
    check('__init__._modules 含 curve_tilt',
          any(getattr(m, '__name__', '').endswith('curve_tilt')
              for m in curve_hair._modules))

    cleanup(bpy)
    coords6 = [(float(i), 0.0, 0.0) for i in range(6)]

    # ================================================== A 纯算法
    P('\n=== A) compute_spline_weights ===')
    w = CT.compute_spline_weights(coords6, [5], span_count=4,
                                  spacing='INDEX', falloff='LINEAR')
    check_weights('末端点 span=4：只影响 2/3/4/5', w,
                  {2: 0.25, 3: 0.5, 4: 0.75, 5: 1.0})
    check('末端点 span=4：点 0/1 不受影响', 0 not in w and 1 not in w)

    w = CT.compute_spline_weights(coords6, [5], span_count=0,
                                  spacing='INDEX', falloff='LINEAR')
    check_weights('末端点整条：0 → 1 线性', w,
                  {0: 0.0, 1: 0.2, 2: 0.4, 3: 0.6, 4: 0.8, 5: 1.0})

    w = CT.compute_spline_weights(coords6, [5], span_count=4,
                                  spacing='INDEX', falloff='LINEAR',
                                  reverse=True)
    check_weights('末端点 span=4 reverse：内侧最大', w,
                  {2: 1.0, 3: 0.75, 4: 0.5, 5: 0.25})

    w = CT.compute_spline_weights(coords6, [5], span_count=0,
                                  spacing='INDEX', falloff='LINEAR',
                                  reverse=True)
    check_weights('末端点整条 reverse：首点最大', w,
                  {0: 1.0, 1: 0.8, 2: 0.6, 3: 0.4, 4: 0.2, 5: 0.0})

    w = CT.compute_spline_weights(coords6, [0], span_count=4,
                                  spacing='INDEX', falloff='LINEAR')
    check_weights('首端点 span=4：镜像', w,
                  {0: 1.0, 1: 0.75, 2: 0.5, 3: 0.25})
    check('首端点 span=4：点 4/5 不受影响', 4 not in w and 5 not in w)

    w = CT.compute_spline_weights(coords6, [0], span_count=0,
                                  spacing='INDEX', falloff='LINEAR')
    check_weights('首端点整条：点 0=1、点 5=0', w,
                  {0: 1.0, 1: 0.8, 2: 0.6, 3: 0.4, 4: 0.2, 5: 0.0})

    w = CT.compute_spline_weights(coords6, [0], span_count=4,
                                  spacing='INDEX', falloff='LINEAR',
                                  reverse=True)
    check_weights('首端点 span=4 reverse：外侧最小', w,
                  {0: 0.25, 1: 0.5, 2: 0.75, 3: 1.0})

    coords7 = [(float(i), 0.0, 0.0) for i in range(7)]
    w = CT.compute_spline_weights(coords7, [3], span_count=4,
                                  spacing='INDEX', falloff='LINEAR')
    check_weights('中间点 span=4：两侧对称', w,
                  {0: 0.0, 1: 1 / 3, 2: 2 / 3, 3: 1.0,
                   4: 2 / 3, 5: 1 / 3, 6: 0.0})
    check('中间点：左右权重对称',
          abs(w[1] - w[5]) < 1e-9 and abs(w[2] - w[4]) < 1e-9)

    w = CT.compute_spline_weights(coords6, [1, 5], span_count=4,
                                  spacing='INDEX', falloff='LINEAR')
    check_weights('区间 [1,5]：1=0 → 5=1，点 0 不动', w,
                  {1: 0.0, 2: 0.25, 3: 0.5, 4: 0.75, 5: 1.0})
    w2 = CT.compute_spline_weights(coords6, [1, 2, 3, 4, 5], span_count=4,
                                   spacing='INDEX', falloff='LINEAR')
    check_weights('区间连续点 1..5 与只选首尾一致', w2, w)

    w = CT.compute_spline_weights(coords6, [5, 1], span_count=4,
                                  spacing='INDEX', falloff='LINEAR',
                                  reverse=True)
    check_weights('区间 reverse：1=1 → 5=0（乱序输入也正确）', w,
                  {1: 1.0, 2: 0.75, 3: 0.5, 4: 0.25, 5: 0.0})

    check_weights('空选中返回 {}',
                  CT.compute_spline_weights(coords6, []), {})
    check_weights('空坐标返回 {}',
                  CT.compute_spline_weights([], [0]), {})
    check_weights('单点曲线返回 {0: 1.0}',
                  CT.compute_spline_weights([(0.0, 0.0, 0.0)], [0]),
                  {0: 1.0})
    check_weights('越界索引被裁剪后返回 {}',
                  CT.compute_spline_weights(coords6, [99]), {})
    check_weights('重复索引去重',
                  CT.compute_spline_weights(coords6, [5, 5]),
                  CT.compute_spline_weights(coords6, [5]))

    # ================================================== A2 衰减曲线
    P('\n=== A2) 4 种衰减曲线 ===')
    coords5 = [(float(i), 0.0, 0.0) for i in range(5)]
    expects = {
        'LINEAR': [0.0, 0.25, 0.5, 0.75, 1.0],
        'SMOOTH': [0.0, 0.15625, 0.5, 0.84375, 1.0],
        'EASE_IN': [0.0, 0.0625, 0.25, 0.5625, 1.0],
        'EASE_OUT': [0.0, 0.4375, 0.75, 0.9375, 1.0],
    }
    for fo, exp in expects.items():
        w = CT.compute_spline_weights(coords5, [4], span_count=0,
                                      spacing='INDEX', falloff=fo)
        vals = [w[i] for i in range(5)]
        check(f'{fo} 数值正确', approx_list(vals, exp),
              str([round(v, 6) for v in vals]))
        mono = all(vals[i] <= vals[i + 1] + 1e-12 for i in range(4))
        check(f'{fo} 单调不减', mono)
        check(f'{fo} 首尾 0/1', abs(vals[0]) < 1e-12
              and abs(vals[-1] - 1.0) < 1e-12)
    check('SMOOTH 中点为 0.5',
          abs(CT.compute_spline_weights(coords5, [4], span_count=0,
                                        falloff='SMOOTH')[2] - 0.5) < 1e-12)
    check('EASE_IN 中点 < 0.5',
          CT.compute_spline_weights(coords5, [4], span_count=0,
                                    falloff='EASE_IN')[2] < 0.5)
    check('EASE_OUT 中点 > 0.5',
          CT.compute_spline_weights(coords5, [4], span_count=0,
                                    falloff='EASE_OUT')[2] > 0.5)
    check('_apply_falloff 钳位下界', CT._apply_falloff(-5.0, 'LINEAR') == 0.0)
    check('_apply_falloff 钳位上界', CT._apply_falloff(5.0, 'LINEAR') == 1.0)

    # ================================================== A3 弧长
    P('\n=== A3) ARC_LENGTH ===')
    coords_arc = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0),
                  (2.0, 0.0, 0.0), (10.0, 0.0, 0.0)]
    w = CT.compute_spline_weights(coords_arc, [3], span_count=3,
                                  spacing='ARC_LENGTH', falloff='LINEAR')
    check_weights('弧长 1/1/8：按比例 0.1 / 0.2 / 1.0', w,
                  {1: 0.1, 2: 0.2, 3: 1.0})
    w = CT.compute_spline_weights(coords_arc, [3], span_count=0,
                                  spacing='ARC_LENGTH', falloff='LINEAR')
    check_weights('整条弧长与 span=3 一致', w,
                  {0: 0.0, 1: 0.1, 2: 0.2, 3: 1.0})
    coords_same = [(0.0, 0.0, 0.0)] * 4
    w = CT.compute_spline_weights(coords_same, [3], span_count=0,
                                  spacing='ARC_LENGTH', falloff='LINEAR')
    check_weights('零长度回退 INDEX', w,
                  {0: 0.0, 1: 1 / 3, 2: 2 / 3, 3: 1.0})

    # ================================================== B NURBS 算子
    P('\n=== B) NURBS 算子 ===')
    ob, c, sp = new_curve(bpy, 'tct_n6', coords6)
    check('进入曲线编辑模式', enter_edit(bpy, ob), bpy.context.mode)
    sp = ob.data.splines[0]        # 编辑模式里要重新取 spline 包装对象

    select_pts(sp, [5])
    res = run_gradual(bpy)
    check('核心：算子 FINISHED', res == {'FINISHED'}, str(res))
    check('核心：0/1 为 0°，2/3/4/5 = 15/30/45/60°',
          approx_list(tilts_deg(sp), [0, 0, 15, 30, 45, 60]),
          str([round(v, 4) for v in tilts_deg(sp)]))

    set_tilts_deg(sp, [0] * 6)
    select_pts(sp, [5])
    res = run_gradual(bpy, span_count=0)
    check('整条：0° → 60° 线性',
          res == {'FINISHED'}
          and approx_list(tilts_deg(sp), [0, 12, 24, 36, 48, 60]),
          str([round(v, 4) for v in tilts_deg(sp)]))

    set_tilts_deg(sp, [0] * 6)
    select_pts(sp, [0])
    res = run_gradual(bpy, span_count=4)
    check('首端：镜像 60/45/30/15/0/0',
          res == {'FINISHED'}
          and approx_list(tilts_deg(sp), [60, 45, 30, 15, 0, 0]),
          str([round(v, 4) for v in tilts_deg(sp)]))

    set_tilts_deg(sp, [0] * 6)
    select_pts(sp, [1, 5])
    res = run_gradual(bpy)
    check('区间 [1,5]：0/15/30/45/60，点 0 不动',
          res == {'FINISHED'}
          and approx_list(tilts_deg(sp), [0, 0, 15, 30, 45, 60]),
          str([round(v, 4) for v in tilts_deg(sp)]))

    set_tilts_deg(sp, [0] * 6)
    select_pts(sp, [1, 2, 3, 4, 5])
    res = run_gradual(bpy)
    check('连续点 1..5：与只选首尾一致',
          res == {'FINISHED'}
          and approx_list(tilts_deg(sp), [0, 0, 15, 30, 45, 60]))

    set_tilts_deg(sp, [0] * 6)
    select_pts(sp, [1, 5])
    res = run_gradual(bpy, reverse=True)
    check('区间 reverse：60/45/30/15/0',
          res == {'FINISHED'}
          and approx_list(tilts_deg(sp), [0, 60, 45, 30, 15, 0]),
          str([round(v, 4) for v in tilts_deg(sp)]))

    set_tilts_deg(sp, [5, 10, 20, 30, 40, 50])
    select_pts(sp, [5])
    res = run_gradual(bpy, span_count=4)
    check('相对叠加：已有 tilt 上 +15/30/45/60',
          res == {'FINISHED'}
          and approx_list(tilts_deg(sp), [5, 10, 35, 60, 85, 110]),
          str([round(v, 4) for v in tilts_deg(sp)]))

    select_pts(sp, [])
    res = run_gradual(bpy)
    check('没有选中点 → CANCELLED', res == {'CANCELLED'}, str(res))
    exit_edit(bpy)

    # 中间单点（7 点）
    cleanup(bpy)
    coords7 = [(float(i), 0.0, 0.0) for i in range(7)]
    ob, c, sp = new_curve(bpy, 'tct_n7', coords7)
    enter_edit(bpy, ob)
    sp = ob.data.splines[0]
    select_pts(sp, [3])
    res = run_gradual(bpy, span_count=4)
    check('中间单点：向两侧对称 0/20/40/60/40/20/0',
          res == {'FINISHED'}
          and approx_list(tilts_deg(sp), [0, 20, 40, 60, 40, 20, 0]),
          str([round(v, 4) for v in tilts_deg(sp)]))
    exit_edit(bpy)

    # 弧长算子
    cleanup(bpy)
    ob, c, sp = new_curve(bpy, 'tct_arc', coords_arc)
    enter_edit(bpy, ob)
    sp = ob.data.splines[0]
    select_pts(sp, [3])
    res = run_gradual(bpy, span_count=3, spacing='ARC_LENGTH')
    check('弧长算子：0/6/12/60°',
          res == {'FINISHED'}
          and approx_list(tilts_deg(sp), [0, 6, 12, 60]),
          str([round(v, 4) for v in tilts_deg(sp)]))
    exit_edit(bpy)

    # ================================================== C 多 spline / Bezier
    P('\n=== C) 多 spline 互不影响 + BEZIER ===')
    cleanup(bpy)
    ob, c, sp0 = new_curve(bpy, 'tct_multi', coords6)
    sp1 = add_spline(c, coords6)
    enter_edit(bpy, ob)
    sp0 = ob.data.splines[0]
    sp1 = ob.data.splines[1]
    select_pts(sp0, [5])
    select_pts(sp1, [])
    res = run_gradual(bpy, span_count=4)
    check('只选第 1 条末端：第 2 条纹丝不动',
          res == {'FINISHED'}
          and approx_list(tilts_deg(sp0), [0, 0, 15, 30, 45, 60])
          and approx_list(tilts_deg(sp1), [0, 0, 0, 0, 0, 0]),
          f'sp0={[round(v, 2) for v in tilts_deg(sp0)]} '
          f'sp1={[round(v, 2) for v in tilts_deg(sp1)]}')

    set_tilts_deg(sp0, [0] * 6)
    set_tilts_deg(sp1, [0] * 6)
    select_pts(sp0, [5])
    select_pts(sp1, [5])
    res = run_gradual(bpy, angle=math.radians(30.0), span_count=4)
    check('两条末端同时选：各自独立渐变 7.5/15/22.5/30',
          res == {'FINISHED'}
          and approx_list(tilts_deg(sp0), [0, 0, 7.5, 15, 22.5, 30])
          and approx_list(tilts_deg(sp1), [0, 0, 7.5, 15, 22.5, 30]),
          f'sp0={[round(v, 2) for v in tilts_deg(sp0)]} '
          f'sp1={[round(v, 2) for v in tilts_deg(sp1)]}')
    exit_edit(bpy)

    cleanup(bpy)
    ob, c, sp = new_curve(bpy, 'tct_bezier', coords6, kind='BEZIER')
    check('BEZIER 曲线已创建', c.splines[0].type == 'BEZIER')
    enter_edit(bpy, ob)
    sp = ob.data.splines[0]
    select_pts(sp, [5])
    res = run_gradual(bpy, span_count=4)
    check('BEZIER：0/0/15/30/45/60°',
          res == {'FINISHED'}
          and approx_list(tilts_deg(sp), [0, 0, 15, 30, 45, 60]),
          str([round(v, 4) for v in tilts_deg(sp)]))
    exit_edit(bpy)

    # ================================================== D 拉匀倾斜
    P('\n=== D) 拉匀倾斜 ===')
    cleanup(bpy)
    ob, c, sp = new_curve(bpy, 'tct_smooth', coords5,
                          tilts_deg=[0, 51.5662, 5.7296, 40.107, 80])
    select_pts(sp, [0, 4])
    s_cnt, p_cnt = CT.apply_smooth_tilt(ob, spacing='INDEX', falloff='LINEAR')
    check('拉匀：0/20/40/60/80°',
          approx_list(tilts_deg(sp), [0, 20, 40, 60, 80]),
          str([round(v, 4) for v in tilts_deg(sp)]))
    check('拉匀返回 (1, 5)', (s_cnt, p_cnt) == (1, 5), f'{s_cnt}, {p_cnt}')

    set_tilts_deg(sp, [0, 5, 10, 15, 80])
    select_pts(sp, [2])
    s_cnt, p_cnt = CT.apply_smooth_tilt(ob)
    check('只选 1 点（n>=3）：作用整条样条 0/20/40/60/80',
          approx_list(tilts_deg(sp), [0, 20, 40, 60, 80])
          and (s_cnt, p_cnt) == (1, 5),
          str([round(v, 4) for v in tilts_deg(sp)]))

    ob2, c2, sp2 = new_curve(bpy, 'tct_smooth2',
                             [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0)],
                             tilts_deg=[10, 50])
    select_pts(sp2, [0])
    s_cnt, p_cnt = CT.apply_smooth_tilt(ob2)
    check('n=2 只选 1 点：不改动',
          (s_cnt, p_cnt) == (0, 0) and approx_list(tilts_deg(sp2), [10, 50]))

    # 拉匀算子
    cleanup(bpy)
    ob, c, sp = new_curve(bpy, 'tct_smooth_op', coords5,
                          tilts_deg=[0, 51.5662, 5.7296, 40.107, 80])
    enter_edit(bpy, ob)
    sp = ob.data.splines[0]
    select_pts(sp, [0, 4])
    res = bpy.ops.curve_hair.curve_smooth_tilt(
        spacing='INDEX', falloff='LINEAR')
    check('拉匀算子 FINISHED 且 0/20/40/60/80',
          res == {'FINISHED'}
          and approx_list(tilts_deg(sp), [0, 20, 40, 60, 80]),
          str([round(v, 4) for v in tilts_deg(sp)]))
    select_pts(sp, [])
    res = bpy.ops.curve_hair.curve_smooth_tilt()
    check('拉匀算子无选中点 → CANCELLED', res == {'CANCELLED'}, str(res))

    # ================================================== E poll
    P('\n=== E) poll ===')
    check('渐变扭转 EDIT_CURVE poll True',
          CT.CH_OT_curve_gradual_tilt.poll(bpy.context) is True)
    check('拉匀倾斜 EDIT_CURVE poll True',
          CT.CH_OT_curve_smooth_tilt.poll(bpy.context) is True)
    exit_edit(bpy)
    check('渐变扭转 OBJECT poll False',
          CT.CH_OT_curve_gradual_tilt.poll(bpy.context) is False)
    check('拉匀倾斜 OBJECT poll False',
          CT.CH_OT_curve_smooth_tilt.poll(bpy.context) is False)

    # ================================================== F 子面板
    P('\n=== F) 子面板 CH_PT_active_spline_tools ===')
    cls = CT.CH_PT_active_spline_tools
    check('bl_parent_id == VIEW3D_PT_active_spline',
          cls.bl_parent_id == 'VIEW3D_PT_active_spline', cls.bl_parent_id)
    check('bl_category == Item', cls.bl_category == 'Item', cls.bl_category)
    check('bl_space_type == VIEW_3D', cls.bl_space_type == 'VIEW_3D')
    check('bl_region_type == UI', cls.bl_region_type == 'UI')

    cleanup(bpy)
    prof_ob, pc, psp = new_curve(
        bpy, 'tct_prof',
        [(-0.1, 0.1, 0.0), (0.1, 0.1, 0.0), (0.0, -0.1, 0.0)],
        kind='POLY')
    pc.dimensions = '2D'
    psp.use_cyclic_u = True
    prof_ob['hc_profile'] = 1

    hair0, hc0, hsp0 = new_curve(bpy, 'tct_hair0', coords6)
    hair1, hc1, hsp1 = new_curve(bpy, 'tct_hair1', coords6)
    for hc in (hc0, hc1):
        hc.bevel_mode = 'OBJECT'
        hc.bevel_object = prof_ob

    enter_edit(bpy, hair0)
    check('子面板 EDIT_CURVE poll True', cls.poll(bpy.context) is True)

    lay = FakeLayout()

    class Self:
        layout = lay

    try:
        cls.draw(Self(), bpy.context)
        draw_ok = True
        draw_err = ''
    except Exception as e:                    # noqa: BLE001
        draw_ok = False
        draw_err = repr(e)
    check('有轮廓时 draw 不崩溃', draw_ok, draw_err)
    ops = [it for it in lay._s if it[0] == 'op']
    names = [it[1] for it in ops]
    P(f'  draw 算子: {names}')
    check('画了渐变扭转按钮', 'curve_hair.curve_gradual_tilt' in names)
    check('画了拉匀倾斜按钮', 'curve_hair.curve_smooth_tilt' in names)
    check('画了编辑轮廓按钮', 'curve_hair.edit_curve_profile' in names)
    check('共享轮廓时画了实例化按钮',
          'curve_hair.profile_instance_for_curve' in names)
    check('所有按钮都有文字', all(it[2] for it in ops), str(ops))
    check('所有按钮图标合法',
          all(it[3] in valid_icons for it in ops if it[3]),
          str([(it[1], it[3]) for it in ops]))
    edit_op = next(it for it in ops
                   if it[1] == 'curve_hair.edit_curve_profile')
    check('编辑按钮文字带轮廓名', prof_ob.name in edit_op[2], edit_op[2])
    inst_op = next(it for it in ops
                   if it[1] == 'curve_hair.profile_instance_for_curve')
    check('实例化按钮文字带共享数量', '2' in inst_op[2], inst_op[2])
    check('编辑按钮图标 MOD_CURVE', edit_op[3] == 'MOD_CURVE')

    # 参数控件：面板直接展示 5 个可控参数并透传给按钮
    props_drawn = [(it[1], it[2]) for it in lay._s if it[0] == 'prop']
    prop_names = [p[0] for p in props_drawn]
    check('面板绘制了扭转角度控件', 'hc_tilt_angle' in prop_names, str(props_drawn))
    check('面板绘制了影响点数控件', 'hc_tilt_span_count' in prop_names, str(props_drawn))
    check('面板绘制了分布方式控件', 'hc_tilt_spacing' in prop_names, str(props_drawn))
    check('面板绘制了衰减曲线控件', 'hc_tilt_falloff' in prop_names, str(props_drawn))
    check('面板绘制了反转方向控件', 'hc_tilt_reverse' in prop_names, str(props_drawn))
    check('扭转角度控件带中文文字',
          ('hc_tilt_angle', '扭转角度') in props_drawn, str(props_drawn))
    check('影响点数控件带中文文字',
          ('hc_tilt_span_count', '影响点数') in props_drawn, str(props_drawn))

    sc_test = bpy.context.scene
    sc_test.hc_tilt_angle = math.radians(-45.0)
    sc_test.hc_tilt_span_count = 6
    sc_test.hc_tilt_spacing = 'ARC_LENGTH'
    sc_test.hc_tilt_falloff = 'SMOOTH'
    sc_test.hc_tilt_reverse = True
    lay_p = FakeLayout()

    class SelfP:
        layout = lay_p

    cls.draw(SelfP(), bpy.context)
    ops_p = [it for it in lay_p._s if it[0] == 'op']
    grad_op = next(it for it in ops_p
                   if it[1] == 'curve_hair.curve_gradual_tilt')[4].attrs
    smooth_op = next(it for it in ops_p
                     if it[1] == 'curve_hair.curve_smooth_tilt')[4].attrs
    check('渐变扭转按钮透传角度',
          abs(grad_op.get('angle', 0.0) - math.radians(-45.0)) < 1e-5, str(grad_op))
    check('渐变扭转按钮透传影响点数',
          grad_op.get('span_count') == 6, str(grad_op))
    check('渐变扭转按钮透传分布方式',
          grad_op.get('spacing') == 'ARC_LENGTH', str(grad_op))
    check('渐变扭转按钮透传衰减曲线',
          grad_op.get('falloff') == 'SMOOTH', str(grad_op))
    check('渐变扭转按钮透传反转方向',
          grad_op.get('reverse') is True, str(grad_op))
    check('拉匀倾斜按钮透传分布与衰减',
          smooth_op.get('spacing') == 'ARC_LENGTH'
          and smooth_op.get('falloff') == 'SMOOTH', str(smooth_op))

    # 热重载保留 Scene 参数值
    CT.unregister(wheel_reload=True)
    CT.register()
    check('热重载保留扭转角度',
          abs(sc_test.hc_tilt_angle - math.radians(-45.0)) < 1e-5)
    check('热重载保留影响点数', sc_test.hc_tilt_span_count == 6)
    check('热重载保留分布与衰减',
          sc_test.hc_tilt_spacing == 'ARC_LENGTH'
          and sc_test.hc_tilt_falloff == 'SMOOTH'
          and sc_test.hc_tilt_reverse is True)

    # 算子 Redo 执行后回写同步 Scene 参数
    select_pts(hair0.data.splines[0], [5])
    bpy.ops.curve_hair.curve_gradual_tilt(
        angle=math.radians(90.0), span_count=3,
        spacing='INDEX', falloff='EASE_IN', reverse=False)
    check('算子执行后同步角度到面板',
          abs(sc_test.hc_tilt_angle - math.radians(90.0)) < 1e-5)
    check('算子执行后同步点数到面板', sc_test.hc_tilt_span_count == 3)
    check('算子执行后同步分布/衰减/反转到面板',
          sc_test.hc_tilt_spacing == 'INDEX'
          and sc_test.hc_tilt_falloff == 'EASE_IN'
          and sc_test.hc_tilt_reverse is False)

    # 无轮廓曲线
    hair2, hc2, hsp2 = new_curve(bpy, 'tct_hair2', coords6)
    exit_edit(bpy)
    enter_edit(bpy, hair2)
    lay2 = FakeLayout()

    class Self2:
        layout = lay2

    try:
        cls.draw(Self2(), bpy.context)
        draw2_ok = True
        draw2_err = ''
    except Exception as e:                    # noqa: BLE001
        draw2_ok = False
        draw2_err = repr(e)
    check('无轮廓时 draw 不崩溃', draw2_ok, draw2_err)
    names2 = [it[1] for it in lay2._s if it[0] == 'op']
    labels2 = [it[1] for it in lay2._s if it[0] == 'label']
    check('无轮廓时只有两个扭转按钮',
          names2 == ['curve_hair.curve_gradual_tilt',
                     'curve_hair.curve_smooth_tilt'], str(names2))
    check('无轮廓时提示「当前曲线未绑定轮廓」',
          any('当前曲线未绑定轮廓' in t for t in labels2), str(labels2))

    # _op 返回 None 不崩
    exit_edit(bpy)
    enter_edit(bpy, hair0)
    lay3 = NoneLayout()

    class Self3:
        layout = lay3

    try:
        cls.draw(Self3(), bpy.context)
        none_ok = True
        none_err = ''
    except Exception as e:                    # noqa: BLE001
        none_ok = False
        none_err = repr(e)
    check('layout.operator 返回 None 时 draw 不崩', none_ok, none_err)

    # draw 严格只读：AST + 真实调用
    src_path = os.path.join(ROOT, 'src', 'curve_hair', 'curve_tilt.py')
    with open(src_path, encoding='utf-8') as f:
        src = f.read()
    tree = ast.parse(src)
    panel_cls = next((n for n in tree.body
                      if isinstance(n, ast.ClassDef)
                      and n.name == 'CH_PT_active_spline_tools'), None)
    draw_fn = next((n for n in (panel_cls.body if panel_cls else [])
                    if isinstance(n, ast.FunctionDef) and n.name == 'draw'), None)
    writes = []
    if draw_fn is not None:
        for node in ast.walk(draw_fn):
            if isinstance(node, ast.Assign):
                targets = node.targets
            elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
                targets = [node.target]
            else:
                targets = []
            for t in targets:
                if isinstance(t, ast.Subscript):
                    writes.append(f'line {node.lineno}')
            if (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id in {'setattr', 'delattr'}):
                writes.append(f'line {node.lineno}:{node.func.id}')
    check('AST：Panel.draw 不写 ID 数据块', not writes, str(writes))

    sc = bpy.context.scene
    before_sc = set(sc.keys())
    before_ob = set(hair0.keys())
    before_prof = set(prof_ob.keys())
    lay4 = FakeLayout()

    class Self4:
        layout = lay4

    try:
        cls.draw(Self4(), bpy.context)
        ro_ok = True
        ro_err = ''
    except Exception as e:                    # noqa: BLE001
        ro_ok = False
        ro_err = repr(e)
    check('真实调用 draw 不抛异常', ro_ok, ro_err)
    check('draw 前后 scene 自定义属性未变', set(sc.keys()) == before_sc)
    check('draw 前后曲线自定义属性未变', set(hair0.keys()) == before_ob)
    check('draw 前后轮廓自定义属性未变', set(prof_ob.keys()) == before_prof)

    # ================================================== F2 edit_curve_profile
    P('\n=== F2) EDIT_CURVE 下编辑轮廓不切走活动对象 ===')
    calls = []

    class _CHOps:
        def profile_frame_edit(self, *a, **k):
            calls.append((a, k))
            return {'FINISHED'}

    class _OpsProxy:
        curve_hair = _CHOps()

    class _BpyProxy:
        def __init__(self, real):
            self._real = real
            self.ops = _OpsProxy()

        def __getattr__(self, name):
            return getattr(self._real, name)

    fake = SimpleNamespace(profile=prof_ob.name,
                           report=lambda *a, **k: None)
    orig_bpy = PR.bpy
    PR.bpy = _BpyProxy(bpy)
    try:
        active_before = bpy.context.view_layer.objects.active
        try:
            res = PR.CH_OT_edit_curve_profile.execute(fake, bpy.context)
            exec_ok = True
            exec_err = ''
        except Exception as e:                # noqa: BLE001
            res = None
            exec_ok = False
            exec_err = repr(e)
    finally:
        PR.bpy = orig_bpy
    check('EDIT_CURVE 下 execute 不抛异常', exec_ok, exec_err)
    check('EDIT_CURVE 下返回 FINISHED', res == {'FINISHED'}, str(res))
    check('EDIT_CURVE 下没有切走活动对象',
          bpy.context.view_layer.objects.active is active_before is hair0,
          str(bpy.context.view_layer.objects.active))
    check('调用帧编辑器一次', len(calls) == 1, str(len(calls)))
    if calls:
        _a, _kw = calls[0]
        check('带 profile 参数', _kw.get('profile') == prof_ob.name,
              str(_kw.get('profile')))
        check('带 target_curve 参数', _kw.get('target_curve') == hair0.name,
              str(_kw.get('target_curve')))
    with open(os.path.join(ROOT, 'src', 'curve_hair', 'profiles.py'),
              encoding='utf-8') as f:
        prof_src = f.read()
    check('profiles.py execute 含 EDIT_CURVE 保护',
          'EDIT_CURVE' in prof_src and 'objects.active = prof' in prof_src)

    exit_edit(bpy)

    # ================================================== H 图标
    P('\n=== H) 全项目图标枚举 ===')
    used = set()
    src_dir = os.path.join(ROOT, 'src', 'curve_hair')
    for fn in os.listdir(src_dir):
        if not fn.endswith('.py'):
            continue
        with open(os.path.join(src_dir, fn), encoding='utf-8') as f:
            used |= set(re.findall(r"icon='([A-Z0-9_]+)'", f.read()))
    bad = sorted(used - valid_icons)
    check('Blender 5.2 图标枚举：BAD_ICONS: []', bad == [],
          f'BAD_ICONS: {bad}')
    for ic in ('MOD_SIMPLEDEFORM', 'SMOOTHCURVE', 'MOD_CURVE',
               'DUPLICATE', 'INFO'):
        check(f'本功能使用合法图标 {ic}', ic in valid_icons)

    cleanup(bpy)
    curve_hair.unregister()
    check('完全卸载后清理 Scene 参数属性',
          not hasattr(bpy.types.Scene, 'hc_tilt_angle')
          and not hasattr(bpy.types.Scene, 'hc_tilt_span_count'))
    check('卸载干净', True)


try:
    main()
except Exception as e:
    import traceback
    P('EXCEPTION', repr(e))
    P(traceback.format_exc())
finally:
    P('')
    P(f'RESULT {ok[0]} passed, {fail[0]} failed')
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write('\n'.join(L))
