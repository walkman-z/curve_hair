"""v0.29.0 镜像修改器下的标记验证。

场景：
  1) 无镜像（基线）—— 不能回归
  2) 曲线在镜像平面一侧（对称镜像，单纯翻倍）
  3) 曲线穿过镜像平面 + merge 0.5（顶点被合并，索引差判据失效）
  4) 镜像在 C&T 之前
每种都检查：标记列覆盖所有纵边、锐边/缝合边各占一整列、无横向边被误标。

blender -b --factory-startup -P tools/test_mirror.py
"""
import collections
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_mirror.txt')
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
    N = 3

    pc = bpy.data.curves.new('profM', 'CURVE')
    pc.dimensions = '2D'
    sp = pc.splines.new('POLY'); sp.points.add(2)
    for i, (x, y) in enumerate(((-0.1, 0.1), (0.1, 0.1), (0.0, -0.1))):
        sp.points[i].co = (x, y, 0, 1)
    sp.use_cyclic_u = True
    prof = bpy.data.objects.new('profM', pc)
    sc.collection.objects.link(prof)
    MK.set_marks(prof, {0}, {1})        # 点0 缝合, 点1 锐边

    def build(xs):
        c = bpy.data.curves.new('hairM', 'CURVE')
        c.dimensions = '3D'
        s = c.splines.new('POLY'); s.points.add(len(xs) - 1)
        for i, (x, z) in enumerate(xs):
            s.points[i].co = (x, 0, z, 1)
        c.bevel_mode = 'OBJECT'
        c.bevel_object = prof
        ob = bpy.data.objects.new('hairM', c)
        sc.collection.objects.link(ob)
        return ob

    def run(tag, xs, mirror=None, expect_full=True):
        hair = build(xs)
        if mirror:
            m = hair.modifiers.new('Mirror', 'MIRROR')
            m.use_axis[0] = True
            m.use_axis[1] = False
            m.use_axis[2] = False
            if mirror.get('merge_threshold') is not None:
                m.merge_threshold = mirror['merge_threshold']
            if mirror.get('_first'):
                hair.modifiers.move(hair.modifiers.find('Mirror'), 0)
        bpy.context.view_layer.objects.active = hair
        hair.select_set(True)
        res = bpy.ops.curve_hair.c2t_bake_marked()
        tgt = bpy.context.view_layer.objects.active
        me = tgt.data
        n_sharp = sum(1 for e in me.edges if e.use_edge_sharp)
        n_seam = sum(1 for e in me.edges if e.use_seam)
        # UV 判定出的纵边总数（真值）
        vmap = MK._uv_vertex_map(me)
        truth = MK._uv_vertical_edges(me, vmap)
        per_col = collections.Counter()
        for e, v in truth:
            per_col[round(v * N) % N] += 1
        P('')
        P(f'=== {tag}')
        P(f'  顶点 {len(me.vertices)} 边 {len(me.edges)} | 标记: 锐边 {n_sharp} 缝合边 {n_seam}')
        P(f'  UV 纵边真值: {len(truth)} 条，按列 {dict(sorted(per_col.items()))}')
        check(f'{tag} · 算子 FINISHED', res == {'FINISHED'}, str(res))
        if not expect_full:
            return
        # 每条被标记的边都必须是纵边（用 edge.index，不能用 id()）
        vset = {e.index for e, _v in truth}
        bad = sum(1 for e in me.edges
                  if (e.use_edge_sharp or e.use_seam) and e.index not in vset)
        check(f'{tag} · 没有横向边被误标', bad == 0, f'误标 {bad} 条')
        # 锐边 = 点1 → 列 N-1-1 = 1；缝合边 = 点0 → 列 N-1-0 = 2
        sharp_cols = collections.Counter()
        seam_cols = collections.Counter()
        for e, v in truth:
            col = round(v * N) % N
            if e.use_edge_sharp:
                sharp_cols[col] += 1
            if e.use_seam:
                seam_cols[col] += 1
        P(f'  实际锐边按列 {dict(sharp_cols)} | 缝合边按列 {dict(seam_cols)}')
        check(f'{tag} · 锐边整列（列1 = 点1，正序映射）',
              set(sharp_cols) == {1} and sharp_cols[1] == per_col[1],
              f'{dict(sharp_cols)} vs 列1 应 {per_col[1]} 条')
        check(f'{tag} · 缝合边整列（列0 = 点0，正序映射）',
              set(seam_cols) == {0} and seam_cols[0] == per_col[0],
              f'{dict(seam_cols)} vs 列0 应 {per_col[0]} 条')

    # 1) 基线
    run('基线（无镜像）', [(0.3, 0.0), (0.28, 0.5), (0.22, 1.0), (0.15, 1.5)])
    # 2) 一侧 → 镜像对称
    run('镜像（曲线在一侧）', [(0.3, 0.0), (0.28, 0.5), (0.22, 1.0), (0.15, 1.5)],
        {})
    # 3) 穿过平面 + merge（索引法会漏边）
    run('镜像 + 穿过平面 + merge 0.5', [(-0.3, 0.0), (-0.1, 0.5), (0.1, 1.0), (0.3, 1.5)],
        {'merge_threshold': 0.5})
    # 4) 镜像在 C&T 之前
    run('镜像在倒角之前', [(0.3, 0.0), (0.28, 0.5), (0.22, 1.0), (0.15, 1.5)],
        {'_first': True})

    curve_hair.unregister()


try:
    main()
except Exception as e:
    import traceback
    P('EXCEPTION', repr(e)); P(traceback.format_exc())
finally:
    P('')
    P(f'RESULT {ok[0]} passed, {fail[0]} failed')
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write('\n'.join(L))
