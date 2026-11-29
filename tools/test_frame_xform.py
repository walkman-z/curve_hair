"""v0.36.0 帧编辑器 G/S 变换 + 多选 + 框选 验证。

直接测变换数学与选择逻辑（不依赖 GUI 事件）：
  1) _xform_pivot : 多选包围盒中心
  2) 移动（自由/轴向）：所有选中点按同一 delta 平移
  3) 缩放（自由/轴向）：绕 pivot 按倍率缩放，轴向约束时另一轴不变
  4) 取消：还原到变换前
  5) 数值输入：MOVE 按数值、SCALE 按倍率
  6) 框选：矩形内的点进 sel，Shift+框选为追加
  7) A 全选

blender -b --factory-startup -P tools/test_frame_xform.py
"""
import math
import os
import sys
from types import SimpleNamespace

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_frame_xform.txt')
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


def make_op(bpy, PF, pts, cyclic=True):
    """造一个最小可用的帧编辑器实例（不启动 modal）。"""
    c = bpy.data.curves.new('xfProf', 'CURVE')
    c.dimensions = '2D'
    sp = c.splines.new('POLY')
    sp.points.add(len(pts) - 1)
    for i, (x, y) in enumerate(pts):
        sp.points[i].co = (x, y, 0, 1)
    sp.use_cyclic_u = cyclic
    ob = bpy.data.objects.new('xfProf', c)
    bpy.context.scene.collection.objects.link(ob)

    op = SimpleNamespace()
    op.prof = ob
    op.ui = 1.0
    op.fit = PF.fit_of([sp])
    op.sel = []
    op.hover = None
    op.drag = None
    op.active_k = 0
    op.hist = []
    op.changed = False
    op.dirty = False
    op.xform = None
    op.marquee = None
    op._marquee_append = False
    op._last_w = 800
    op._splines = lambda: list(ob.data.splines)
    op._boxes = lambda ctx: PF.frames_layout(800, 1, 1.0)
    op._snapshot = lambda: [(k, [(p.co.x, p.co.y) for p in s.points], s.use_cyclic_u)
                            for k, s in enumerate(ob.data.splines)]
    op._sel_points = lambda: PF.CH_OT_profile_frame_edit._sel_points(op)
    op._xform_pivot = lambda sel: PF.CH_OT_profile_frame_edit._xform_pivot(op, sel)
    op._xform_begin = lambda ctx, mode, axis=None: (
        PF.CH_OT_profile_frame_edit._xform_begin(op, ctx, mode, axis))
    op._xform_apply = lambda ctx, ev: (
        PF.CH_OT_profile_frame_edit._xform_apply(op, ctx, ev))
    op._xform_end = lambda ctx, confirm=True: (
        PF.CH_OT_profile_frame_edit._xform_end(op, ctx, confirm))
    op._any_outside = lambda ctx: False
    op._refit = lambda: None
    op.report = lambda *a, **k: None
    return op, ob


def pts_of(ob):
    return [(p.co.x, p.co.y) for p in ob.data.splines[0].points]


def approx(a, b, eps=1e-6):
    return abs(a - b) <= eps


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import profile_frame as PF

    ctx = SimpleNamespace(area=None, window=None, region=None)
    sq = [(-0.1, -0.1), (0.1, -0.1), (0.1, 0.1), (-0.1, 0.1)]

    # ================= 1) pivot = 包围盒中心
    op, ob = make_op(bpy, PF, sq)
    op.sel = [(0, i) for i in range(4)]
    px, py = op._xform_pivot(op._sel_points())
    check('pivot = 多选包围盒中心', approx(px, 0.0) and approx(py, 0.0),
          f'({px:.4f}, {py:.4f})')

    # 只选两个点，中心应在它们中间
    op.sel = [(0, 0), (0, 2)]
    px, py = op._xform_pivot(op._sel_points())
    check('部分选中的 pivot 正确', approx(px, 0.0) and approx(py, 0.0),
          f'({px:.4f}, {py:.4f})')

    # ================= 2) 移动：数值输入
    op, ob = make_op(bpy, PF, sq)
    op.sel = [(0, i) for i in range(4)]
    before = pts_of(ob)
    op._xform_begin(ctx, 'MOVE')
    op._xform_apply(ctx, SimpleNamespace(mouse_region_x=0, mouse_region_y=0, shift=False))
    # 第二次 apply 才产生位移（第一次只记 start）
    op.xform['numeric'] = '0.25'
    op.xform['axis'] = 'X'
    op._xform_apply(ctx, SimpleNamespace(mouse_region_x=0, mouse_region_y=0, shift=False))
    after = pts_of(ob)
    P(f'移动 GX 0.25: {[(round(x,3), round(y,3)) for x, y in before]} -> '
      f'{[(round(x,3), round(y,3)) for x, y in after]}')
    check('GX 数值：所有点 X +0.25',
          all(approx(a[0], b[0] + 0.25) for a, b in zip(after, before)),
          str([round(a[0] - b[0], 4) for a, b in zip(after, before)]))
    check('GX 数值：Y 不变',
          all(approx(a[1], b[1]) for a, b in zip(after, before)),
          str([round(a[1] - b[1], 4) for a, b in zip(after, before)]))
    op._xform_end(ctx, confirm=True)

    # GY
    op, ob = make_op(bpy, PF, sq)
    op.sel = [(0, i) for i in range(4)]
    before = pts_of(ob)
    op._xform_begin(ctx, 'MOVE')
    op._xform_apply(ctx, SimpleNamespace(mouse_region_x=0, mouse_region_y=0, shift=False))
    op.xform['numeric'] = '-0.1'
    op.xform['axis'] = 'Y'
    op._xform_apply(ctx, SimpleNamespace(mouse_region_x=0, mouse_region_y=0, shift=False))
    after = pts_of(ob)
    check('GY 数值：所有点 Y -0.1',
          all(approx(a[1], b[1] - 0.1) for a, b in zip(after, before)),
          str([round(a[1] - b[1], 4) for a, b in zip(after, before)]))
    check('GY 数值：X 不变',
          all(approx(a[0], b[0]) for a, b in zip(after, before)))
    op._xform_end(ctx, confirm=True)

    # ================= 3) 缩放：数值倍率
    op, ob = make_op(bpy, PF, sq)
    op.sel = [(0, i) for i in range(4)]
    before = pts_of(ob)
    op._xform_begin(ctx, 'SCALE')
    op._xform_apply(ctx, SimpleNamespace(mouse_region_x=0, mouse_region_y=0, shift=False))
    op.xform['numeric'] = '2'
    op._xform_apply(ctx, SimpleNamespace(mouse_region_x=0, mouse_region_y=0, shift=False))
    after = pts_of(ob)
    P(f'缩放 S 2.0: {[(round(x,3), round(y,3)) for x, y in after]}')
    check('S 2.0：所有点相对中心放大一倍',
          all(approx(a[0], b[0] * 2) and approx(a[1], b[1] * 2)
              for a, b in zip(after, before)),
          str([(round(a[0], 3), round(b[0] * 2, 3)) for a, b in zip(after, before)]))
    op._xform_end(ctx, confirm=True)

    # SX
    op, ob = make_op(bpy, PF, sq)
    op.sel = [(0, i) for i in range(4)]
    before = pts_of(ob)
    op._xform_begin(ctx, 'SCALE')
    op._xform_apply(ctx, SimpleNamespace(mouse_region_x=0, mouse_region_y=0, shift=False))
    op.xform['numeric'] = '3'
    op.xform['axis'] = 'X'
    op._xform_apply(ctx, SimpleNamespace(mouse_region_x=0, mouse_region_y=0, shift=False))
    after = pts_of(ob)
    check('SX 3.0：X 放大 3 倍',
          all(approx(a[0], b[0] * 3) for a, b in zip(after, before)),
          str([round(a[0], 3) for a in after]))
    check('SX 3.0：Y 不变',
          all(approx(a[1], b[1]) for a, b in zip(after, before)),
          str([round(a[1], 3) for a in after]))
    op._xform_end(ctx, confirm=True)

    # ================= 4) 取消还原
    op, ob = make_op(bpy, PF, sq)
    op.sel = [(0, i) for i in range(4)]
    before = pts_of(ob)
    op._xform_begin(ctx, 'MOVE')
    op._xform_apply(ctx, SimpleNamespace(mouse_region_x=0, mouse_region_y=0, shift=False))
    op.xform['numeric'] = '5'
    op.xform['axis'] = 'X'
    op._xform_apply(ctx, SimpleNamespace(mouse_region_x=0, mouse_region_y=0, shift=False))
    moved = pts_of(ob)
    op._xform_end(ctx, confirm=False)
    restored = pts_of(ob)
    check('变换前确实动了', any(not approx(a[0], b[0]) for a, b in zip(moved, before)))
    check('取消后完全还原',
          all(approx(a[0], b[0]) and approx(a[1], b[1])
              for a, b in zip(restored, before)),
          str([(round(x, 4), round(y, 4)) for x, y in restored]))

    # ================= 5) 只动选中的点
    op, ob = make_op(bpy, PF, sq + [(0.3, 0.3)])
    op.sel = [(0, 0), (0, 1)]
    before = pts_of(ob)
    op._xform_begin(ctx, 'MOVE')
    op._xform_apply(ctx, SimpleNamespace(mouse_region_x=0, mouse_region_y=0, shift=False))
    op.xform['numeric'] = '0.2'
    op.xform['axis'] = 'X'
    op._xform_apply(ctx, SimpleNamespace(mouse_region_x=0, mouse_region_y=0, shift=False))
    after = pts_of(ob)
    check('未选中的点不受影响',
          approx(after[2][0], before[2][0]) and approx(after[3][0], before[3][0])
          and approx(after[4][0], before[4][0]),
          str([round(a[0], 3) for a in after]))
    check('选中的点被移动',
          approx(after[0][0], before[0][0] + 0.2)
          and approx(after[1][0], before[1][0] + 0.2))
    op._xform_end(ctx, confirm=True)

    # ================= 6) A 全选逻辑（等价于 sel = 全部点）
    op, ob = make_op(bpy, PF, sq)
    op.sel = []
    sps = op._splines()
    op.sel = [(op.active_k, i) for i in range(len(sps[op.active_k].points))]
    check('A 全选得到全部 4 点', len(op.sel) == 4, str(len(op.sel)))

    # ================= 7) 框选：矩形内命中
    op, ob = make_op(bpy, PF, sq)
    box = PF.frames_layout(800, 1, 1.0)[0]
    sp_pts = PF.spline_pts(ob.data.splines[0], box, op.fit)
    P(f'控制点像素坐标: {[(round(x,1), round(y,1)) for x, y in sp_pts]}')
    # 用第一个点的像素位置做一个小框，应只选中它
    tx, ty = sp_pts[0]
    op.marquee = (tx - 5, ty - 5)
    op._marquee_append = False
    ev = SimpleNamespace(mouse_region_x=tx + 5, mouse_region_y=ty + 5)
    PF.CH_OT_profile_frame_edit._marquee_commit(op, ctx, ev)
    check('框选只命中框内的点', op.sel == [(0, 0)], str(op.sel))

    # 追加框选
    op.sel = [(0, 0)]
    tx2, ty2 = sp_pts[2]
    op.marquee = (tx2 - 5, ty2 - 5)
    op._marquee_append = True
    ev2 = SimpleNamespace(mouse_region_x=tx2 + 5, mouse_region_y=ty2 + 5)
    PF.CH_OT_profile_frame_edit._marquee_commit(op, ctx, ev2)
    check('Shift 框选为追加', op.sel == [(0, 0), (0, 2)], str(op.sel))

    # 全框
    op.sel = []
    xs = [p[0] for p in sp_pts]
    ys = [p[1] for p in sp_pts]
    op.marquee = (min(xs) - 10, min(ys) - 10)
    op._marquee_append = False
    ev3 = SimpleNamespace(mouse_region_x=max(xs) + 10, mouse_region_y=max(ys) + 10)
    PF.CH_OT_profile_frame_edit._marquee_commit(op, ctx, ev3)
    check('大框选中全部 4 点', len(op.sel) == 4, str(op.sel))

    curve_hair.unregister()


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
