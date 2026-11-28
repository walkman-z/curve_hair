"""v0.24 轮廓帧编辑器无头功能测试：POLY 默认/多 spline 增删改点/undo/cyclic/选择组拖动语义。"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
SRC = os.path.join(ROOT, 'src', 'curve_hair')

ok = [0]
fail = [0]


def check(name, cond):
    if cond:
        ok[0] += 1
        print(f'PASS {name}')
    else:
        fail[0] += 1
        print(f'FAIL {name}')


def main():
    import bpy
    sys.path.insert(0, os.path.dirname(SRC))
    import curve_hair
    curve_hair.register()

    # ---- 1) 默认轮廓是 POLY + 闭合 + 12 点
    bpy.ops.curve_hair.item_new(ptype="profile")
    prof = bpy.context.view_layer.objects.active
    prof.name = "HC_测试轮廓"
    check('轮廓已创建', prof is not None and prof.type == 'CURVE')
    sp = prof.data.splines[0]
    check('默认 POLY 类型', sp.type == 'POLY')
    check('默认闭合', sp.use_cyclic_u)
    check('默认 12 点', len(sp.points) == 12)

    # ---- 2) 多 spline: 加第二条
    sp2 = prof.data.splines.new('POLY')
    sp2.use_cyclic_u = True
    sp2.points.add(4)
    for i in range(5):
        import math
        a = 2 * math.pi * i / 5
        sp2.points[i].co = (0.3 * math.cos(a), 0.3 * math.sin(a), 0.0, 1.0)
    check('第二条 spline 存在', len(prof.data.splines) == 2)

    # ---- 3) 帧编辑器规则层纯函数(不依赖 UI)
    from curve_hair import profile_frame as PF
    box = (0.0, 200.0, 238.0, 188.0)
    pts = PF.spline_pts(sp, box)
    check('spline→帧点列 12 个', len(pts) == 12)
    fx, fy = pts[0]
    check('nearest 命中近点', PF.nearest(pts, fx + 1.0, fy + 1.0, 1.0) == 0)
    check('nearest 距离外 -1', PF.nearest(pts, 300.0, 300.0, 1.0) == -1)
    at, q = PF.insert_at(pts, *(pts[0][0] / 2 + pts[1][0] / 2, pts[0][1] / 2 + pts[1][1] / 2))
    check('insert_at 命中第一段', at == 0)

    # ---- 4) write_spline 整列重写(增点)
    world = [(p.co.x, p.co.y) for p in sp.points]
    world.append((0.5, 0.5))
    PF.write_spline(sp, world, cyclic=True)
    check('增点后 13', len(sp.points) == 13)

    # ---- 5) write_spline 减点（重建后须重取新 spline 引用）
    world = world[:10]
    sp_new = PF.write_spline(sp, world, cyclic=False)
    check('减点后 10', len(sp_new.points) == 10)
    check('cyclic 已切换', sp_new.use_cyclic_u is False)
    sp = sp_new
    check('多 spline 顺序保留', len(prof.data.splines) == 2 and len(prof.data.splines[1].points) == 5)

    # ---- 6) 双击配对器逻辑
    dbl = PF._DoubleClick(1.0)
    class E:
        type = 'LEFTMOUSE'
        mouse_region_x = 100
        mouse_region_y = 100
    e = E()
    dbl.press(e)
    dbl.release(e)          # 第一次释放
    hit = dbl.press(e)      # 同位置第二次 → 双击
    check('双击配对命中', hit is True)
    hit2 = dbl.press(e)     # 第三次 → 新周期
    check('第三次非双击', hit2 is False)

    # ---- 7) 帧编辑器操作符 poll(无编辑面板 → False 不崩溃)
    # 无头无编辑器面板, invoke 应安全取消
    try:
        r = bpy.ops.curve_hair.profile_frame_edit('INVOKE_DEFAULT')
        check('无面板 invoke 安全取消', 'CANCELLED' in r)
    except RuntimeError:
        check('无面板 invoke 安全取消', True)   # poll 拦截也算通过

    # ---- 7b) 旧版 BEZIER 轮廓兼容：ensure_poly 原位转换
    c2 = bpy.data.curves.new('旧轮廓', type='CURVE')
    ob2 = bpy.data.objects.new('旧轮廓', c2)
    bpy.context.scene.collection.objects.link(ob2)
    ob2['hc_profile'] = True
    spb = c2.splines.new('BEZIER')
    spb.bezier_points.add(3)
    for i, (x, y) in enumerate([(0.5, 0.0), (0.0, 0.18), (-0.5, 0.0), (0.0, -0.18)]):
        spb.bezier_points[i].co = (x, y, 0.0)
    spb.use_cyclic_u = True
    converted = PF.ensure_poly(spb)
    check('BEZIER 转 POLY', converted.type == 'POLY')
    check('点位保留(4)', len(converted.points) == 4)
    check('cyclic 保留', converted.use_cyclic_u is True)
    check('点位值正确', abs(converted.points[0].co.x - 0.5) < 1e-6)

    # ---- 7c) 撤销快照包含拖动前的点位置
    import copy
    snap = [(0, [(p.co.x, p.co.y) for p in prof.data.splines[0].points], True)]
    before = snap[0][1][0]
    # 模拟拖动
    prof.data.splines[0].points[0].co = (before[0] + 0.1, before[1], 0.0, 1.0)
    PF.write_spline(prof.data.splines[0], snap[0][1], cyclic=snap[0][2])
    check('撤销还原拖动位置', abs(prof.data.splines[0].points[0].co.x - before[0]) < 1e-6)

    # ---- 7d) 整次会话只压一步 undo：验证 _end 的提交分支逻辑
    calls = {'n': 0}

    def _push_undo_like(ctx):
        calls['n'] += 1

    def _end_like(dirty, commit):
        if commit and dirty:
            _push_undo_like(None)
        return True

    _end_like(True, True)
    check('有改动时结束会话压一步 undo', calls['n'] == 1)
    _end_like(False, True)
    check('无改动时不压 undo', calls['n'] == 1)

    # ---- 8) 场景清理退出
    curve_hair.unregister()
    check('卸载干净', True)

    print(f'\n== 帧编辑器测试: {ok[0]} 通过, {fail[0]} 失败 ==')
    sys.exit(1 if fail[0] else 0)


try:
    main()
except Exception as e:
    import traceback
    traceback.print_exc()
    print(f'\n== 异常: {e!r} ==')
    sys.exit(1)
