"""v0.39.1 Shift+D 复制轮廓控制点验证（复制成独立 spline）。

实测 Blender 5.2 曲线编辑的 Shift+D（curve.duplicate）：
  原 spline 一点不动，选中的点被复制成【一条新的独立 spline】。
  实测：6 点 spline 选 2 点复制 → 仍是 6 点 + 新增 2 点 spline。

验证：
  1) 原 spline 点数/坐标完全不变（不粘连）
  2) 新增一条 spline，只含选中的点（顺序与原索引升序一致）
  3) 新 spline 成为活动 spline，选区落在它上面
  4) 复制整条 spline 时保留闭合状态；复制部分点时不闭合
  5) 无选中时不复制
  6) 原 spline 的标记不受影响（点号没变）

blender -b --factory-startup -P tools/test_dup_points.py
"""
import os
import sys
from types import SimpleNamespace

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_dup.txt')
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
    c = bpy.data.curves.new('dupProf', 'CURVE')
    c.dimensions = '2D'
    sp = c.splines.new('POLY')
    sp.points.add(len(pts) - 1)
    for i, (x, y) in enumerate(pts):
        sp.points[i].co = (x, y, 0, 1)
    sp.use_cyclic_u = cyclic
    ob = bpy.data.objects.new('dupProf', c)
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
    op._marquee_cur = None
    op._last_w = 800
    op.target_curve = ''
    op._splines = lambda: list(ob.data.splines)
    op._boxes = lambda ctx: PF.frames_layout(800, max(1, len(ob.data.splines)), 1.0)
    op._snapshot = lambda: [(k, [(p.co.x, p.co.y) for p in s.points], s.use_cyclic_u)
                            for k, s in enumerate(ob.data.splines)]
    op._refit = lambda: None
    op._commit = lambda ctx: None
    op._xform_begin = lambda ctx, mode, axis=None: True
    op.report = lambda *a, **k: None
    return op, ob


def spline_pts(ob, k):
    return [(round(p.co.x, 4), round(p.co.y, 4))
            for p in ob.data.splines[k].points]


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import profile_frame as PF
    from curve_hair import marks as MK

    ctx = SimpleNamespace(area=None, window=None, region=None)
    base = [(0.10, 0.00), (0.05, 0.12), (-0.10, 0.06),
            (-0.10, -0.08), (0.06, -0.11)]

    # ================= 1) 复制部分点 → 新 spline，原 spline 不动
    import bpy as _bpy
    for o in list(_bpy.data.objects):
        if o.name.startswith('dupProf'):
            _bpy.data.objects.remove(o, do_unlink=True)

    op, ob = make_op(bpy, PF, base)
    MK.set_marks(ob, {1}, {3})
    P(f'初始: 1 条 spline, {len(spline_pts(ob, 0))} 点 {spline_pts(ob, 0)}')
    P(f'标记: seam={sorted(MK.get_marks(ob)[0])} sharp={sorted(MK.get_marks(ob)[1])}')

    op.sel = [(0, 2), (0, 3)]      # 选中间两个点
    r = PF.CH_OT_profile_frame_edit._duplicate_selected(op, ctx)
    check('复制返回成功', r is True, str(r))

    n_sp = len(ob.data.splines)
    P(f'\n复制后: {n_sp} 条 spline')
    for k in range(n_sp):
        P(f'  s{k}: {len(spline_pts(ob, k))} 点 cyc={ob.data.splines[k].use_cyclic_u}'
          f' {spline_pts(ob, k)}')

    check('新增一条 spline（共 2 条）', n_sp == 2, str(n_sp))
    check('原 spline 点数不变（不粘连）',
          len(spline_pts(ob, 0)) == 5, str(len(spline_pts(ob, 0))))
    check('原 spline 坐标完全不变', spline_pts(ob, 0) == base, str(spline_pts(ob, 0)))
    check('新 spline 只含选中的点（2 个）',
          len(spline_pts(ob, 1)) == 2, str(len(spline_pts(ob, 1))))
    check('新 spline 点内容 = 原索引 2,3 的坐标',
          spline_pts(ob, 1) == [base[2], base[3]], str(spline_pts(ob, 1)))
    check('新 spline 未闭合（复制的不是整条）',
          ob.data.splines[1].use_cyclic_u is False)
    check('活动 spline 切到新的', op.active_k == 1, str(op.active_k))
    check('选区落在新 spline 上',
          sorted(op.sel) == [(1, 0), (1, 1)], str(op.sel))

    # ================= 2) 原 spline 的标记不受影响
    seam, sharp = MK.get_marks(ob)
    P(f'\n复制后标记 seam={sorted(seam)} sharp={sorted(sharp)}')
    check('原标记完全不变（点号没动）', seam == {1} and sharp == {3},
          f'seam={sorted(seam)} sharp={sorted(sharp)}')

    # ================= 3) 复制整条 spline → 保留闭合
    op, ob = make_op(bpy, PF, base, cyclic=True)
    op.sel = [(0, i) for i in range(5)]
    PF.CH_OT_profile_frame_edit._duplicate_selected(op, ctx)
    P(f'\n复制整条后: {len(ob.data.splines)} 条 spline')
    P(f'  s1: {len(spline_pts(ob,1))} 点 cyc={ob.data.splines[1].use_cyclic_u}')
    check('复制整条 → 新 spline 保留闭合',
          ob.data.splines[1].use_cyclic_u is True)
    check('复制整条 → 点数一致', len(spline_pts(ob, 1)) == 5)

    # ================= 4) 无选中不复制
    op, ob = make_op(bpy, PF, base)
    op.sel = []
    r = PF.CH_OT_profile_frame_edit._duplicate_selected(op, ctx)
    check('无选中 → 返回 False', r is False, str(r))
    check('无选中 → spline 数不变', len(ob.data.splines) == 1,
          str(len(ob.data.splines)))

    # ================= 5) 复制单个点
    op, ob = make_op(bpy, PF, base)
    op.sel = [(0, 1)]
    PF.CH_OT_profile_frame_edit._duplicate_selected(op, ctx)
    P(f'\n复制单点后: {len(ob.data.splines)} 条, s1={spline_pts(ob,1)}')
    check('复制单点 → 新 spline 有 1 点',
          len(spline_pts(ob, 1)) == 1, str(len(spline_pts(ob, 1))))
    check('复制单点 → 坐标正确', spline_pts(ob, 1) == [base[1]],
          str(spline_pts(ob, 1)))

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
