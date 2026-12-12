"""v0.69.x 轮廓帧编辑器 / 轮廓实例化 边界修复回归测试。

覆盖的修复点：
  A1 幽灵 modal（外部 _end 后旧实例立刻 FINISHED）/ cancel() / 失效 prof 不刷屏
  A2 跨 spline 同时按 X 删点不抛 ReferenceError；标记只在 k==0 时重映射
  A3 G/S 数值输入 PRESS/RELEASE 不双写、NUMPAD_PERIOD / NUMPAD_MINUS；
     变换确认与标边设 dirty
  A4 悬停次级 spline 按 R 不误标主 spline；开放曲线 insert_at 不碰虚拟闭合边；
     空轮廓 _start 返回 CANCELLED；框选 _marquee_cur 生命周期
  B5 实例化不继承 hc_uid；轮廓集合被排除时实例化不崩且保持 curve 为 active
  B6 apply_bevel 用 selected_objects；ensure_in_view_layer 解除祖先 exclude；
     快照对象不计入 curves_using_profile / selected_curve_profile
  B7 panel.py 算子返回 None 时 draw 不崩

blender -b --factory-startup -P tools/test_frame_and_profiles_fixes.py
"""
import os
import sys
import time
from types import SimpleNamespace

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_frame_profiles_fixes.txt')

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


# ---------------------------------------------------------------- 造实例

def make_op(bpy, PF, splines, active_k=0, cyclic=False, name='fixProf'):
    """splines = [[(x,y), ...], ...]，构造一个绑好真实方法的假帧编辑器实例。"""
    E = PF.CH_OT_profile_frame_edit
    c = bpy.data.curves.new(name, 'CURVE')
    c.dimensions = '2D'
    for pts in splines:
        sp = c.splines.new('POLY')
        sp.points.add(len(pts) - 1)
        for i, (x, y) in enumerate(pts):
            sp.points[i].co = (x, y, 0, 1)
        sp.use_cyclic_u = cyclic
    ob = bpy.data.objects.new(name, c)
    bpy.context.scene.collection.objects.link(ob)

    op = SimpleNamespace()
    op.prof = ob
    op.ui = 1.0
    op.fit = PF.fit_of(list(c.splines))
    op.sel = []
    op.hover = None
    op.drag = None
    op.active_k = active_k
    op.hist = []
    op.changed = False
    op.dirty = False
    op.xform = None
    op.marquee = None
    op._marquee_append = False
    op._marquee_cur = None
    op._last_w = 800
    op.target_curve = ''
    op.moving = False
    op.press_xy = None
    op._grp0 = {}
    op.clicks = PF._DoubleClick(1.0)
    op.report = lambda *a, **k: None
    op._splines = lambda: list(ob.data.splines)
    op._boxes = lambda ctx: PF.frames_layout(800, 1, 1.0)
    op._snapshot = lambda: [(k, [(p.co.x, p.co.y) for p in s.points],
                            s.use_cyclic_u)
                            for k, s in enumerate(ob.data.splines)]
    op._stale = lambda: E._stale(op)
    op._prof_alive = lambda: E._prof_alive(op)
    op._refit = lambda: E._refit(op)
    op._commit = lambda ctx: E._commit(op, ctx)
    op._marquee_commit = lambda ctx, e: E._marquee_commit(op, ctx, e)
    op._hit = lambda ctx, e, loose=False: E._hit(op, ctx, e, loose)
    op._apply_snapshot = lambda snap: E._apply_snapshot(op, snap)
    op._restore_raw = lambda snap: E._restore_raw(op, snap)
    op._remove_spline = lambda k: E._remove_spline(op, k)
    op._marks_ok_for_remap = lambda: E._marks_ok_for_remap(op)
    op._remap_marks_delete = lambda ids: E._remap_marks_delete(op, ids)
    op._remap_marks_insert = lambda at: E._remap_marks_insert(op, at)
    op._sel_points = lambda: E._sel_points(op)
    op._xform_pivot = lambda sel: E._xform_pivot(op, sel)
    op._xform_begin = lambda ctx, mode, axis=None: E._xform_begin(op, ctx, mode, axis)
    op._xform_apply = lambda ctx, ev: E._xform_apply(op, ctx, ev)
    op._xform_end = lambda ctx, confirm=True: E._xform_end(op, ctx, confirm)
    op._any_outside = lambda ctx: False
    op._push_undo = lambda ctx: None
    op._end = lambda ctx, commit=True: E._end(op, ctx, commit)
    return op, ob


def ev(type_, value='PRESS', x=0.0, y=0.0, shift=False, ctrl=False):
    return SimpleNamespace(type=type_, value=value, mouse_region_x=x,
                           mouse_region_y=y, shift=shift, ctrl=ctrl,
                           alt=False, oskey=False)


def cleanup(bpy, prefix):
    for o in list(bpy.data.objects):
        if o.name.startswith(prefix):
            bpy.data.objects.remove(o, do_unlink=True)


def counts(ob):
    return [len(s.points) for s in ob.data.splines]


# ---------------------------------------------------------------- 主测试

def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import profile_frame as PF
    from curve_hair import profiles as PR
    from curve_hair import marks as MK
    from curve_hair import panel as PN

    E = PF.CH_OT_profile_frame_edit
    ctx = SimpleNamespace(area=None, window=None, region=None)

    # ============================================================ A1 幽灵 modal
    P('\n=== A1) 幽灵 modal / cancel / 失效 prof ===')
    cleanup(bpy, 'fixProf')
    op1, ob1 = make_op(bpy, PF, [[(0.0, 0.0), (0.1, 0.0), (0.2, 0.0)]])
    op1._closed = False
    op1._session = True
    op1.snap0 = op1._snapshot()
    PF.STATE['op'] = op1
    PF.STATE['handle'] = None

    # 外部结束旧实例
    op1._end(None, commit=False)
    r = E._modal(op1, ctx, ev('MOUSEMOVE', x=10, y=10))
    check('外部 _end 后旧实例收到事件立刻 FINISHED', r == {'FINISHED'}, str(r))
    check('旧实例 _closed 已置位', getattr(op1, '_closed', False) is True)
    check('_end 已清空 STATE[op]', PF.STATE.get('op') is None,
          str(PF.STATE.get('op')))

    # 旧实例 _end 不能误清新实例状态
    op2, ob2 = make_op(bpy, PF, [[(0.0, 0.0), (0.1, 0.0), (0.2, 0.0)]], name='fixProf2')
    op1._closed = False
    op1._session = True
    op1.snap0 = op1._snapshot()
    PF.STATE['op'] = op2
    PF.STATE['handle'] = 'sentinel'
    op1._end(None, commit=False)
    check('旧实例 _end 不清新实例 STATE[op]', PF.STATE.get('op') is op2)
    check('旧实例 _end 不清新实例 handle',
          PF.STATE.get('handle') == 'sentinel', str(PF.STATE.get('handle')))
    PF.STATE['op'] = None
    PF.STATE.pop('handle', None)

    # cancel() 安全清理
    op3, ob3 = make_op(bpy, PF, [[(0.0, 0.0), (0.1, 0.0), (0.2, 0.0)]], name='fixProf3')
    op3._closed = False
    op3._session = True
    op3.snap0 = op3._snapshot()
    PF.STATE['op'] = op3
    try:
        rc = E.cancel(op3, SimpleNamespace(area=None, workspace=None))
        cancel_ok = (rc == {'CANCELLED'} and PF.STATE.get('op') is None)
        cancel_err = ''
    except Exception as e:                     # noqa: BLE001
        cancel_ok = False
        cancel_err = repr(e)
    check('cancel() 安全清理并返回 CANCELLED', cancel_ok, cancel_err)

    # prof 对象被删后 _draw_frames 不抛 ReferenceError
    opd, obd = make_op(bpy, PF, [[(0.0, 0.0), (0.1, 0.0), (0.2, 0.0)]], name='fixProfDead')
    PF.STATE['op'] = opd
    PF.STATE['handle'] = None
    bpy.data.objects.remove(obd, do_unlink=True)
    try:
        PF._draw_frames()
        draw_ok = True
        draw_err = ''
    except Exception as e:                     # noqa: BLE001
        draw_ok = False
        draw_err = repr(e)
    check('删除 op.prof 后 _draw_frames 不抛异常', draw_ok, draw_err)
    r = E._modal(opd, ctx, ev('MOUSEMOVE', x=10, y=10))
    check('prof 失效后 _modal 立刻 FINISHED', r == {'FINISHED'}, str(r))
    PF.STATE['op'] = None

    # ============================================================ A2 多 spline 删点
    P('\n=== A2) 跨 spline 同时按 X 删点 ===')
    base5 = [(0.0, 0.0), (0.1, 0.0), (0.2, 0.0), (0.3, 0.0), (0.4, 0.0)]

    # active_k=1，同时删 spline0 的点 1 和 spline1 的点 0
    cleanup(bpy, 'fixDel')
    op, ob = make_op(bpy, PF, [base5, [(0.0, 0.5), (0.1, 0.5), (0.2, 0.5)]],
                     active_k=1, name='fixDel')
    MK.set_marks(ob, {2, 3}, {4})
    op.sel = [(0, 1), (1, 0)]
    try:
        E._modal(op, ctx, ev('X'))
        x_ok = True
        x_err = ''
    except Exception as e:                     # noqa: BLE001
        x_ok = False
        x_err = repr(e)
    check('跨 spline 同时删点不抛 ReferenceError', x_ok, x_err)
    P(f'    删后点数: {counts(ob)}')
    check('两条 spline 都删掉 1 点', counts(ob) == [4, 2], str(counts(ob)))
    seam, sharp = MK.get_marks(ob)
    check('active_k=1 但删 spline0 的点仍重映射标记',
          seam == {1, 2} and sharp == {3}, f'seam={sorted(seam)} sharp={sorted(sharp)}')

    # active_k=0，删 spline1 的点：标记不能被误改
    cleanup(bpy, 'fixDel2')
    op, ob = make_op(bpy, PF, [base5, [(0.0, 0.5), (0.1, 0.5), (0.2, 0.5)]],
                     active_k=0, name='fixDel2')
    MK.set_marks(ob, {1, 2}, set())
    op.sel = [(1, 0)]
    E._modal(op, ctx, ev('X'))
    seam, sharp = MK.get_marks(ob)
    check('删 spline1 的点时主轮廓标记不被误改',
          seam == {1, 2}, f'seam={sorted(seam)}')

    # ============================================================ A3 G/S 数值 + dirty
    P('\n=== A3) G/S 数值输入 / dirty ===')
    cleanup(bpy, 'fixXf')
    op, ob = make_op(bpy, PF, [base5], name='fixXf')
    op.sel = [(0, 0), (0, 1)]
    op._xform_begin(ctx, 'MOVE')
    E._modal(op, ctx, ev('NUMPAD_1', 'PRESS'))
    check('NUMPAD_1 按下写入 1', op.xform['numeric'] == '1',
          repr(op.xform['numeric']))
    E._modal(op, ctx, ev('NUMPAD_1', 'RELEASE'))
    check('NUMPAD_1 松开不双写', op.xform['numeric'] == '1',
          repr(op.xform['numeric']))
    E._modal(op, ctx, ev('NUMPAD_PERIOD', 'PRESS'))
    check('NUMPAD_PERIOD 输入小数点', op.xform['numeric'] == '1.',
          repr(op.xform['numeric']))
    E._modal(op, ctx, ev('NUMPAD_MINUS', 'PRESS'))
    check('NUMPAD_MINUS 切换负号', op.xform['numeric'] == '-1.',
          repr(op.xform['numeric']))
    E._modal(op, ctx, ev('NUMPAD_MINUS', 'PRESS'))
    check('NUMPAD_MINUS 再按切回正号', op.xform['numeric'] == '1.',
          repr(op.xform['numeric']))
    op.dirty = False
    E._modal(op, ctx, ev('RET'))
    check('G/S 确认后 dirty=True', op.dirty is True)

    # 标边设 dirty
    op.dirty = False
    op.sel = [(0, 0)]
    E._modal(op, ctx, ev('R'))
    seam, sharp = MK.get_marks(ob)
    check('R 标锐边生效', 0 in sharp, str(sorted(sharp)))
    check('标边后 dirty=True', op.dirty is True)

    # ============================================================ A4 边界
    P('\n=== A4) 悬停次级 spline / 开放 insert_at / 空轮廓 / 框选 ===')
    cleanup(bpy, 'fixEdge')
    op, ob = make_op(bpy, PF, [base5, [(0.0, 0.5), (0.1, 0.5)]],
                     active_k=1, name='fixEdge')
    op.sel = []
    op.hover = (1, 0)
    E._modal(op, ctx, ev('R'))
    seam, sharp = MK.get_marks(ob)
    check('悬停次级 spline 按 R 不误标主 spline',
          not seam and not sharp, f'seam={sorted(seam)} sharp={sorted(sharp)}')

    # 开放曲线不检测虚拟闭合边
    tri = [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0)]
    at_open, _q = PF.insert_at(tri, 50.0, 50.0, cyclic=False)
    at_closed, _q2 = PF.insert_at(tri, 50.0, 50.0, cyclic=True)
    check('开放曲线不命中虚拟闭合边', at_open != 2, str(at_open))
    check('闭合曲线仍命中闭合边', at_closed == 2, str(at_closed))

    # 空轮廓 _start → CANCELLED
    c0 = bpy.data.curves.new('fixEmptyProf', 'CURVE')
    ob0 = bpy.data.objects.new('fixEmptyProf', c0)
    bpy.context.scene.collection.objects.link(ob0)
    fake = SimpleNamespace(prof=None, _closed=False,
                           report=lambda *a, **k: None)
    fake._splines = lambda: list(ob0.data.splines)
    rr = E._start(fake, None, ob0)
    check('空轮廓 _start 返回 CANCELLED', rr == {'CANCELLED'}, str(rr))
    check('空轮廓 _start 已标记 _closed', fake._closed is True)

    # 框选 _marquee_cur 生命周期
    cleanup(bpy, 'fixMarq')
    op, ob = make_op(bpy, PF, [base5], name='fixMarq')
    op.sel = []
    op.marquee = (10.0, 10.0)
    op._marquee_cur = None
    E._modal(op, ctx, ev('MOUSEMOVE', x=40, y=50))
    check('框选拖动更新 _marquee_cur', op._marquee_cur == (40, 50),
          str(op._marquee_cur))
    E._modal(op, ctx, ev('LEFTMOUSE', 'RELEASE', x=40, y=50))
    check('框选结束 _marquee_cur 清空', op._marquee_cur is None,
          str(op._marquee_cur))

    # 双击删点的选中集索引前移
    cleanup(bpy, 'fixDbl')
    op, ob = make_op(bpy, PF, [base5], name='fixDbl')
    box = PF.frames_layout(800, 1, 1.0)[0]
    pts = PF.spline_pts(ob.data.splines[0], box, op.fit)
    px, py = pts[1]
    op.clicks.last = ['LEFTMOUSE', time.perf_counter(), px, py, True]
    op.sel = [(0, 2), (0, 3)]
    op.hist = []
    E._modal(op, ctx, ev('LEFTMOUSE', 'PRESS', x=px, y=py))
    check('双击删点后点数 -1', counts(ob) == [4], str(counts(ob)))
    check('双击删点后选中索引前移',
          op.sel == [(0, 1), (0, 2)], str(op.sel))
    check('双击删点前压入了快照', len(op.hist) == 1, str(len(op.hist)))

    # 单点次级 spline 双击删除也压快照
    cleanup(bpy, 'fixDbl2')
    op, ob = make_op(bpy, PF, [base5, [(0.0, 0.5)]], name='fixDbl2')
    box = PF.frames_layout(800, 1, 1.0)[0]
    p1 = PF.spline_pts(ob.data.splines[1], box, op.fit)[0]
    op.clicks.last = ['LEFTMOUSE', time.perf_counter(), p1[0], p1[1], True]
    op.hist = []
    E._modal(op, ctx, ev('LEFTMOUSE', 'PRESS', x=p1[0], y=p1[1]))
    check('单点次 spline 双击删空', len(ob.data.splines) == 1, str(counts(ob)))
    check('删空次级 spline 前压入快照', len(op.hist) == 1, str(len(op.hist)))

    # ============================================================ B5 实例化
    P('\n=== B5) 实例化轮廓：hc_uid / active / 交互状态 ===')
    cleanup(bpy, 'fixInst')
    pc = bpy.data.curves.new('fixInstProf', 'CURVE')
    pc.dimensions = '2D'
    sp = pc.splines.new('POLY')
    sp.points.add(2)
    for i, (x, y) in enumerate(((-0.1, 0.1), (0.1, 0.1), (0.0, -0.1))):
        sp.points[i].co = (x, y, 0, 1)
    sp.use_cyclic_u = True
    prof = bpy.data.objects.new('fixInstProf', pc)
    bpy.context.scene.collection.objects.link(prof)
    prof['hc_profile'] = 1
    prof[MK.CURVE_UID] = 'fixInstProf#1'

    inst_curves = []
    for k in range(2):
        c = bpy.data.curves.new(f'fixInstCurve{k}', 'CURVE')
        c.dimensions = '3D'
        s = c.splines.new('POLY')
        s.points.add(2)
        for i in range(3):
            s.points[i].co = (0.3 * k, 0, i * 0.5, 1)
        c.bevel_mode = 'OBJECT'
        c.bevel_object = prof
        o = bpy.data.objects.new(f'fixInstCurve{k}', c)
        bpy.context.scene.collection.objects.link(o)
        inst_curves.append(o)

    check('倒角来源的共享曲线计数为 2',
          len(PR.curves_using_profile(prof)) == 2,
          str([o.name for o in PR.curves_using_profile(prof)]))

    new_prof = PR.instance_profile(prof, inst_curves[0])
    check('实例化返回新轮廓', new_prof is not None)
    if new_prof is not None:
        check('新轮廓不继承 hc_uid',
              MK.CURVE_UID not in new_prof.keys(),
              str(new_prof.keys()))
        check('原轮廓仍保留自己的 hc_uid',
              prof.get(MK.CURVE_UID) == 'fixInstProf#1')
        check('曲线0 已改用新轮廓',
              PR.profile_source(inst_curves[0])[0] is new_prof)
        check('曲线1 仍用原轮廓',
              PR.profile_source(inst_curves[1])[0] is prof)

    # 帧编辑器未开时实例化：保持 curve 为 active
    cleanup(bpy, 'fixExcl')
    pcol = bpy.data.collections.new('fixExclColl')
    bpy.context.scene.collection.children.link(pcol)
    pc2 = bpy.data.curves.new('fixExclProf', 'CURVE')
    pc2.dimensions = '2D'
    sp2 = pc2.splines.new('POLY')
    sp2.points.add(2)
    for i in range(3):
        sp2.points[i].co = (0.1 * i, 0.0, 0, 1)
    prof2 = bpy.data.objects.new('fixExclProf', pc2)
    pcol.objects.link(prof2)
    prof2['hc_profile'] = 1

    excl_curves = []
    for k in range(2):
        c = bpy.data.curves.new(f'fixExclCurve{k}', 'CURVE')
        c.dimensions = '3D'
        s = c.splines.new('POLY')
        s.points.add(2)
        for i in range(3):
            s.points[i].co = (0.3 * k, 0, i * 0.5, 1)
        c.bevel_mode = 'OBJECT'
        c.bevel_object = prof2
        o = bpy.data.objects.new(f'fixExclCurve{k}', c)
        bpy.context.scene.collection.objects.link(o)
        excl_curves.append(o)

    def find_lc(lc, target, path=()):
        here = path + (lc,)
        if lc.collection == target:
            return here
        for ch in lc.children:
            r = find_lc(ch, target, here)
            if r:
                return r
        return None

    vl = bpy.context.view_layer
    chain = find_lc(vl.layer_collection, pcol)
    check('找到轮廓集合的 layer_collection', bool(chain))
    if chain:
        chain[-1].exclude = True
        vl.update()
    check('轮廓集合已排除', bool(chain) and prof2.name not in vl.objects,
          f'in_vl={prof2.name in vl.objects}')

    bpy.ops.object.select_all(action='DESELECT')
    vl.objects.active = excl_curves[0]
    try:
        res = bpy.ops.curve_hair.profile_instance_for_curve(
            profile=prof2.name, curve=excl_curves[0].name)
        inst_ok = res == {'FINISHED'}
        inst_err = str(res)
    except Exception as e:                     # noqa: BLE001
        inst_ok = False
        inst_err = repr(e)
    check('轮廓集合排除时实例化不崩', inst_ok, inst_err)
    check('帧编辑器未开时保持 curve 为活动对象',
          bpy.context.view_layer.objects.active is excl_curves[0],
          str(bpy.context.view_layer.objects.active))
    new2 = PR.profile_source(excl_curves[0])[0]
    check('排除场景下仍成功换了新轮廓',
          new2 is not None and new2 is not prof2,
          new2.name if new2 else None)

    # 帧编辑器运行中实例化：交互状态重置
    from curve_hair import profile_frame as PF2
    p3 = bpy.data.curves.new('fixOpProf', 'CURVE')
    p3.dimensions = '2D'
    s3 = p3.splines.new('POLY')
    s3.points.add(2)
    for i in range(3):
        s3.points[i].co = (0.1 * i, 0.0, 0, 1)
    prof3 = bpy.data.objects.new('fixOpProf', p3)
    bpy.context.scene.collection.objects.link(prof3)
    prof3['hc_profile'] = 1

    op_curves = []
    for k in range(2):
        c = bpy.data.curves.new(f'fixOpCurve{k}', 'CURVE')
        c.dimensions = '3D'
        s = c.splines.new('POLY')
        s.points.add(2)
        for i in range(3):
            s.points[i].co = (0.3 * k, 0, i * 0.5, 1)
        c.bevel_mode = 'OBJECT'
        c.bevel_object = prof3
        o = bpy.data.objects.new(f'fixOpCurve{k}', c)
        bpy.context.scene.collection.objects.link(o)
        op_curves.append(o)

    fake_op = SimpleNamespace(prof=prof3, hist=[1, 2, 3], xform={'mode': 'MOVE'},
                              marquee=(1, 2), _marquee_cur=(3, 4),
                              drag=(0, 0), sel=[(0, 0)], hover=(0, 1),
                              dirty=True, fit=(0, 0, 1), target_curve='',
                              snap0=[], changed=False)
    fake_op._snapshot = lambda: [(0, [], False)]
    fake_op._splines = lambda: list(fake_op.prof.data.splines)
    PF2.STATE['op'] = fake_op
    old_prof = prof3
    try:
        res2 = bpy.ops.curve_hair.profile_instance_for_curve(
            profile=old_prof.name, curve=op_curves[0].name)
        op_ok = res2 == {'FINISHED'}
        op_err = str(res2)
    except Exception as e:                     # noqa: BLE001
        op_ok = False
        op_err = repr(e)
    check('帧编辑器运行中实例化不崩', op_ok, op_err)
    check('切换后 hist 清空', fake_op.hist == [], str(fake_op.hist))
    check('切换后 xform 清空', fake_op.xform is None)
    check('切换后 marquee 清空',
          fake_op.marquee is None and fake_op._marquee_cur is None)
    check('切换后 drag/sel 清空',
          fake_op.drag is None and fake_op.sel == [])
    check('帧编辑器 prof 已切到新轮廓',
          fake_op.prof is not old_prof, fake_op.prof.name)
    PF2.STATE['op'] = None

    # ============================================================ B6
    P('\n=== B6) ensure_in_view_layer / 快照对象排除 ===')
    # 嵌套集合，父集合被排除
    parent = bpy.data.collections.new('fixNestParent')
    child = bpy.data.collections.new('fixNestChild')
    bpy.context.scene.collection.children.link(parent)
    parent.children.link(child)
    pc4 = bpy.data.curves.new('fixNestProf', 'CURVE')
    pc4.dimensions = '2D'
    sp4 = pc4.splines.new('POLY')
    sp4.points.add(2)
    for i in range(3):
        sp4.points[i].co = (0.1 * i, 0.0, 0, 1)
    prof4 = bpy.data.objects.new('fixNestProf', pc4)
    child.objects.link(prof4)

    pchain = find_lc(vl.layer_collection, parent)
    cchain = find_lc(vl.layer_collection, child)
    check('嵌套集合的 layer_collection 存在', bool(pchain) and bool(cchain))
    if pchain:
        pchain[-1].exclude = True
        vl.update()
    check('父集合排除后子对象不可访问', prof4.name not in vl.objects)
    r_ok = PR.ensure_in_view_layer(prof4)
    check('ensure_in_view_layer 解除祖先排除', r_ok is True, str(r_ok))
    check('父集合 exclude 已关闭',
          bool(pchain) and pchain[-1].exclude is False,
          str(pchain[-1].exclude) if pchain else 'none')

    # 快照对象不计入 curves_using_profile
    snap = bpy.data.objects.new('fixSnapCurve', bpy.data.curves.new('fixSnapCurve', 'CURVE'))
    snap.data.dimensions = '3D'
    snap.data.bevel_mode = 'OBJECT'
    snap.data.bevel_object = prof
    snap['hc_snap_of'] = 'someuid'
    bpy.context.scene.collection.objects.link(snap)
    users = PR.curves_using_profile(prof)
    check('curves_using_profile 跳过快照对象',
          all(o is not snap for o in users), str([o.name for o in users]))

    bpy.ops.object.select_all(action='DESELECT')
    vl.objects.active = snap
    obj_sel, prof_sel, _kind = PR.selected_curve_profile(bpy.context)
    check('selected_curve_profile 跳过快照活动对象',
          obj_sel is not snap and prof_sel is None,
          f'{obj_sel} / {prof_sel}')

    # apply_bevel 不再遍历 bpy.data.objects 调 select_get
    import ast
    import inspect
    src_poll = inspect.getsource(PR.CH_OT_haircurve_apply_bevel.poll)
    src_exec = inspect.getsource(PR.CH_OT_haircurve_apply_bevel.execute)
    check('apply_bevel.poll 使用 selected_objects',
          'selected_objects' in src_poll and 'bpy.data.objects' not in src_poll,
          '')
    check('apply_bevel.execute 使用 selected_objects',
          'selected_objects' in src_exec and 'select_get' not in src_exec,
          '')
    # 用 AST 静态检查 set_curve_profile 同时支持两个 socket
    src_set = inspect.getsource(PR.set_curve_profile)
    check('set_curve_profile 支持 Socket_3 / Socket_27',
          'Socket_3' in src_set and 'Socket_27' in src_set
          and 'Curve to Tube' in src_set)

    # ============================================================ B7 panel
    P('\n=== B7) panel.py 算子返回 None ===')

    class NoneRow:
        def __init__(self, sink):
            self._s = sink
            self.enabled = True

        def operator(self, idname, **kw):
            self._s.append(('op', idname))
            return None

        def label(self, text='', icon=''):
            self._s.append(('label', text))

        def separator(self, factor=1.0):
            self._s.append(('sep', ''))

        def row(self, align=False):
            return NoneRow(self._s)

    class NoneLayout(NoneRow):
        def __init__(self):
            self._s = []

    lay = NoneLayout()

    class Self:
        layout = lay

    c5 = bpy.data.curves.new('fixPanelHair', 'CURVE')
    c5.dimensions = '3D'
    s5 = c5.splines.new('POLY')
    s5.points.add(2)
    for i in range(3):
        s5.points[i].co = (0.3, 0, i * 0.5, 1)
    c5.bevel_mode = 'OBJECT'
    c5.bevel_object = prof
    hair5 = bpy.data.objects.new('fixPanelHair', c5)
    bpy.context.scene.collection.objects.link(hair5)
    bpy.ops.object.select_all(action='DESELECT')
    vl.objects.active = hair5
    hair5.select_set(True)

    try:
        PN.CH_PT_profile_tools.draw(Self(), bpy.context)
        drawn = True
        draw_err = ''
    except Exception as e:                     # noqa: BLE001
        drawn = False
        draw_err = repr(e)
    check('算子返回 None 时 panel.draw 不崩', drawn, draw_err)
    ops = [it[1] for it in lay._s if it[0] == 'op']
    P(f'    draw 调用的算子: {ops}')
    check('仍调用了编辑/实例化/热重载算子',
          'curve_hair.edit_curve_profile' in ops
          and 'curve_hair.hot_reload' in ops, str(ops))

    # ---- 收尾
    curve_hair.unregister()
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
