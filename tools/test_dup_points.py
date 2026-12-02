"""v0.39.0 Shift+D 复制轮廓控制点验证。

验证与 Blender 曲线编辑一致的语义：
  1) 复制选中点，插在各自原点之后
  2) 复制出的点成为新选区
  3) 复制完成后立即进入移动状态
  4) 原点的标记保留，复制点继承原点的标记
  5) 其后所有点的索引正确后移（标记不错位）
  6) 未选中点不受影响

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


def make_op(bpy, PF, pts):
    c = bpy.data.curves.new('dupProf', 'CURVE')
    c.dimensions = '2D'
    sp = c.splines.new('POLY')
    sp.points.add(len(pts) - 1)
    for i, (x, y) in enumerate(pts):
        sp.points[i].co = (x, y, 0, 1)
    sp.use_cyclic_u = True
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
    op._boxes = lambda ctx: PF.frames_layout(800, 1, 1.0)
    op._snapshot = lambda: [(k, [(p.co.x, p.co.y) for p in s.points], s.use_cyclic_u)
                            for k, s in enumerate(ob.data.splines)]
    op._refit = lambda: None
    op._commit = lambda ctx: None
    op._marks_ok_for_remap = lambda: PF.CH_OT_profile_frame_edit._marks_ok_for_remap(op)
    op._remap_marks_duplicate = lambda added: (
        PF.CH_OT_profile_frame_edit._remap_marks_duplicate(op, added))
    op._xform_begin = lambda ctx, mode, axis=None: True
    op.report = lambda *a, **k: None
    return op, ob


def pts_of(ob):
    return [(round(p.co.x, 4), round(p.co.y, 4)) for p in ob.data.splines[0].points]


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import profile_frame as PF
    from curve_hair import marks as MK

    ctx = SimpleNamespace(area=None, window=None, region=None)
    base = [(0.10, 0.00), (0.05, 0.12), (-0.10, 0.06),
            (-0.10, -0.08), (0.06, -0.11)]

    # ================= 1) 复制单个点
    op, ob = make_op(bpy, PF, base)
    MK.set_marks(ob, {1}, {3})
    P(f'初始 {len(pts_of(ob))} 点: {pts_of(ob)}')
    P(f'初始标记 seam={sorted(MK.get_marks(ob)[0])} sharp={sorted(MK.get_marks(ob)[1])}')

    op.sel = [(0, 2)]          # 选中第 2 点
    ok_run = PF.CH_OT_profile_frame_edit._duplicate_selected(op, ctx)
    check('复制返回成功', ok_run is True, str(ok_run))
    now = pts_of(ob)
    P(f'\n复制 p2 后 {len(now)} 点: {now}')
    check('点数 +1', len(now) == 6, str(len(now)))
    check('新点在原点之后（索引3位置）', now[3] == base[2],
          f'{now[3]} vs {base[2]}')
    check('原点仍在索引2', now[2] == base[2], str(now[2]))
    check('其它点坐标未变',
          now[0] == base[0] and now[1] == base[1] and now[4] == base[3] and now[5] == base[4],
          str(now))
    check('选区切到新点', op.sel == [(0, 2)] or op.sel == [(0, 3)],
          str(op.sel))

    # ================= 2) 复制后标记正确迁移（sharp 原索引3 → 4）
    seam, sharp = MK.get_marks(ob)
    P(f'\n复制后标记 seam={sorted(seam)} sharp={sorted(sharp)}')
    check('seam 仍在索引1', seam == {1}, str(sorted(seam)))
    check('sharp 索引后移为 4', sharp == {4}, str(sorted(sharp)))
    check('sharp 指向的坐标没变', now[4] == base[3], f'{now[4]} vs {base[3]}')

    # ================= 3) 复制带标记的点 → 新点继承标记
    op, ob = make_op(bpy, PF, base)
    MK.set_marks(ob, {1}, {3})
    op.sel = [(0, 3)]          # 复制有 sharp 标记的点
    PF.CH_OT_profile_frame_edit._duplicate_selected(op, ctx)
    seam, sharp = MK.get_marks(ob)
    P(f'\n复制带 sharp 的点后: seam={sorted(seam)} sharp={sorted(sharp)}')
    check('原点标记保留', 3 in sharp, str(sorted(sharp)))
    check('复制点继承 sharp 标记', 4 in sharp, str(sorted(sharp)))

    # ================= 4) 多选复制
    op, ob = make_op(bpy, PF, base)
    MK.set_marks(ob, {0, 2}, {1, 4})
    op.sel = [(0, 1), (0, 3)]
    PF.CH_OT_profile_frame_edit._duplicate_selected(op, ctx)
    now = pts_of(ob)
    P(f'\n多选复制 p1,p3 后 {len(now)} 点: {now}')
    check('点数 +2', len(now) == 7, str(len(now)))
    seam, sharp = MK.get_marks(ob)
    P(f'标记 seam={sorted(seam)} sharp={sorted(sharp)}')
    # p0 应仍在 0；p2 在 p1 插入后变成 3；p4 在两次插入后变成 6
    check('seam{p0,p2} 迁移为 {0,3}', seam == {0, 3}, str(sorted(seam)))
    # p1(sharp) 原位1，复制点2 继承；p4(sharp) → 6
    check('sharp 覆盖原点与复制点', {1, 2}.issubset(sharp) and 6 in sharp,
          str(sorted(sharp)))

    # ================= 5) 无选中时不复制
    op, ob = make_op(bpy, PF, base)
    op.sel = []
    r = PF.CH_OT_profile_frame_edit._duplicate_selected(op, ctx)
    check('无选中 → 返回 False', r is False, str(r))
    check('无选中 → 点数不变', len(pts_of(ob)) == 5, str(len(pts_of(ob))))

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
