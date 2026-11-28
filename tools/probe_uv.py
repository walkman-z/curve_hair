"""探针3：用 UV 判定纵边 —— 验证 V 值与轮廓点号的对应关系，以及镜像后是否稳定。

关键：纵向边两端点 V 相同（沿曲线方向），横向边 U 相同（绕截面方向）。
"""
import collections
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_uv_probe.txt')
L = []


def P(*a):
    s = ' '.join(str(x) for x in a)
    print(s)
    L.append(s)


def vert_uv(me, vmap=None):
    """vertex_index -> (u, v)。同一个顶点可能属于多个 loop（接缝处 UV 不同），
    取第一个出现的不重复 UV。"""
    if vmap is None:
        vmap = {}
    if not me.uv_layers:
        return vmap
    uvl = me.uv_layers[0].data
    for loop in me.loops:
        vi = loop.vertex_index
        uv = uvl[loop.index].uv
        vmap.setdefault(vi, (round(uv[0], 4), round(uv[1], 4)))
    return vmap


def analyze(tag, me, N, colmap_hint=None):
    nv, ne = len(me.vertices), len(me.edges)
    vm = vert_uv(me)
    P('')
    P(f'=== {tag}')
    P(f'  顶点 {nv} 边 {ne} 有UV {bool(me.uv_layers)} 有UV顶点 {len(vm)}/{nv}')
    if not me.uv_layers:
        P('  没有 UV，跳过')
        return
    # 纵边：两端 V 相同且 U 不同
    vert = []
    for e in me.edges:
        a, b = e.vertices
        ua = vm.get(a)
        ub = vm.get(b)
        if ua is None or ub is None:
            continue
        if abs(ua[1] - ub[1]) < 1e-3 and abs(ua[0] - ub[0]) > 1e-4:
            vert.append((e, ua[1], ua[0] < ub[0]))
    P(f'  UV 判定纵边: {len(vert)} 条（索引差法: '
      f'{sum(1 for e in me.edges if abs(e.vertices[0]-e.vertices[1]) == N)} 条）')
    # V 值分布
    vs = collections.Counter(round(v, 4) for _e, v, _f in vert)
    P('  V 值分布:', dict(sorted(vs.items())))
    # V 值 ⨯ 索引列号 对照（只在索引法可信时才有意义）
    cross = collections.defaultdict(collections.Counter)
    for e, v, _f in vert:
        a, b = e.vertices
        col = min(a, b) % N
        cross[round(v, 4)][col] += 1
    P('  V 值 → (min(a,b)%N 列号) 对照:')
    for v in sorted(cross, reverse=True):
        P(f'    V={v}: {dict(sorted(cross[v].items()))}')
    # 看 V 到底对应哪个轮廓点：用原布局的 col → prof_idx = N-1-col
    P('  若列号可靠 → 点号 = N-1-列号：')
    for v in sorted(cross, reverse=True):
        cols = cross[v]
        best = cols.most_common(1)[0][0]
        P(f'    V={v} → 列 {best} → 点 {N - 1 - best}')
    # 反向边比例（U 增大的方向）
    fwd = sum(1 for _e, _v, f in vert if f)
    P(f'  边的 U 方向：正向 {fwd} / 反向 {len(vert) - fwd}')


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    sc = bpy.context.scene
    N = 3

    pc = bpy.data.curves.new('profU', 'CURVE')
    pc.dimensions = '2D'
    sp = pc.splines.new('POLY'); sp.points.add(2)
    for i, (x, y) in enumerate(((-0.1, 0.1), (0.1, 0.1), (0.0, -0.1))):
        sp.points[i].co = (x, y, 0, 1)
    sp.use_cyclic_u = True
    prof = bpy.data.objects.new('profU', pc)
    sc.collection.objects.link(prof)

    hc = bpy.data.curves.new('hairU', 'CURVE')
    hc.dimensions = '3D'
    hs = hc.splines.new('POLY'); hs.points.add(3)
    for i, (x, z) in enumerate(((-0.3, 0.0), (-0.1, 0.5), (0.1, 1.0), (0.3, 1.5))):
        hs.points[i].co = (x, 0, z, 1)
    hc.bevel_mode = 'OBJECT'
    hc.bevel_object = prof
    hair = bpy.data.objects.new('hairU', hc)
    sc.collection.objects.link(hair)

    def get_me():
        dg = bpy.context.evaluated_depsgraph_get()
        return hair.evaluated_get(dg).to_mesh(), hair.evaluated_get(dg)

    me, ev = get_me()
    analyze('基线（无镜像）', me, N)
    ev.to_mesh_clear()

    m = hair.modifiers.new('Mirror', 'MIRROR')
    m.use_axis = (True, False, False)
    me, ev = get_me()
    analyze('镜像（默认，不合并）', me, N)
    ev.to_mesh_clear()

    m.merge_threshold = 0.5
    me, ev = get_me()
    analyze('镜像 + merge 阈值 0.5（顶点被合并）', me, N)
    ev.to_mesh_clear()

    curve_hair.unregister()


try:
    main()
except Exception as e:
    import traceback
    P('EXCEPTION', repr(e)); P(traceback.format_exc())
finally:
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write('\n'.join(L))
    print('->', OUT)
