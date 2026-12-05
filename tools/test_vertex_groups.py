"""v0.41.0 轮廓点顶点组验证。

需求：把每个轮廓曲线点扫掠出来的顶点分配到同一个顶点组。
命名：spline{样条序号}_{点序号}，都从 1 开始
  第 1 条 spline 第 1 点 → spline1_1

验证：
  1) 顶点组命名正确（单条 / 多条 spline）
  2) 每个组恰好包含「该点扫掠出的所有顶点」（= 环数）
  3) 每个顶点恰好属于 1 个组（不重不漏）
  4) 带镜像修改器时，所有新顶点也被正确分配（镜像复制的那一半同组）
  5) 带细分修改器时同理

blender -b --factory-startup -P tools/test_vertex_groups.py
"""
import collections
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_vgroups.txt')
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


def build(bpy, MK, prof, mods=()):
    sc = bpy.context.scene
    hc = bpy.data.curves.new('hair', 'CURVE')
    hc.dimensions = '3D'
    hs = hc.splines.new('POLY')
    hs.points.add(3)
    for i, z in enumerate((0.0, 0.5, 1.0, 1.5)):
        hs.points[i].co = (0.3, 0, z, 1)
    hair = bpy.data.objects.new('hair', hc)
    sc.collection.objects.link(hair)

    path = os.path.join(bpy.utils.system_resource('DATAFILES'),
                        'assets', 'nodes', 'geometry_nodes_essentials.blend')
    nm = None
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        ns = [n for n in src.node_groups if 'Curve to Tube' in n]
        if ns:
            nm = ns[0]
            dst.node_groups = [nm]
    ng = bpy.data.node_groups.get(nm)
    m = hair.modifiers.new('Curve to Tube', 'NODES')
    m.node_group = ng
    m.properties.inputs.Socket_4.value = 'Custom'
    m.properties.inputs.Socket_26.value = 'Object'
    m.properties.inputs.Socket_3.value = prof
    m.properties.inputs.Socket_39.value = False
    for kind in mods:
        if kind == 'MIRROR':
            mm = hair.modifiers.new('Mirror', 'MIRROR')
            mm.use_axis[0] = True
        elif kind == 'SUBSURF':
            ss = hair.modifiers.new('Subsurf', 'SUBSURF')
            ss.levels = 1
    return hair


def make_prof(bpy, splines, tag):
    sc = bpy.context.scene
    pc = bpy.data.curves.new(f'prof_{tag}', 'CURVE')
    pc.dimensions = '2D'
    for pts, cyc in splines:
        s = pc.splines.new('POLY')
        s.points.add(max(0, len(pts) - 1))
        for i, (x, y) in enumerate(pts):
            s.points[i].co = (x, y, 0, 1)
        s.use_cyclic_u = cyc
    prof = bpy.data.objects.new(f'prof_{tag}', pc)
    sc.collection.objects.link(prof)
    return prof


def cleanup(bpy, objs):
    for o in objs:
        if o is not None and o.name in bpy.data.objects:
            d = o.data
            bpy.data.objects.remove(o, do_unlink=True)
            if d is not None and d.users == 0:
                try:
                    if hasattr(d, 'splines'):
                        bpy.data.curves.remove(d)
                    else:
                        bpy.data.meshes.remove(d)
                except Exception:
                    pass


def run(bpy, MK, PF, splines, mods, tag):
    """直接跑真实的「转为网格」算子，检查产出的网格对象上的顶点组。"""
    P(f'===== {tag}')
    lens = [len(p) for p, _c in splines]
    prof = make_prof(bpy, splines, tag.replace(' ', '_'))
    hair = build(bpy, MK, prof, mods)
    try:
        bpy.context.view_layer.objects.active = hair
        hair.select_set(True)
        res = bpy.ops.curve_hair.c2t_bake_marked()
        check(f'{tag} · 算子 FINISHED', res == {'FINISHED'}, str(res))
        tgt = bpy.context.view_layer.objects.active
        if tgt is None or tgt.type != 'MESH':
            check(f'{tag} · 生成了网格对象', False, '未生成')
            return
        me_f = tgt.data
        P(f'  网格 {tgt.name}: 顶点 {len(me_f.vertices)}, 组数 {len(tgt.vertex_groups)}')
        P(f'  组名: {[g.name for g in tgt.vertex_groups]}')

        expected = []
        for si, n in enumerate(lens):
            for j in range(n):
                expected.append(f'spline{si + 1}_{j + 1}')
        got = [g.name for g in tgt.vertex_groups]

        if 'SUBSURF' in mods:
            # v0.42.0：细分不再求值，而是搬到网格对象上保留为可调修改器，
            # 所以顶点组依然精确（各点 = 环数，细分之前）。
            check(f'{tag} · 细分时也建组（细分搬到对象上）',
                  got == expected, f'实际 {got[:4]}… 期望 {expected[:4]}…')
            subs = [m for m in tgt.modifiers if m.type == 'SUBSURF']
            check(f'{tag} · 网格上保留细分修改器', len(subs) == 1,
                  str([(m.name, m.type) for m in tgt.modifiers]))
            if subs:
                check(f'{tag} · 细分参数一致（levels）',
                      subs[0].levels == 1, str(subs[0].levels))
            check(f'{tag} · 网格没有残留镜像/几何节点修改器',
                  all(m.type == 'SUBSURF' for m in tgt.modifiers),
                  str([m.type for m in tgt.modifiers]))

        check(f'{tag} · 命名规则 splineN_M', got == expected,
              f'实际 {got[:4]}… 期望 {expected[:4]}…')

        # 每个顶点属于几个组
        per_v = collections.Counter()
        by_group = collections.Counter()
        for v in me_f.vertices:
            n_grp = 0
            for ge in v.groups:
                if ge.weight > 0:
                    n_grp += 1
                    by_group[tgt.vertex_groups[ge.group].name] += 1
            per_v[n_grp] += 1
        P(f'  顶点归属: {dict(sorted(per_v.items()))}')
        P(f'  各组顶点数: {[by_group.get(nm2, 0) for nm2 in expected]}')

        check(f'{tag} · 每个顶点恰好属于 1 个组',
              set(per_v.keys()) == {1}, str(dict(per_v)))

        counts = [by_group.get(nm2, 0) for nm2 in expected]
        check(f'{tag} · 每组都有顶点（无空组）', all(c > 0 for c in counts), str(counts))
        check(f'{tag} · 各组顶点数相等（分布均匀）',
              len(set(counts)) == 1, str(counts))
        cleanup(bpy, [tgt])
    finally:
        cleanup(bpy, [hair, prof])


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import marks as MK
    from curve_hair import profile_frame as PF

    tri = [(0.1, 0.0), (0.0, 0.1), (-0.1, 0.0), (0.0, -0.1)]
    six = [(0.1, 0.0), (0.07, 0.07), (0.0, 0.1),
           (-0.07, 0.07), (-0.1, 0.0), (0.0, -0.1)]

    run(bpy, MK, PF, [(tri, True)], [], '单条4点')
    run(bpy, MK, PF, [(six, True)], [], '单条6点')
    run(bpy, MK, PF, [(tri, True), ([(0.2, 0.2), (0.25, 0.2)], False)],
        [], '4+2 两条spline')
    run(bpy, MK, PF, [(tri, True)], ['MIRROR'], '单条4点+镜像')
    run(bpy, MK, PF, [(tri, True)], ['MIRROR', 'SUBSURF'], '单条4点+镜像+细分')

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
