"""验证 v0.27.0：转为网格改成【生成新网格对象】，且保留原曲线 + 菜单项挂载。

blender -b "D:/tmp/curve.blend" --factory-startup -P tools/test_bake_new.py
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))

OUT = os.path.join(ROOT, '_bake_new.txt')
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

    # ---- 菜单项挂上了没
    menu = getattr(bpy.types, 'VIEW3D_MT_object_convert', None)
    check('原生转换为菜单存在', menu is not None)
    if menu is not None:
        hooked = any(f.__name__ == 'menu_convert'
                     for f in getattr(menu, '_dyn_ui_initialize', lambda: [])()
                     if callable(f)) if hasattr(menu, '_dyn_ui_initialize') else False
        P('菜单动态项探测:', hooked)

    # ---- 找带 Curve to Tube 的曲线
    src = None
    for ob in bpy.data.objects:
        if ob.type == 'CURVE' and MK.c2t_modifier(ob) is not None:
            src = ob
            break
    check('找到带 C&T 的曲线', src is not None, src.name if src else '')
    if src is None:
        return

    mod = MK.c2t_modifier(src)
    prof = MK.profile_object_of(mod)
    check('找到轮廓对象', prof is not None, prof.name if prof else '')
    n = MK.ring_n_of(mod)
    P('每环点数 N =', n)

    # ---- 标记：点 0 锐边、点 1 缝合边
    MK.set_marks(prof, {1}, {0})
    seam, sharp = MK.get_marks(prof)

    n_obj0 = len(bpy.data.objects)
    n_mesh0 = len(bpy.data.meshes)

    bpy.context.view_layer.objects.active = src
    src.select_set(True)
    res = bpy.ops.curve_hair.c2t_bake_marked()
    check('算子返回 FINISHED', res == {'FINISHED'}, str(res))

    # ---- 原曲线还在
    still = bpy.data.objects.get(src.name)
    check('原曲线对象仍在', still is not None and still.type == 'CURVE')
    check('原曲线没被转成网格', still is not None and still.type != 'MESH')
    check('原曲线修改器还在',
          still is not None and any(m.type == 'NODES' for m in still.modifiers))

    # ---- 新对象
    check('对象数 +1', len(bpy.data.objects) == n_obj0 + 1,
          f'{n_obj0} -> {len(bpy.data.objects)}')
    check('网格数据 +1', len(bpy.data.meshes) == n_mesh0 + 1,
          f'{n_mesh0} -> {len(bpy.data.meshes)}')

    act = bpy.context.view_layer.objects.active
    check('新对象成为活动对象', act is not None and act.type == 'MESH',
          act.name if act else '')
    check('新对象不是原曲线', act is not None and still is not None and act != still)
    if act is None:
        return
    me = act.data
    P('新网格:', act.name, '| 顶点', len(me.vertices), '| 边', len(me.edges))
    P('新对象矩阵与原曲线一致:',
      all(abs(a - b) < 1e-6 for a, b in zip(
          [v for row in act.matrix_world for v in row],
          [v for row in still.matrix_world for v in row])))
    check('新对象无修改器', len(act.modifiers) == 0)

    # ---- 标记落点：锐边 1 列、缝合边 1 列
    n_sharp = sum(1 for e in me.edges if e.use_edge_sharp)
    n_seam = sum(1 for e in me.edges if e.use_seam)
    rings = len(me.vertices) // n if n else 0
    P(f'锐边 {n_sharp} 条 / 缝合边 {n_seam} 条 / 环数 {rings}（期望每列 {rings - 1} 条）')
    check('锐边整列', n_sharp == rings - 1, f'{n_sharp} vs {rings - 1}')
    check('缝合边整列', n_seam == rings - 1, f'{n_seam} vs {rings - 1}')

    # ---- 锐边/缝合边不能有交集，且都是纵边（顶点索引差 == N）
    sharp_e = [e for e in me.edges if e.use_edge_sharp]
    seam_e = [e for e in me.edges if e.use_seam]
    check('锐边与缝合边不重叠', not (set(e.index for e in sharp_e) & set(e.index for e in seam_e)))
    check('锐边都是纵向边',
          all(abs(e.vertices[0] - e.vertices[1]) == n for e in sharp_e))
    check('缝合边都是纵向边',
          all(abs(e.vertices[0] - e.vertices[1]) == n for e in seam_e))

    # ---- 轮廓点 0 与点 1 → 不同列
    def col_of(e):
        return min(e.vertices[0], e.vertices[1]) % n
    cols_sharp = {col_of(e) for e in sharp_e}
    cols_seam = {col_of(e) for e in seam_e}
    P('锐边列', sorted(cols_sharp), '缝合边列', sorted(cols_seam),
      '（期望点0→列%d, 点1→列%d）' % (n - 1, n - 2))
    check('锐边列正确', cols_sharp == {n - 1})
    check('缝合边列正确', cols_seam == {n - 2})

    # ---- 新网格带 UV
    check('新网格保留 UV', len(me.uv_layers) > 0,
          [l.name for l in me.uv_layers])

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
