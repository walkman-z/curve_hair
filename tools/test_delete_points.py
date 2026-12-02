"""v0.39.4 X 删点验证。

旧问题：MIN_POINTS=3 对所有 spline 一律生效，而 Shift+D 复制出的 spline
可能只有 1-2 点，导致这些点用 X 永远删不掉。

验证：
  1) 主轮廓（第 0 条）：保留 >=3 点，删到剩 2 点时应被拒绝
  2) 非主 spline（1 点/2 点）：允许删，剩 0 则整条移除
  3) 多选删多个点
  4) 删点后其他 spline 不受影响
  5) 删除 spline 后 active_k / sel 索引正确调整

blender -b --factory-startup -P tools/test_delete_points.py
"""
import os
import sys
from types import SimpleNamespace

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_del.txt')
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


def make_op(bpy, PF, splines):
    """splines = [[(x,y),...], ...]"""
    c = bpy.data.curves.new('delProf', 'CURVE')
    c.dimensions = '2D'
    first = True
    for pts in splines:
        sp = c.splines.new('POLY')
        sp.points.add(len(pts) - 1)
        for i, (x, y) in enumerate(pts):
            sp.points[i].co = (x, y, 0, 1)
        sp.use_cyclic_u = False
        first = False
    ob = bpy.data.objects.new('delProf', c)
    bpy.context.scene.collection.objects.link(ob)

    op = SimpleNamespace()
    op.prof = ob
    op.ui = 1.0
    op.fit = PF.fit_of(list(c.splines))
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
    op._marquee_cur = None
    op._last_w = 800
    op.target_curve = ''
    op.report = lambda *a, **k: None
    op.clicks = PF._DoubleClick(1.0)
    op._splines = lambda: list(ob.data.splines)
    op._boxes = lambda ctx: PF.frames_layout(800, 1, 1.0)
    op._refit = lambda: None
    op._commit = lambda ctx: None
    op._snapshot = lambda: [(k, [(p.co.x, p.co.y) for p in s.points], s.use_cyclic_u)
                            for k, s in enumerate(ob.data.splines)]
    op._marks_ok_for_remap = lambda: False
    op._remap_marks_delete = lambda ids: None
    op._remove_spline = lambda k: (
        PF.CH_OT_profile_frame_edit._remove_spline(op, k))
    op._apply_snapshot = lambda snap: (
        PF.CH_OT_profile_frame_edit._apply_snapshot(op, snap))
    op._restore = lambda snap, ctx: (
        PF.CH_OT_profile_frame_edit._restore(op, snap, ctx))
    return op, ob


def counts(ob):
    return [len(s.points) for s in ob.data.splines]


def clean():
    import bpy
    for o in list(bpy.data.objects):
        if o.name.startswith('delProf'):
            bpy.data.objects.remove(o, do_unlink=True)


def press_x(op, ctx):
    """模拟按 X 键（走 _modal 的 X 分支）。"""
    import bpy
    from curve_hair import profile_frame as PF
    ev = SimpleNamespace(type='X', value='PRESS', shift=False, ctrl=False,
                         alt=False, oskey=False,
                         mouse_region_x=0, mouse_region_y=0)
    return PF.CH_OT_profile_frame_edit._modal(op, ctx, ev)


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import profile_frame as PF
    from curve_hair import marks as MK

    ctx = SimpleNamespace(area=None, window=None, region=None)
    base5 = [(0.0, 0.0), (0.1, 0.0), (0.2, 0.0), (0.3, 0.0), (0.4, 0.0)]

    # ============ 1) 主轮廓删到剩 2 点 → 拒绝
    clean()
    op, ob = make_op(bpy, PF, [base5])
    op.sel = [(0, 0), (0, 1), (0, 2)]      # 删 3 个，剩 2
    press_x(op, ctx)
    P(f'\n[1] 主轮廓 5 点删 3 个后: {counts(ob)}（应仍 5）')
    check('主轮廓删到剩 2 点被拒绝', counts(ob) == [5], str(counts(ob)))

    # ============ 2) 主轮廓删到剩 3 点 → 允许
    op, ob = make_op(bpy, PF, [base5])
    op.sel = [(0, 0), (0, 1)]
    press_x(op, ctx)
    P(f'\n[2] 主轮廓 5 点删 2 个后: {counts(ob)}（应 3）')
    check('主轮廓删到 3 点允许', counts(ob) == [3], str(counts(ob)))

    # ============ 3) 2 点 spline（Shift+D 产物）删 1 点 → 允许
    clean()
    op, ob = make_op(bpy, PF, [base5, [(0.0, 0.5), (0.1, 0.5)]])
    P(f'\n[3] 初始: {counts(ob)}')
    op.sel = [(1, 0)]
    press_x(op, ctx)
    P(f'    删 s1 一点后: {counts(ob)}（应 [5, 1]）')
    check('2 点 spline 删 1 点允许（旧代码会拦住）',
          counts(ob) == [5, 1], str(counts(ob)))

    # ============ 4) 2 点 spline 删 2 点 → 整条移除
    op, ob = make_op(bpy, PF, [base5, [(0.0, 0.5), (0.1, 0.5)]])
    op.sel = [(1, 0), (1, 1)]
    press_x(op, ctx)
    P(f'\n[4] 删空 s1 后: spline数={len(ob.data.splines)} 点数={counts(ob)}')
    check('删空 spline → 整条移除', len(ob.data.splines) == 1, str(counts(ob)))
    check('主轮廓不受影响', counts(ob) == [5], str(counts(ob)))

    # ============ 5) 1 点 spline 删 1 点
    op, ob = make_op(bpy, PF, [base5, [(0.0, 0.5)]])
    op.sel = [(1, 0)]
    press_x(op, ctx)
    P(f'\n[5] 1 点 spline 删掉后: spline数={len(ob.data.splines)} 点数={counts(ob)}')
    check('1 点 spline 可删空并移除', len(ob.data.splines) == 1, str(counts(ob)))

    # ============ 6) 多 spline 同时删
    op, ob = make_op(bpy, PF, [base5, [(0.0, 0.5), (0.1, 0.5)],
                               [(0.0, 0.8), (0.1, 0.8), (0.2, 0.8)]])
    P(f'\n[6] 初始: {counts(ob)}')
    op.sel = [(0, 4), (1, 0), (2, 0)]
    press_x(op, ctx)
    P(f'    同时删后: spline数={len(ob.data.splines)} 点数={counts(ob)}')
    check('多 spline 同时删点生效',
          counts(ob) == [4, 1, 2], str(counts(ob)))

    # ============ 7) active_k 调整
    op, ob = make_op(bpy, PF, [base5, [(0.1, 0.5), (0.2, 0.5)]])
    op.active_k = 1
    op.sel = [(1, 0), (1, 1)]
    press_x(op, ctx)
    P(f'\n[7] 删掉活动 spline 后: 剩 {len(ob.data.splines)} 条, '
      f'active_k={op.active_k}')
    check('删掉活动 spline 后 active_k 有效',
          0 <= op.active_k < max(1, len(ob.data.splines)), str(op.active_k))

    # ============ 8) 双击删点：1 点 spline 也能删
    op, ob = make_op(bpy, PF, [base5, [(0.0, 0.5)]])
    box = op._boxes(ctx)[0]
    sp_pts = PF.spline_pts(ob.data.splines[1], box, op.fit)
    ev = SimpleNamespace(type='LEFTMOUSE', value='DOUBLE_CLICK', shift=False,
                         ctrl=False, alt=False, oskey=False,
                         mouse_region_x=sp_pts[0][0],
                         mouse_region_y=sp_pts[0][1])
    # 直接调 _remove_spline 路径（双击的完整事件链依赖 clicks 状态）
    PF.CH_OT_profile_frame_edit._remove_spline(op, 1)
    P(f'\n[8] _remove_spline 后: {counts(ob)}')
    check('_remove_spline 能删掉 1 点 spline', len(ob.data.splines) == 1,
          str(counts(ob)))

    # ============ 9) 删掉 spline 后撤销能恢复
    op, ob = make_op(bpy, PF, [base5, [(0.0, 0.5), (0.1, 0.5)]])
    snap = PF.CH_OT_profile_frame_edit._snapshot(op)
    PF.CH_OT_profile_frame_edit._remove_spline(op, 1)
    P(f'[9] 删 s1 后: {counts(ob)}')
    check('删后只剩 1 条', len(ob.data.splines) == 1, str(counts(ob)))
    PF.CH_OT_profile_frame_edit._restore(op, snap, None)
    P(f'    撤销后: {counts(ob)}')
    check('撤销恢复被删的 spline', counts(ob) == [5, 2], str(counts(ob)))

    # ============ 10) 删点后撤销能恢复点数
    op, ob = make_op(bpy, PF, [base5])
    snap2 = PF.CH_OT_profile_frame_edit._snapshot(op)
    op.sel = [(0, 0), (0, 1)]
    press_x(op, ctx)
    P(f'[10] 删 2 点后: {counts(ob)}')
    check('删点生效', counts(ob) == [3], str(counts(ob)))
    PF.CH_OT_profile_frame_edit._restore(op, snap2, None)
    P(f'     撤销后: {counts(ob)}')
    check('撤销恢复点数', counts(ob) == [5], str(counts(ob)))

    # ============ 11) C 键在 active_k 越界时不崩
    op, ob = make_op(bpy, PF, [base5])
    op.active_k = 5          # 故意越界
    try:
        ev = SimpleNamespace(type='C', value='PRESS', shift=False, ctrl=False,
                             alt=False, oskey=False,
                             mouse_region_x=0, mouse_region_y=0)
        PF.CH_OT_profile_frame_edit._modal(op, ctx, ev)
        ok_c = True
        err_c = ''
    except Exception as e:
        ok_c = False
        err_c = repr(e)
    P(f'[11] active_k=5 按 C: {"不崩溃" if ok_c else err_c}')
    check('active_k 越界时按 C 不崩溃', ok_c, err_c)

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
