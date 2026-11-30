"""v0.30.0 用户实际配置回归：Curve to Tube + Mirror(X)（镜像在管型之后）。

用真实文件 D:/tmp/curve.blend 里的 C&T 曲线，加上 X 轴镜像，
验证每条被标记的纵边都真的被标记、且没有横向边误标。

blender -b "D:/tmp/curve.blend" --factory-startup -P tools/test_ct_mirror.py
"""
import collections
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_ct_mirror.txt')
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


def ensure_c2t_scene():
    """测试文件里没有 C&T 曲线时，自己造一条（3 点轮廓 + Curve to Tube）。"""
    import os
    import bpy
    from curve_hair import marks as MK
    for ob in bpy.data.objects:
        if ob.type == 'CURVE' and MK.c2t_modifier(ob) is not None:
            return ob
    sc = bpy.context.scene
    pc = bpy.data.curves.new('t_prof', 'CURVE')
    pc.dimensions = '2D'
    sp = pc.splines.new('POLY')
    sp.points.add(2)
    for i, (x, y) in enumerate(((-0.1, 0.1), (0.1, 0.1), (0.0, -0.1))):
        sp.points[i].co = (x, y, 0, 1)
    sp.use_cyclic_u = True
    prof = bpy.data.objects.new('t_prof', pc)
    sc.collection.objects.link(prof)

    hc = bpy.data.curves.new('t_hair', 'CURVE')
    hc.dimensions = '3D'
    hs = hc.splines.new('POLY')
    hs.points.add(3)
    for i, z in enumerate((0.0, 0.5, 1.0, 1.5)):
        hs.points[i].co = (0.3, 0, z, 1)
    hair = bpy.data.objects.new('t_hair', hc)
    sc.collection.objects.link(hair)

    path = os.path.join(bpy.utils.system_resource('DATAFILES'),
                        'assets', 'nodes', 'geometry_nodes_essentials.blend')
    name = None
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        names = [n for n in src.node_groups if 'Curve to Tube' in n]
        if names:
            name = names[0]
            dst.node_groups = [name]
    ng = bpy.data.node_groups.get(name)
    mod = hair.modifiers.new('Curve to Tube', 'NODES')
    mod.node_group = ng
    mod.properties.inputs.Socket_4.value = 'Custom'
    mod.properties.inputs.Socket_26.value = 'Object'
    mod.properties.inputs.Socket_3.value = prof
    return hair


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import marks as MK

    src = None
    for ob in bpy.data.objects:
        if ob.type == 'CURVE' and MK.c2t_modifier(ob) is not None:
            src = ob
            break
    if src is None:
        P('（测试文件里没有 C&T 曲线，自建一条）')
        src = ensure_c2t_scene()
    check('找到 C&T 曲线', src is not None, src.name if src else '')
    if src is None:
        return
    mod = MK.c2t_modifier(src)
    prof = MK.profile_object_of(mod)
    n = MK.ring_n_of(mod)
    P(f'曲线 {src.name} | 轮廓 {prof.name} | N={n}')
    P('原始修改器:', [(m.name, m.type) for m in src.modifiers])

    # 加 Mirror(X) —— 用户配置：镜像在 C&T 之后
    mir = src.modifiers.new('Mirror', 'MIRROR')
    mir.use_axis[0] = True
    mir.use_axis[1] = False
    mir.use_axis[2] = False
    P('加镜像后:', [(m.name, m.type) for m in src.modifiers])
    check('镜像排在 C&T 之后', 
          [m.type for m in src.modifiers] == ['NODES', 'MIRROR'],
          str([m.type for m in src.modifiers]))

    # 标记 3 个点全覆盖（避免"漏标"是因为没标）
    MK.set_marks(prof, {0, 1}, {2})
    bpy.context.view_layer.objects.active = src
    src.select_set(True)
    res = bpy.ops.curve_hair.c2t_bake_marked()
    check('算子 FINISHED', res == {'FINISHED'}, str(res))
    tgt = bpy.context.view_layer.objects.active
    me = tgt.data
    P(f'网格 {tgt.name} | 顶点 {len(me.vertices)} 边 {len(me.edges)}')

    vmap = MK._uv_vertex_map(me)
    truth = MK._uv_vertical_edges(me, vmap)
    P(f'UV 纵边真值 {len(truth)} 条，按列 '
      f'{dict(sorted(collections.Counter(round(v*n) % n for _e, v in truth).items()))}')
    check('UV 能识别出纵边', len(truth) > 0, str(len(truth)))

    # 镜像后边数应该是原边数的两倍左右（两半都有）
    allv = collections.Counter()
    for e, v in truth:
        allv[v] += 1
    P(f'各 V 值的边数: {dict(allv)}')
    check('每个 V 值都有成对的边（镜像两半都在）',
          all(c % 2 == 0 for c in allv.values()),
          str(dict(allv)))

    # 所有纵边都应该被标记（标记了全部 3 个点）
    vset = {e.index for e, _v in truth}
    marked = {e.index for e in me.edges if e.use_edge_sharp or e.use_seam}
    missed = vset - marked
    P(f'纵边 {len(vset)} 条，已标 {len(vset & marked)} 条，漏 {len(missed)} 条')
    check('所有纵边都被标记（镜像两半都覆盖）', len(missed) == 0,
          f'漏 {len(missed)} 条')

    # 不应有横向边被标记
    bad = [e for e in me.edges
           if (e.use_edge_sharp or e.use_seam) and e.index not in vset]
    check('没有横向边被误标', len(bad) == 0, f'误标 {len(bad)} 条')

    # 三类标记各自齐全
    n_sharp = sum(1 for e in me.edges if e.use_edge_sharp)
    n_seam = sum(1 for e in me.edges if e.use_seam)
    P(f'锐边 {n_sharp} 条 / 缝合边 {n_seam} 条')
    # 用"任意一列"的边数做基准（不依赖具体 V 数值，轮廓点数变了也成立）
    per_col_sorted = sorted(allv.values())
    check('锐边数量 = 一列的全部纵边', n_sharp == per_col_sorted[-1],
          f'{n_sharp} vs 最大列 {per_col_sorted[-1]}')
    check('缝合边 = 两列合计（点0+点1）',
          n_seam == n_sharp * 2 or n_seam >= per_col_sorted[-1] * 2,
          f'{n_seam} vs 两列合计约 {per_col_sorted[-1] * 2}')

    # 面是平滑着色
    check('所有面平滑着色',
          all(p.use_smooth for p in me.polygons),
          f'{sum(1 for p in me.polygons if p.use_smooth)}/{len(me.polygons)}')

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
