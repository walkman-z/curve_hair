"""查明「顶点列号 col」与「轮廓点号 prof_idx」的真实对应关系。

方法（不依赖任何既有假设）：
  1. 只保留 Curve to Tube，求值出干净网格
  2. 取中间一个环的所有顶点（按 col = (min(a,b)-base)%N 编号）
  3. 计算 3D 环上顶点两两距离矩阵 D3
  4. 计算 2D 轮廓点两两距离矩阵 D2
  5. 枚举 循环偏移 k × 方向 ±1（共 2N 种），拟合全局缩放，取残差最小者
     —— 距离矩阵对刚体变换（含反射）不变，所以这能唯一确定对应关系

blender -b "<user file>" --factory-startup -P tools/probe_col_map.py
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_col_map.txt')
L = []


def P(*a):
    s = ' '.join(str(x) for x in a)
    print(s)
    L.append(s)


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import marks as MK
    from mathutils import Vector

    hair = bpy.data.objects.get('hair.back')
    if hair is None:
        for ob in bpy.data.objects:
            if ob.type == 'CURVE' and MK.c2t_modifier(ob):
                hair = ob
                break
    P('曲线:', hair.name if hair else '未找到')
    if hair is None:
        return

    c2 = MK.c2t_modifier(hair)
    prof, kind = MK.curve_profile(hair)
    prof2d = MK.profile_points2d(prof)
    n = len(prof2d)
    P(f'N = {n} | 轮廓来源 {kind} | 轮廓对象 {prof.name}')
    P('轮廓点（POLY 顺序）:')
    for i, p in enumerate(prof2d):
        P(f'  p{i}: ({p[0]:+.5f}, {p[1]:+.5f})')

    # ---- 只留 C&T（只能关掉 C&T 之后的，不能连 C&T 一起关）
    mods = list(hair.modifiers)
    ci = mods.index(c2)
    after = mods[ci + 1:]
    saved = [(m, m.show_viewport) for m in after if m.show_viewport]
    for m, _v in saved:
        m.show_viewport = False
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(
        hair.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
    for m, v in saved:
        m.show_viewport = v
    bpy.context.view_layer.update()

    P('')
    P(f'干净网格: 顶点 {len(me.vertices)} 边 {len(me.edges)} 面 {len(me.polygons)}'
      f' | 顶点%N = {len(me.vertices) % n}')

    idx = [(e, min(e.vertices)) for e in me.edges
           if abs(e.vertices[0] - e.vertices[1]) == n
           and (me.vertices[e.vertices[0]].co
                - me.vertices[e.vertices[1]].co).length > 1e-6]
    if not idx:
        P('没有索引差==N 的边，无法分析')
        return
    base = min(m for _e, m in idx)
    rings = sorted({(m - base) // n for _e, m in idx})
    P(f'纵边 {len(idx)} | base={base} | 环数 {len(rings)} | 环号 {rings[0]}..{rings[-1]}')

    mid = rings[len(rings) // 2]
    start = base + mid * n
    cols_present = sorted({(m - base) % n for _e, m in idx
                           if (m - base) // n == mid})
    P(f'取环 {mid}，该环有列 {cols_present}')
    ring = [me.vertices[start + c].co.copy() for c in range(n)]

    # ---- 距离矩阵
    def d3(a, b):
        return (a - b).length

    def d2(p, q):
        return ((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2) ** 0.5

    D3 = [[d3(ring[i], ring[j]) for j in range(n)] for i in range(n)]
    D2 = [[d2(prof2d[i], prof2d[j]) for j in range(n)] for i in range(n)]

    P('')
    P('环上相邻列间距:', [round(D3[i][(i + 1) % n], 4) for i in range(n)])
    P('轮廓相邻点间距:', [round(D2[i][(i + 1) % n], 4) for i in range(n)])

    best = None
    results = []
    for direction in (1, -1):
        for k in range(n):
            perm = [(k + direction * i) % n for i in range(n)]
            num = den = 0.0
            for i in range(n):
                for j in range(n):
                    if i == j:
                        continue
                    num += D3[i][j] * D2[perm[i]][perm[j]]
                    den += D2[perm[i]][perm[j]] ** 2
            s = num / den if den else 0.0
            err = sum((D3[i][j] - s * D2[perm[i]][perm[j]]) ** 2
                      for i in range(n) for j in range(n) if i != j)
            results.append((err, direction, k, perm, s))
            if best is None or err < best[0]:
                best = (err, direction, k, perm, s)

    err, direction, k, perm, s = best
    total = sum(sum(row) for row in D3)
    P('')
    P(f'=== 最佳匹配: 方向={direction:+d} 偏移={k} 缩放={s:.5f} '
      f'残差={err:.3e}（相对 {err / total:.2e}）')
    P('col → prof 真实映射:')
    for i in range(n):
        P(f'  col{i} → p{perm[i]}')
    P('')
    P('代码当前假设 col → p(N-1-col):')
    for i in range(n):
        P(f'  col{i} → p{n - 1 - i}')

    # 判断代码假设是否正确
    code_map = {i: n - 1 - i for i in range(n)}
    real_map = {i: perm[i] for i in range(n)}
    P('')
    if code_map == real_map:
        P('结论：代码假设正确（col = N-1-prof）')
    elif all(real_map[i] == i for i in range(n)):
        P('结论：真实是 col = prof（正序），代码 N-1-col 是【反的】')
    else:
        P('结论：真实映射既不是正序也不是 N-1-col，需要按上面的表修正')
        P('  真实:', real_map)
        P('  代码:', code_map)

    # 残差排序前 3，看是否明显最优
    results.sort(key=lambda t: t[0])
    P('')
    P('前 3 名候选:')
    for e, d, kk, pm, ss in results[:3]:
        P(f'  dir={d:+d} k={kk} 缩放={ss:.4f} 残差={e:.3e} → {pm}')

    # ---- 交叉验证：用 UV 的 V 值看起点
    vmap = MK._uv_vertex_map(me)
    if vmap:
        v_of_col = {}
        for c in range(n):
            uv = vmap.get(start + c)
            if uv:
                v_of_col[c] = round(uv[1], 4)
        P('')
        P('环上各列的 V 值:', dict(sorted(v_of_col.items())))
        # 反查：按 V 降序排的列顺序
        order = sorted(v_of_col, key=lambda c: -v_of_col[c])
        P('V 降序的列顺序:', order)

    bpy.data.meshes.remove(me)
    curve_hair.unregister()


try:
    main()
except Exception as e:
    import traceback
    P('EXCEPTION', repr(e))
    P(traceback.format_exc())
finally:
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write('\n'.join(L))
    print('->', OUT)
