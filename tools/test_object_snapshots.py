"""v0.67.0 对象快照：基于真实对象的版本快照。

blender -b --factory-startup -P tools/test_object_snapshots.py
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_object_snapshots.txt')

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


def mk_mesh(nm):
    import bpy
    me = bpy.data.meshes.new(nm)
    me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                   [(0, 1), (1, 2), (2, 0)], [(0, 1, 2)])
    me.update()
    ob = bpy.data.objects.new(nm, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def mk_curve(nm):
    import bpy
    cc = bpy.data.curves.new(nm, 'CURVE')
    cc.dimensions = '3D'
    s = cc.splines.new('POLY')
    s.points.add(1)
    for i in range(2):
        s.points[i].co = (0.5, 0, i * 0.4, 1)
    ob = bpy.data.objects.new(nm, cc)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def mk_prof(nm, scale=1.0):
    import bpy
    pc = bpy.data.curves.new(nm, 'CURVE')
    pc.dimensions = '2D'
    sp = pc.splines.new('POLY')
    sp.points.add(2)
    for i, (x, y) in enumerate(((-0.1, 0.1), (0.1, 0.1), (0.0, -0.1))):
        sp.points[i].co = (x * scale, y * scale, 0, 1)
    sp.use_cyclic_u = True
    ob = bpy.data.objects.new(nm, pc)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def add_c2t(hair, prof):
    import bpy
    path = os.path.join(bpy.utils.system_resource('DATAFILES'),
                        'assets', 'nodes', 'geometry_nodes_essentials.blend')
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        nms = [n for n in src.node_groups if 'Curve to Tube' in n]
        dst.node_groups = [nms[0]]
    ng = bpy.data.node_groups.get(nms[0])
    m = hair.modifiers.new('Curve to Tube', 'NODES')
    m.node_group = ng
    m.properties.inputs['Socket_4']['value'] = 1
    m.properties.inputs['Socket_26']['value'] = 0
    m.properties.inputs['Socket_3']['value'] = prof
    return m


def bbox_of(ob):
    """求值后几何的 (dx, dy, dz) 包围盒尺寸。

    注意：纯曲线（无倒角）求值只有 2 个点，宽度会是 0 —— 所以要用
    带 C&T 的曲线测，才看得出轮廓变化。
    """
    import bpy
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    o = ob.evaluated_get(dg)
    me = o.to_mesh()
    try:
        if not me or not me.vertices:
            return (0.0, 0.0, 0.0)
        xs = [v.co.x for v in me.vertices]
        ys = [v.co.y for v in me.vertices]
        zs = [v.co.z for v in me.vertices]
        return (round(max(xs) - min(xs), 5),
                round(max(ys) - min(ys), 5),
                round(max(zs) - min(zs), 5))
    finally:
        o.to_mesh_clear()


def width_of(ob):
    return bbox_of(ob)[0]


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import hair_sets as HS
    from curve_hair import object_snapshots as OS
    from curve_hair import marks as MK

    sc = bpy.context.scene

    # ============ 1) 集合结构
    P('\n=== 1) 集合结构')
    m = mk_mesh('snap.mesh')
    HS.migrate_object(m, 'g1') if HS.ensure_group('g1') else None
    snap = OS.create_snapshot(m, '第一版')
    check('创建快照成功', snap is not None, getattr(snap, 'name', None))
    if snap is None:
        return

    root = OS.snap_root(create=False)
    check('创建了「HC 快照」父集合', root is not None,
          root.name if root else None)
    check('父集合挂在 HC 头发 下',
          root is not None and HS.root_collection(create=False) is not None
          and root.name in [c.name for c in HS.root_collection().children])

    uid = MK.curve_uid(m)
    col = OS.snap_collection(uid, create=False)
    check('创建了 HC_snap_<uid> 子集合', col is not None,
          col.name if col else None)
    check('子集合名带 uid', col is not None and uid in col.name,
          f'{col.name if col else None} vs {uid}')

    # ============ 2) 快照对象属性
    P('\n=== 2) 快照对象属性')
    check('对象名带版本号', '_v001' in snap.name, snap.name)
    check('SNAP_OF = 源 uid', snap.get(OS.SNAP_OF) == uid,
          f'{snap.get(OS.SNAP_OF)} vs {uid}')
    check('版本号 = 1', snap.get(OS.SNAP_VERSION) == 1,
          str(snap.get(OS.SNAP_VERSION)))
    check('有时间戳', bool(snap.get(OS.SNAP_TIME)),
          str(snap.get(OS.SNAP_TIME)))
    check('备注已存', snap.get(OS.SNAP_NOTE) == '第一版',
          str(snap.get(OS.SNAP_NOTE)))
    check('记录源对象名', snap.get(OS.SNAP_SOURCE_NAME) == 'snap.mesh',
          str(snap.get(OS.SNAP_SOURCE_NAME)))
    check('快照不存 hc_uid', not snap.get(MK.CURVE_UID),
          str(snap.get(MK.CURVE_UID)))

    # ============ 3) 锁定状态
    P('\n=== 3) 锁定状态')
    check('默认隐藏（hide_viewport）', snap.hide_viewport is True)
    check('不可选（hide_select）', snap.hide_select is True)
    check('不进渲染', snap.hide_render is True)
    check('位置锁定', all(snap.lock_location), str(tuple(snap.lock_location)))
    check('缩放锁定', all(snap.lock_scale), str(tuple(snap.lock_scale)))

    # ============ 4) 数据独立性
    P('\n=== 4) 数据独立性')
    check('数据不共享', snap.data != m.data)
    # 改源数据，快照不受影响
    m.data.vertices[0].co.x = 9.0
    check('改源数据后快照数据不变',
          abs(snap.data.vertices[0].co.x - 0.0) < 1e-6,
          str(snap.data.vertices[0].co.x))

    # ============ 5) 版本号递增
    P('\n=== 5) 版本号递增')
    s2 = OS.create_snapshot(m, '第二版')
    check('第二个快照 v002', s2 is not None and s2.get(OS.SNAP_VERSION) == 2,
          str(s2.get(OS.SNAP_VERSION) if s2 else None))
    snaps = OS.list_snapshots(m)
    check('list 返回 2 个', len(snaps) == 2, str(len(snaps)))
    check('按版本号升序',
          [int(x.get(OS.SNAP_VERSION)) for x in snaps] == [1, 2],
          str([x.get(OS.SNAP_VERSION) for x in snaps]))

    # 删掉 v001，再创建应该是 v003（单调递增不复用）
    OS.delete_snapshot(snaps[0])
    OS.cleanup_empty_collection(uid)
    s3 = OS.create_snapshot(m, '第三版')
    check('删中间版本后新版本是 v003（不复用）',
          s3 is not None and s3.get(OS.SNAP_VERSION) == 3,
          str(s3.get(OS.SNAP_VERSION) if s3 else None))

    # ============ 6) 显隐切换（单选）
    P('\n=== 6) 显隐切换')
    snaps = OS.list_snapshots(m)
    check('现在有 2 个快照', len(snaps) == 2, str(len(snaps)))
    v2 = [x for x in snaps if x.get(OS.SNAP_VERSION) == 2][0]
    v3 = [x for x in snaps if x.get(OS.SNAP_VERSION) == 3][0]

    OS.show_snapshot(v2)
    check('显示 v2 后它可见', v2.hide_viewport is False)
    check('显示 v2 后 v3 隐藏', v3.hide_viewport is True)
    check('显示 v2 后源对象隐藏', m.hide_viewport is True)

    OS.show_snapshot(v3)
    check('切到 v3 后 v3 可见', v3.hide_viewport is False)
    check('切到 v3 后 v2 隐藏', v2.hide_viewport is True)

    OS.show_original(m)
    check('显示原对象后源可见', m.hide_viewport is False)
    check('显示原对象后所有快照隐藏',
          v2.hide_viewport and v3.hide_viewport,
          f'v2={v2.hide_viewport} v3={v3.hide_viewport}')

    # ============ 7) 发型曲线：轮廓副本
    P('\n=== 7) 发型曲线的轮廓副本')
    HS.apply_view_mode('CURVE')   # 让曲线可求值（hide_viewport 会跳过修改器）
    prof = mk_prof('snap.prof', 1.0)
    hair = mk_curve('snap.hair')
    add_c2t(hair, prof)
    HS.migrate_object(hair, 'g1')

    # 调试：确认 C&T 真的挂上并求值
    _mods = [(m.name, m.type,
              getattr(m, 'node_group', None) and m.node_group.name)
             for m in hair.modifiers]
    P(f'  hair 修改器: {_mods}')
    _prof_ref = None
    for m in hair.modifiers:
        if m.type == 'NODES':
            try:
                _prof_ref = m.properties.inputs['Socket_3']['value']
            except Exception:
                pass
    P(f'  C&T 轮廓引用: {_prof_ref.name if _prof_ref else None}')
    _bpy_ctx = bpy.context
    _bpy_ctx.view_layer.update()
    _dg = _bpy_ctx.evaluated_depsgraph_get()
    _ev = hair.evaluated_get(_dg)
    _me = _ev.to_mesh()
    P(f'  求值顶点数: {len(_me.vertices) if _me else None}')
    P(f'  hair.hide_viewport={hair.hide_viewport} '
      f'hide_get={hair.hide_get()} '
      f'view_mode={HS.current_view_mode()} '
      f'group={HS.group_of_object(hair)}')
    _ev.to_mesh_clear()
    w_before = width_of(hair)
    P(f'  源曲线宽度: {w_before}')
    hs = OS.create_snapshot(hair, '带轮廓')
    check('发型曲线快照创建成功', hs is not None)
    if hs is None:
        return
    p_copy = OS.snapshot_profile_ob(hs)
    check('快照有轮廓副本', p_copy is not None,
          p_copy.name if p_copy else None)
    check('轮廓副本名带 __snap_v',
          p_copy is not None and '__snap_v' in p_copy.name,
          p_copy.name if p_copy else None)
    check('轮廓副本有标记', OS.is_profile_copy(p_copy) is True)
    check('轮廓副本也在快照集合里',
          p_copy is not None
          and p_copy.name in [o.name for o in OS.snap_collection(uid, False).objects]
          if False else
          p_copy is not None and OS.snap_collection(MK.curve_uid(hair), False) is not None
          and p_copy.name in [o.name for o in
                              OS.snap_collection(MK.curve_uid(hair), False).objects],
          p_copy.name if p_copy else None)
    check('快照记录轮廓名', hs.get(OS.SNAP_PROFILE) == (p_copy.name if p_copy else None),
          str(hs.get(OS.SNAP_PROFILE)))
    check('快照的 C&T 指向副本',
          any(m.type == 'NODES'
              and m.properties.inputs['Socket_3']['value'] == p_copy
              for m in hs.modifiers))

    # 轮廓冻结验证：改原轮廓，快照宽度不变
    # 注意：快照默认 hide_viewport=True，求值会跳过修改器栈（只得到裸曲线）。
    # 临时打开才能测到真实的管体宽度。
    hs.hide_viewport = False
    w_snap_before = width_of(hs)
    hs.hide_viewport = True
    for pt in prof.data.splines[0].points:
        pt.co.x *= 3
        pt.co.y *= 3
    w_orig_after = width_of(hair)
    hs.hide_viewport = False
    w_snap_after = width_of(hs)
    hs.hide_viewport = True
    P(f'  改原轮廓后：源 {w_orig_after}，快照 {w_snap_after}')
    check('改原轮廓后源曲线变宽', w_orig_after > w_before,
          f'{w_before} -> {w_orig_after}')
    check('改原轮廓后快照宽度不变（已冻结）',
          w_snap_before > 0 and abs(w_snap_after - w_snap_before) < 1e-6,
          f'{w_snap_before} -> {w_snap_after}')

    # ============ 8) 应用快照
    P('\n=== 8) 应用快照')
    # 先把源曲线改回原始状态（数据层面）
    hair.data.splines[0].points[0].co.x = 9.0
    ok_apply, msg = OS.apply_snapshot(hs, hair)
    P(f'  应用结果: {ok_apply} {msg}')
    check('应用成功', ok_apply is True, msg)
    check('源曲线数据已回滚',
          abs(hair.data.splines[0].points[0].co.x - 0.5) < 1e-5,
          str(hair.data.splines[0].points[0].co.x))
    check('轮廓也被快照数据覆盖（宽度回到原值）',
          abs(width_of(hair) - w_before) < 1e-5,
          f'{w_before} vs {width_of(hair)}')

    # ============ 8b) v0.67.1：应用快照后 C&T 不能指向轮廓副本
    P('--- 8b) C&T 指针不能指向快照副本')
    # 此时 hair 的 C&T 应当仍指向原轮廓 prof（不是 P__snap_v001）
    refs = []
    for mm in hair.modifiers:
        if mm.type == 'NODES':
            try:
                v = mm.properties.inputs['Socket_3']['value']
                refs.append(v.name if v else None)
            except Exception:
                pass
    check('应用后 C&T 指向原轮廓（不依赖快照集合）',
          refs and all(r == prof.name for r in refs),
          f'{refs} vs 期望 {prof.name}')
    check('快照仍存在时原对象求值正常', bbox_of(hair)[0] > 0,
          str(bbox_of(hair)))

    # ============ 8c) v0.67.2：轮廓定位靠 uid，不依赖当前修改器
    P('--- 8c) 轮廓定位鲁棒性')
    # 重建一个干净的场景验证三种情况
    p3 = mk_prof('snap.prof3', 1.0)
    h3 = mk_curve('snap.hair3')
    add_c2t(h3, p3)
    HS.migrate_object(h3, 'g1')
    HS.apply_view_mode('CURVE')
    snap3 = OS.create_snapshot(h3, 'v3')
    check('快照记录了原轮廓 uid',
          bool(snap3.get(OS.SNAP_ORIG_PROFILE_UID)),
          str(snap3.get(OS.SNAP_ORIG_PROFILE_UID)))
    check('原轮廓 uid 与源对象一致',
          snap3.get(OS.SNAP_ORIG_PROFILE_UID) == MK.curve_uid(p3),
          f'{snap3.get(OS.SNAP_ORIG_PROFILE_UID)} vs {MK.curve_uid(p3)}')

    # 场景 A：删掉源对象的所有修改器，应用仍应成功
    for mm in list(h3.modifiers):
        h3.modifiers.remove(mm)
    check('删修改器后源对象确实没有 C&T',
          not any(mm.type == 'NODES' for mm in h3.modifiers))
    ok_a, msg_a = OS.apply_snapshot(snap3, h3)
    check('修改器被删后应用仍成功', ok_a is True, msg_a)
    check('修改器已还原',
          any(mm.type == 'NODES' for mm in h3.modifiers),
          str([mm.type for mm in h3.modifiers]))

    # 场景 B：把 C&T 指向另一个轮廓，应用不能污染新轮廓
    p4 = mk_prof('snap.prof4', 2.0)      # 故意不同尺寸
    w4_before = bbox_of(p4)[0]
    for mm in h3.modifiers:
        if mm.type == 'NODES':
            mm.properties.inputs['Socket_3']['value'] = p4
    ok_b, msg_b = OS.apply_snapshot(snap3, h3)
    check('换了轮廓后应用仍成功', ok_b is True, msg_b)
    check('新轮廓未被污染（宽度不变）',
          abs(bbox_of(p4)[0] - w4_before) < 1e-6,
          f'{w4_before} -> {bbox_of(p4)[0]}')
    check('应用后 C&T 指回原轮廓',
          any(mm.type == 'NODES'
              and mm.properties.inputs['Socket_3']['value'] == p3
              for mm in h3.modifiers),
          str([mm.properties.inputs['Socket_3']['value'].name
               if mm.type == 'NODES' else None for mm in h3.modifiers]))

    # 场景 C：show_snapshot 必须拒绝轮廓副本
    pc3 = OS.snapshot_profile_ob(snap3)
    check('show_snapshot 拒绝轮廓副本',
          OS.show_snapshot(pc3) is False,
          str(OS.show_snapshot(pc3)))
    check('轮廓副本仍是隐藏的', pc3.hide_viewport is True,
          str(pc3.hide_viewport))

    # ============ 9) 轮廓副本丢失检测
    P('\n=== 9) 轮廓副本丢失检测')
    p_copy2 = OS.snapshot_profile_ob(hs)
    check('当前没损坏', OS.snap_is_broken(hs) is False)
    if p_copy2 is not None:
        bpy.data.objects.remove(p_copy2, do_unlink=True)
    check('删掉副本后检测到损坏', OS.snap_is_broken(hs) is True,
          str(OS.snap_is_broken(hs)))

    # ============ 10) 删除清理
    P('\n=== 10) 删除清理')
    uid_hair = MK.curve_uid(hair)
    col_hair = OS.snap_collection(uid_hair, False)
    n_before = len([o for o in bpy.data.objects
                    if o.get(OS.SNAP_OF) == uid_hair])
    OS.delete_snapshot(hs)
    n_after = len([o for o in bpy.data.objects
                   if o.get(OS.SNAP_OF) == uid_hair])
    check('删除快照后对象数减少', n_after < n_before,
          f'{n_before} -> {n_after}')
    OS.cleanup_empty_collection(uid_hair)
    check('空集合被清理',
          OS.snap_collection(uid_hair, False) is None)

    # ============ 11) 视图模式隔离
    P('\n=== 11) 视图模式隔离')
    m2 = mk_mesh('snap.iso')
    HS.ensure_group('g2')
    HS.migrate_object(m2, 'g2')
    s_iso = OS.create_snapshot(m2, '')
    check('快照不在分组扫描里',
          s_iso.name not in [o.name for g in HS.group_collections()
                             for o in g.objects],
          s_iso.name)
    HS.apply_view_mode('CURVE')     # 网格应隐藏
    check('视图模式不影响快照（保持隐藏）',
          s_iso.hide_viewport is True, str(s_iso.hide_viewport))
    HS.apply_view_mode('MESH')
    check('切回只看网格快照仍隐藏',
          s_iso.hide_viewport is True, str(s_iso.hide_viewport))
    check('快照不被 object_type 识别为普通对象',
          HS.object_type(s_iso) is None, str(HS.object_type(s_iso)))

    # ============ 12) 不能给快照再拍快照
    P('\n=== 12) 边界')
    check('不能给快照拍快照', OS.create_snapshot(s_iso) is None)
    check('不能把快照应用到快照', OS.apply_snapshot(s_iso, s_iso)[0] is False)
    check('is_snapshot 能识别', OS.is_snapshot(s_iso) is True)
    check('源对象不是快照', OS.is_snapshot(m2) is False)

    HS.apply_view_mode('MESH')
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
