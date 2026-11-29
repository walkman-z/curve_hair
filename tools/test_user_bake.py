"""v0.31.0 用真实算子验证：hair.back（C&T N=6 → 镜像 X merge）。

跑真正的 bpy.ops.curve_hair.c2t_bake_marked()，检查生成的 hair.back_mesh：
  1) 是否复用对象（覆盖）
  2) 锐边/缝合边是否严格落在预期列
  3) 镜像两半是否都覆盖
  4) 平滑着色

blender -b "<user file>" --factory-startup -P tools/test_user_bake.py
"""
import collections
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_user_bake.txt')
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

    src = bpy.data.objects.get('hair.back')
    check('找到 hair.back', src is not None)
    if src is None:
        return
    c2 = MK.c2t_modifier(src)
    prof, kind = MK.curve_profile(src)
    n = len(MK.profile_points2d(prof))
    seam, sharp = MK.get_marks(prof)
    P(f'N={n} seam={sorted(seam)} sharp={sorted(sharp)}')
    P('修改器:', [(m.name, m.type) for m in src.modifiers])
    P('源曲线隐藏: 视口', src.hide_get(), '渲染', src.hide_render)

    # 记录旧状态
    old = bpy.data.objects.get('hair.back_mesh')
    n_obj0 = len(bpy.data.objects)
    n_mesh0 = len(bpy.data.meshes)
    P('运行前 hair.back_mesh:', '存在' if old else '不存在',
      f'| 对象数 {n_obj0} | 网格数 {n_mesh0}')

    # ---- 跑真实算子
    bpy.context.view_layer.objects.active = src
    src.select_set(True)
    res = bpy.ops.curve_hair.c2t_bake_marked()
    check('算子 FINISHED', res == {'FINISHED'}, str(res))

    tgt = bpy.context.view_layer.objects.active
    check('生成对象名 曲线名_mesh', tgt is not None and tgt.name == 'hair.back_mesh',
          getattr(tgt, 'name', None))
    if tgt is None:
        return
    P('新对象:', tgt.name, '| 修改器:', [(m.name, m.type) for m in tgt.modifiers])
    me = tgt.data
    P(f'网格: 顶点 {len(me.vertices)} 边 {len(me.edges)} 面 {len(me.polygons)}')

    check('对象数没有增加（覆盖旧对象）', len(bpy.data.objects) == n_obj0,
          f'{n_obj0} -> {len(bpy.data.objects)}')
    check('网格数据没有泄漏', len(bpy.data.meshes) <= n_mesh0,
          f'{n_mesh0} -> {len(bpy.data.meshes)}')

    # ---- 网格数据是"干净半网格"（7122），镜像以修改器形式挂在对象上（非破坏）
    P('顶点数 / N =', len(me.vertices) / n)
    check('网格数据是干净半网格（顶点数 % N == 0）',
          len(me.vertices) % n == 0, f'{len(me.vertices)} % {n} = {len(me.vertices) % n}')
    check('镜像修改器挂在网格对象上（非破坏性）',
          [m.type for m in tgt.modifiers] == ['MIRROR'],
          str([m.type for m in tgt.modifiers]))
    # 求值后的顶点数应是两倍
    dg = bpy.context.evaluated_depsgraph_get()
    ev = tgt.evaluated_get(dg)
    me_ev = ev.to_mesh()
    P('求值后（镜像生效）顶点:', len(me_ev.vertices))
    # Caps=True 端部有额外结构，镜像后不会是精确 2 倍（实测差 20 个顶点）
    check('求值后顶点数约为 2 × 半网格（±1%）',
          abs(len(me_ev.vertices) - 2 * len(me.vertices)) <= len(me.vertices) * 0.01 + 8,
          f'{len(me_ev.vertices)} vs {2 * len(me.vertices)}')
    ns_ev = sum(1 for e in me_ev.edges if e.use_edge_sharp)
    nse_ev = sum(1 for e in me_ev.edges if e.use_seam)
    P(f'求值后 锐边 {ns_ev} 缝合边 {nse_ev}')
    check('镜像复制了锐边（求值后 ≈ 2×）',
          abs(ns_ev - 2 * sum(1 for e in me.edges if e.use_edge_sharp)) <= 8,
          f'{ns_ev} vs {2 * sum(1 for e in me.edges if e.use_edge_sharp)}')
    check('镜像复制了缝合边（求值后 ≈ 2×）',
          abs(nse_ev - 2 * sum(1 for e in me.edges if e.use_seam)) <= 8,
          f'{nse_ev} vs {2 * sum(1 for e in me.edges if e.use_seam)}')
    ev.to_mesh_clear()

    # ---- 用 UV 判断列（V 与列的对应从半网格学，这里直接用已知映射）
    vmap = MK._uv_vertex_map(me)
    uvv = MK._uv_vertical_edges(me, vmap)
    P(f'UV 纵边 {len(uvv)}')
    check('能识别出纵边', len(uvv) > 0)

    # V 降序 → 列 0..n-1（实测用户文件规律）
    vs = sorted({v for _e, v in uvv}, reverse=True)
    P(f'V 值降序: {[round(x,4) for x in vs]}')
    v2col = {v: i for i, v in enumerate(vs)}
    check('V 值个数 = N', len(vs) == n, f'{len(vs)} vs {n}')

    sharp_cols = {n - 1 - i for i in sharp}
    seam_cols = {n - 1 - i for i in seam}
    P('预期 锐边列', sorted(sharp_cols), '| 缝合列', sorted(seam_cols))

    act_sharp = collections.Counter()
    act_seam = collections.Counter()
    for e, v in uvv:
        c = v2col.get(v)
        if e.use_edge_sharp:
            act_sharp[c] += 1
        if e.use_seam:
            act_seam[c] += 1
    P('实际 锐边按列', dict(sorted(act_sharp.items())))
    P('实际 缝合按列', dict(sorted(act_seam.items())))

    check('锐边只落在预期列', set(act_sharp) == sharp_cols,
          f'{sorted(act_sharp)} vs {sorted(sharp_cols)}')
    check('缝合边只落在预期列', set(act_seam) == seam_cols,
          f'{sorted(act_seam)} vs {sorted(seam_cols)}')

    # 每列边数应接近
    per_col = collections.Counter(v2col[v] for _e, v in uvv)
    P('各列纵边总数:', dict(sorted(per_col.items())))
    ok_sharp_count = all(act_sharp[c] == per_col[c] for c in sharp_cols)
    ok_seam_count = all(act_seam[c] == per_col[c] for c in seam_cols)
    check('锐边覆盖整列（每条纵边都标了）', ok_sharp_count,
          str({c: (act_sharp[c], per_col[c]) for c in sorted(sharp_cols)}))
    check('缝合边覆盖整列', ok_seam_count,
          str({c: (act_seam[c], per_col[c]) for c in sorted(seam_cols)}))

    # 半网格上每列边数应彼此相等（Caps=True 会吃掉端部若干条，不等于 环数-1）
    counts = [per_col[c] for c in range(n)]
    check('每列纵边数完全相等（布局规整）',
          len(set(counts)) == 1,
          str(dict(sorted(per_col.items()))))

    # 不应有非纵边被标
    uvset = {e.index for e, _v in uvv}
    extra = [e for e in me.edges
             if (e.use_edge_sharp or e.use_seam) and e.index not in uvset]
    check('没有非纵边被误标', len(extra) == 0, f'误标 {len(extra)}')

    # 平滑
    n_sm = sum(1 for p in me.polygons if p.use_smooth)
    check('全部面平滑着色', n_sm == len(me.polygons), f'{n_sm}/{len(me.polygons)}')
    # 原曲线隐藏
    check('原曲线视口隐藏', src.hide_get() is True)
    check('原曲线渲染隐藏', src.hide_render is True)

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
