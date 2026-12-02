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

    # 首次运行时文件里可能还没有 hair.back_mesh（新建 +1 是正常的）；
    # 关键在于重复运行时必须覆盖、不增长——下面单独验证。
    P(f'对象数 {n_obj0} -> {len(bpy.data.objects)}，'
      f'网格数 {n_mesh0} -> {len(bpy.data.meshes)}')

    # ---- v0.32.0：镜像应已应用，输出完整静态网格、对象上没有修改器
    check('网格对象上没有残留修改器', len(tgt.modifiers) == 0,
          str([(m.name, m.type) for m in tgt.modifiers]))
    P('顶点', len(me.vertices), '| 面', len(me.polygons))
    # 顶点数取决于用户后来加的修改器（镜像 2×、细分 4×...），
    # 只校验"是完整网格、不是半网格"，不再写死数字。
    check('已应用全部修改器（顶点数 >= 半网格的 2 倍）',
          len(me.vertices) >= 2 * 7000, str(len(me.vertices)))
    check('是实体网格（有面）', len(me.polygons) > 0, str(len(me.polygons)))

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

    sharp_cols = set(sharp)
    seam_cols = set(seam)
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

    # 镜像后每列边数应约为半网格 2 倍且彼此接近
    counts = [per_col[c] for c in range(n)]
    P('各列纵边数:', dict(sorted(per_col.items())))
    check('每列纵边数彼此接近（±2%）',
          max(counts) - min(counts) <= max(counts) * 0.02 + 8,
          f'最多 {max(counts)} 最少 {min(counts)}')
    check('镜像两半都覆盖（每列 > 2000 条）',
          all(c > 2000 for c in counts), str(sorted(counts)))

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

    # ---- 再跑一次：必须覆盖同一个对象，不新增、不泄漏网格数据
    n_obj_before = len(bpy.data.objects)
    n_mesh_before = len(bpy.data.meshes)
    first_target_name = tgt.name
    bpy.context.view_layer.objects.active = src
    src.select_set(True)
    res2 = bpy.ops.curve_hair.c2t_bake_marked()
    check('二次运行 FINISHED', res2 == {'FINISHED'}, str(res2))
    P(f'二次运行后 对象数 {n_obj_before} -> {len(bpy.data.objects)}，'
      f'网格数 {n_mesh_before} -> {len(bpy.data.meshes)}')
    check('二次运行不新增对象（覆盖）', len(bpy.data.objects) == n_obj_before,
          f'{n_obj_before} -> {len(bpy.data.objects)}')
    check('二次运行不泄漏网格数据', len(bpy.data.meshes) <= n_mesh_before,
          f'{n_mesh_before} -> {len(bpy.data.meshes)}')
    check('二次运行仍是同名对象',
          bpy.context.view_layer.objects.active.name == first_target_name,
          bpy.context.view_layer.objects.active.name)
    check('二次运行后仍无修改器',
          len(bpy.context.view_layer.objects.active.modifiers) == 0,
          str(len(bpy.context.view_layer.objects.active.modifiers)))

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
