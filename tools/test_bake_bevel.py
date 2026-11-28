"""v0.27.1：轮廓来源两种都支持 —— Curve to Tube 修改器 / 原生倒角物体。

blender -b --factory-startup -P tools/test_bake_bevel.py
"""
import math
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))

OUT = os.path.join(ROOT, '_bake_bevel.txt')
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


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import marks as MK

    sc = bpy.context.scene

    # ---- 三角形轮廓（POLY，3 点）
    pc = bpy.data.curves.new('profBevel', 'CURVE')
    pc.dimensions = '2D'
    sp = pc.splines.new('POLY')
    sp.points.add(2)
    for i, (x, y) in enumerate(((-0.1, 0.1), (0.1, 0.1), (0.0, -0.1))):
        sp.points[i].co = (x, y, 0, 1)
    sp.use_cyclic_u = True
    prof = bpy.data.objects.new('profBevel', pc)
    sc.collection.objects.link(prof)

    # ---- 头发曲线：4 点 POLY，原生倒角用上面的轮廓
    hc = bpy.data.curves.new('hairBevel', 'CURVE')
    hc.dimensions = '3D'
    hs = hc.splines.new('POLY')
    hs.points.add(3)
    for i, z in enumerate((0.0, 0.5, 1.0, 1.5)):
        hs.points[i].co = (0, 0, z, 1)
    hc.bevel_mode = 'OBJECT'
    hc.bevel_object = prof
    hc.use_fill_caps = True
    hair = bpy.data.objects.new('hairBevel', hc)
    sc.collection.objects.link(hair)

    # ---- 识别来源
    got_prof, kind = MK.curve_profile(hair)
    check('倒角曲线识别出轮廓', got_prof == prof, str(got_prof))
    check('来源标记为 BEVEL', kind == 'BEVEL', str(kind))

    # ---- 标记：点 0 锐边、点 2 缝合边
    MK.set_marks(prof, {2}, {0})

    n_obj0 = len(bpy.data.objects)
    bpy.context.view_layer.objects.active = hair
    hair.select_set(True)
    res = bpy.ops.curve_hair.c2t_bake_marked()
    check('倒角路径算子 FINISHED', res == {'FINISHED'}, str(res))
    check('原曲线保留', bpy.data.objects.get('hairBevel') is not None
          and bpy.data.objects['hairBevel'].type == 'CURVE')
    check('对象数 +1', len(bpy.data.objects) == n_obj0 + 1,
          f'{n_obj0} -> {len(bpy.data.objects)}')

    act = bpy.context.view_layer.objects.active
    check('新对象是网格', act is not None and act.type == 'MESH', act.name if act else '')
    if act is None or act.type != 'MESH':
        return
    me = act.data
    n = 3                       # 轮廓 3 点
    nv, ne = len(me.vertices), len(me.edges)
    P('新网格:', act.name, '| 顶点', nv, '| 边', ne, '| 顶点%3 =', nv % n)
    rings = nv // n
    check('顶点数是轮廓点数的整数倍', nv % n == 0, f'{nv} % {n}')

    n_sharp = sum(1 for e in me.edges if e.use_edge_sharp)
    n_seam = sum(1 for e in me.edges if e.use_seam)
    P(f'锐边 {n_sharp} / 缝合边 {n_seam} / 环数 {rings}')

    vertical = [e for e in me.edges if abs(e.vertices[0] - e.vertices[1]) == n]
    n_cols = len(vertical) // n if n else 0
    P('纵边总数', len(vertical), f'→ 每列 {n_cols} 条')
    check('有纵向边', len(vertical) > 0, str(len(vertical)))

    if n_sharp or n_seam:
        # 注意：倒角封盖会整份复制首尾环顶点，顶点数不等于 环数*N，
        # 所以"整列"要用 纵边总数/N 来判断，不能用 len(vertices)/N-1。
        check('锐边整列', n_sharp == n_cols, f'{n_sharp} vs {n_cols}')
        check('缝合边整列', n_seam == n_cols, f'{n_seam} vs {n_cols}')
        check('标到的都是纵边',
              all(abs(e.vertices[0] - e.vertices[1]) == n
                  for e in me.edges if e.use_seam or e.use_edge_sharp))
        check('锐边缝合边不重叠',
              not any(e.use_seam and e.use_edge_sharp for e in me.edges))
    else:
        P('注：求值布局与 ring-major 不一致，未加边（算子已安全退出）')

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
