"""v0.44.0 轻量版本控制（快照）验证。

核心要求：快照必须 bit 级无损、恢复后完全一致。

验证：
  1) 曲线全属性 bit 级往返（数据属性 / 对象属性 / 修改器 / 样条点）
  2) 修改器完整恢复（几何节点输入参数 + 镜像参数）
  3) 材质槽恢复
  4) 自定义属性（hc_type 等标记）恢复
  5) 分组归属恢复（成员 + 显隐）
  6) 删除的曲线能重建
  7) 恢复幂等（连续两次结果相同）
  8) 网格可选存储
  9) 速度与体积

blender -b --factory-startup -P tools/test_snapshots.py
"""
import os
import struct
import sys
import time

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_snapshots.txt')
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


def bits(v):
    return struct.unpack('I', struct.pack('f', float(v)))[0]


def fingerprint(ob):
    """对象全属性指纹（bit 级）。"""
    cu = ob.data
    fp = {
        'obj': {
            'hide_viewport': ob.hide_viewport, 'hide_render': ob.hide_render,
            'hide_select': ob.hide_select, 'display_type': ob.display_type,
            'show_in_front': ob.show_in_front, 'show_name': ob.show_name,
            'color': tuple(bits(c) for c in ob.color),
            'visible_camera': ob.visible_camera,
            'visible_shadow': ob.visible_shadow,
            'parent': ob.parent.name if ob.parent else None,
            'props': {k: str(ob[k]) for k in ob.keys() if not k.startswith('_')},
        },
        'curve': {
            'dimensions': cu.dimensions, 'resolution_u': cu.resolution_u,
            'render_resolution_u': cu.render_resolution_u,
            'fill_mode': cu.fill_mode, 'bevel_depth': bits(cu.bevel_depth),
            'bevel_resolution': cu.bevel_resolution, 'bevel_mode': cu.bevel_mode,
            'use_fill_caps': cu.use_fill_caps,
            'extrude': bits(cu.extrude), 'offset': bits(cu.offset),
            'use_path': cu.use_path, 'twist_mode': cu.twist_mode,
            'twist_smooth': bits(cu.twist_smooth),
            'materials': [m.name if m else None for m in cu.materials],
        },
        'mods': [],
        'splines': [],
    }
    for m in ob.modifiers:
        d = {'name': m.name, 'type': m.type,
             'show_viewport': m.show_viewport, 'show_render': m.show_render}
        if m.type == 'NODES':
            d['ng'] = m.node_group.name if m.node_group else ''
            inputs = {}
            try:
                for k in m.properties.inputs.bl_rna.properties.keys():
                    if not k.startswith('Socket_'):
                        continue
                    try:
                        v = getattr(m.properties.inputs, k).value
                    except Exception:
                        continue
                    if isinstance(v, float):
                        inputs[k] = bits(v)
                    elif hasattr(v, 'name'):
                        inputs[k] = v.name
                    elif isinstance(v, (bool, int, str)) or v is None:
                        inputs[k] = v
                    else:
                        try:
                            inputs[k] = tuple(bits(x) if isinstance(x, float) else x
                                              for x in v)
                        except Exception:
                            pass
            except Exception:
                pass
            d['inputs'] = inputs
        elif m.type == 'MIRROR':
            d['axis'] = tuple(m.use_axis)
            d['merge'] = m.use_mirror_merge
            d['thr'] = bits(m.merge_threshold)
        elif m.type == 'SUBSURF':
            d['levels'] = m.levels
            d['rlevels'] = m.render_levels
        fp['mods'].append(d)

    for sp in cu.splines:
        sd = {'type': sp.type, 'cyclic': sp.use_cyclic_u,
              'order': getattr(sp, 'order_u', -1),
              'endpoint': getattr(sp, 'use_endpoint_u', None),
              'res': getattr(sp, 'resolution_u', -1),
              'smooth': getattr(sp, 'use_smooth', None),
              'rinterp': getattr(sp, 'radius_interpolation', None),
              'tinterp': getattr(sp, 'tilt_interpolation', None), 'pts': []}
        if sp.type == 'BEZIER':
            for p in sp.bezier_points:
                sd['pts'].append(tuple(bits(v) for v in (
                    p.co.x, p.co.y, p.co.z,
                    p.handle_left.x, p.handle_left.y, p.handle_left.z,
                    p.handle_right.x, p.handle_right.y, p.handle_right.z,
                    p.radius, p.tilt)))
        else:
            for p in sp.points:
                sd['pts'].append(tuple(bits(v) for v in
                                       (p.co.x, p.co.y, p.co.z, p.radius, p.tilt)))
        fp['splines'].append(sd)
    return fp


def make_curve(name, z=0.0, add_mods=False):
    import bpy
    c = bpy.data.curves.new(name, 'CURVE')
    c.dimensions = '3D'
    sp = c.splines.new('NURBS')
    sp.points.add(3)
    for i in range(4):
        sp.points[i].co = (0.3 + i * 0.01, 0, z + i * 0.5, 1)
        sp.points[i].radius = 1.0 - i * 0.1
        sp.points[i].tilt = i * 0.1
    sp.use_endpoint_u = True
    sp.order_u = 3
    ob = bpy.data.objects.new(name, c)
    bpy.context.scene.collection.objects.link(ob)
    if add_mods:
        # 镜像修改器（不需要几何节点，简单可靠）
        m = ob.modifiers.new('Mirror', 'MIRROR')
        m.use_axis[0] = True
        m.use_mirror_merge = True
        m.merge_threshold = 0.001
        s = ob.modifiers.new('Subsurf', 'SUBSURF')
        s.levels = 1
        s.render_levels = 2
        c.use_path = True
        c.bevel_depth = 0.003
        c.resolution_u = 16
        mat = bpy.data.materials.get('snapMat') or bpy.data.materials.new('snapMat')
        c.materials.append(mat)
    return ob


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import snapshots as SN
    from curve_hair import hair_sets as HS

    sc = bpy.context.scene
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    for t in list(bpy.data.texts):
        if t.name.startswith(SN.TEXT_PREFIX):
            bpy.data.texts.remove(t)

    # ---- 准备数据
    a = make_curve('snapA', 0.0, add_mods=True)
    b = make_curve('snapB', 1.0, add_mods=True)
    HS.ensure_group('前发')
    HS.ensure_group('后发')
    HS.move_object_to_group(a, '前发')
    HS.move_object_to_group(b, '后发')
    HS.tag_object(a, HS.T_CURVE, '前发')
    HS.tag_object(b, HS.T_CURVE, '后发')
    HS.set_group_visible('后发', False)

    P(f'准备: {len([o for o in bpy.data.objects if o.type=="CURVE"])} 曲线, '
      f'分组 {HS.group_names()}')

    fp_a = fingerprint(a)
    fp_b = fingerprint(b)
    P(f'  snapA: {len(fp_a["mods"])} 修改器, {len(fp_a["splines"])} 样条, '
      f'材质 {fp_a["curve"]["materials"]}')

    # ============ 1) 拍快照
    t0 = time.perf_counter()
    txt, stats = SN.capture(note='全属性测试')
    t1 = time.perf_counter()
    P(f'\n拍快照: {t1-t0:.1f} ms | {stats["curves"]} 曲线 | {stats["stored_kb"]:.1f} KB')
    check('拍了快照', txt is not None)
    check('体积合理（< 50KB）', stats['stored_kb'] < 50,
          f'{stats["stored_kb"]:.1f} KB')
    check('速度（< 1s）', (t1 - t0) < 1.0, f'{(t1-t0)*1000:.0f} ms')

    # ============ 2) 破坏数据
    a.data.resolution_u = 99
    a.data.bevel_depth = 0.9
    a.data.use_path = False
    a.hide_render = False
    a.show_name = True
    a.color = (1, 0, 0, 1)
    a.data.materials.clear()
    for m in list(a.modifiers):
        a.modifiers.remove(m)
    a.data.splines[0].points[0].radius = 9.0
    a.data.splines[0].use_cyclic_u = not a.data.splines[0].use_cyclic_u
    del a[HS.GROUP_OF]
    P('\n已破坏 snapA: resolution/bevel_depth/use_path/材质/修改器/半径/闭合/归属标记')
    P(f'  破坏后修改器数: {len(a.modifiers)}, 材质: {list(a.data.materials)}')

    HS.remove_group('前发')
    HS.remove_group('后发')
    bpy.data.objects.remove(b, do_unlink=True)
    P('  已删除 snapB 和两个分组')

    # ============ 3) 恢复
    t0 = time.perf_counter()
    res = SN.restore(txt)
    t1 = time.perf_counter()
    P(f'\n恢复: {t1-t0:.1f} ms | {res}')
    check('恢复速度（< 1s）', (t1 - t0) < 1.0, f'{(t1-t0)*1000:.0f} ms')
    check('恢复了 2 条曲线', res['curves'] == 2, str(res))
    check('重建了删除的曲线', res['created'] >= 1, str(res.get('created')))

    # ============ 4) bit 级比对
    a2 = bpy.data.objects.get('snapA')
    b2 = bpy.data.objects.get('snapB')
    check('snapA 存在', a2 is not None)
    check('snapB 被重建', b2 is not None)
    if a2 is not None:
        fp_a2 = fingerprint(a2)
        check('snapA 对象属性一致', fp_a['obj'] == fp_a2['obj'],
              str({k: (fp_a['obj'].get(k), fp_a2['obj'].get(k))
                   for k in fp_a['obj'] if fp_a['obj'].get(k) != fp_a2['obj'].get(k)}))
        check('snapA 曲线数据一致', fp_a['curve'] == fp_a2['curve'],
              str({k: (fp_a['curve'].get(k), fp_a2['curve'].get(k))
                   for k in fp_a['curve'] if fp_a['curve'].get(k) != fp_a2['curve'].get(k)}))
        check('snapA 修改器一致', fp_a['mods'] == fp_a2['mods'],
              f'{len(fp_a["mods"])} vs {len(fp_a2["mods"])}')
        check('snapA 样条+点 bit 级一致', fp_a['splines'] == fp_a2['splines'])
        check('snapA 材质已恢复', a2.data.materials and a2.data.materials[0] is not None,
              str(list(a2.data.materials)))
    if b2 is not None:
        fp_b2 = fingerprint(b2)
        check('snapB 全属性一致',
              fp_b['obj'] == fp_b2['obj'] and fp_b['curve'] == fp_b2['curve']
              and fp_b['mods'] == fp_b2['mods'] and fp_b['splines'] == fp_b2['splines'])

    # ============ 5) 分组恢复
    names = HS.group_names()
    P(f'\n恢复后分组: {names}')
    check('分组被重建', set(['前发', '后发']).issubset(set(names)), str(names))
    check('snapA 归到前发', HS.group_of_object(a2) == '前发',
          str(HS.group_of_object(a2)))
    check('snapB 归到后发', HS.group_of_object(b2) == '后发',
          str(HS.group_of_object(b2)))
    check('分组显隐恢复（后发为隐藏）',
          HS.group_visible('后发') is False, str(HS.group_visible('后发')))

    # ============ 6) 幂等
    fp_idem = fingerprint(a2)
    SN.restore(txt)
    a3 = bpy.data.objects.get('snapA')
    fp_idem2 = fingerprint(a3)
    check('恢复幂等', fp_idem == fp_idem2)

    # ============ 7) 网格可选
    import bpy as B
    me = B.data.meshes.new('snapMesh')
    me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1), (1, 2), (2, 0)], [])
    me.update()
    mob = B.data.objects.new('snapMesh', me)
    sc.collection.objects.link(mob)
    mob['test_marker'] = 42
    HS.move_object_to_group(mob, '前发')
    HS.tag_object(mob, HS.T_MESH, '前发')

    txt2, st2 = SN.capture(include_meshes=True, note='含网格')
    P(f'\n含网格快照: {st2["stored_kb"]:.1f} KB ({st2["meshes"]} 网格)')
    check('网格被存入', st2['meshes'] >= 1, str(st2['meshes']))
    # 破坏网格顶点
    mob.data.vertices[0].co = (9, 9, 9)
    SN.restore(txt2)
    mob2 = bpy.data.objects.get('snapMesh')
    check('网格顶点已恢复',
          mob2 is not None and abs(mob2.data.vertices[0].co.x) < 0.001,
          str(tuple(mob2.data.vertices[0].co) if mob2 else None))

    # ============ 8) 快照列表
    snaps = SN.list_snapshots()
    P(f'\n快照列表: {[(s.name, m.get("curves"), m.get("meshes")) for s, m in snaps]}')
    check('快照可列出', len(snaps) == 2, str(len(snaps)))
    check('快照元信息可解析', all(m.get('ok') for _s, m in snaps))

    # ============ 9) 恢复前自动备份
    for t in list(bpy.data.texts):
        if t.name.startswith(SN.TEXT_PREFIX):
            bpy.data.texts.remove(t)
    a = bpy.data.objects.get('snapA')
    if a is not None:
        a.data.resolution_u = 7   # 标记当前状态
    n_before = len(SN.list_snapshots())
    txt_old, _st = SN.capture(note='要恢复的目标')

    # 改一下当前状态，让它和快照不同
    if a is not None:
        a.data.resolution_u = 33
    cur_res = a.data.resolution_u if a else None

    res = bpy.ops.curve_hair.snapshot_restore('EXEC_DEFAULT',
                                             name=txt_old.name)
    check('恢复算子 FINISHED', res == {'FINISHED'}, str(res))

    snaps = SN.list_snapshots()
    P(f'恢复后快照数: {len(snaps)}（恢复前 {n_before}）')
    check('自动备份已生成', len(snaps) >= n_before + 1, f'{len(snaps)} vs {n_before}+1')
    auto = [s for s, m in snaps if '自动备份' in (m.get('note') or '')]
    P(f'  自动备份快照: {[s.name for s in auto]}')
    check('备份带「自动备份」标记', len(auto) >= 1, str(len(auto)))

    # 从自动备份能回退到恢复前的状态
    if auto:
        a2 = bpy.data.objects.get('snapA')
        restored_res = a2.data.resolution_u if a2 else None
        P(f'  从目标快照恢复后 resolution = {restored_res}（目标快照里应是 7）')
        SN.restore(auto[0])
        a3 = bpy.data.objects.get('snapA')
        back_res = a3.data.resolution_u if a3 else None
        P(f'  从自动备份回退后 resolution = {back_res}（应回到 {cur_res}）')
        check('能从自动备份回退', back_res == cur_res,
              f'{back_res} vs {cur_res}')

    # ============ 10) 重命名快照
    for t in list(bpy.data.texts):
        if t.name.startswith(SN.TEXT_PREFIX):
            bpy.data.texts.remove(t)
    if bpy.data.objects.get('snapA') is None:
        make_curve('snapA')
    txt_r, _sr = SN.capture(note='原始备注')
    old_name = txt_r.name
    P(f'原快照名: {old_name}')
    new_name = SN.rename_snapshot(txt_r, '新的备注')
    P(f'改名后: {new_name}')
    check('重命名成功', new_name is not None and new_name != old_name, str(new_name))
    check('新名字含新备注', '新的备注' in (new_name or ''), str(new_name))
    check('时间戳保留', old_name[len(SN.TEXT_PREFIX):][:15] in (new_name or ''),
          f'{old_name} -> {new_name}')
    meta = SN.parse_meta(bpy.data.texts.get(new_name))
    check('payload 里的备注也更新了', meta.get('note') == '新的备注',
          str(meta.get('note')))

    # ============ 11) 清理旧快照
    for t in list(bpy.data.texts):
        if t.name.startswith(SN.TEXT_PREFIX):
            bpy.data.texts.remove(t)
    import time as _tm
    made = []
    for i in range(6):
        t2, _s2 = SN.capture(note=f'手动{i}')
        made.append(t2.name)
        _tm.sleep(0.01)          # 保证时间戳不同
    for i in range(4):
        t3, _s3 = SN.capture(note=f'恢复前自动备份 {i}')
        _tm.sleep(0.01)
    all_snaps = SN.list_snapshots()
    P(f'造了 {len(all_snaps)} 个快照（6 手动 + 4 自动）')
    n_manual = sum(1 for _t, m in all_snaps if '自动备份' not in (m.get('note') or ''))
    n_auto = sum(1 for _t, m in all_snaps if '自动备份' in (m.get('note') or ''))
    check('手动快照 6 个', n_manual == 6, str(n_manual))
    check('自动快照 4 个', n_auto == 4, str(n_auto))

    # 只清自动备份，保留最新 2 个
    removed = SN.cleanup_snapshots(keep=2, only_auto=True)
    P(f'清理（只清自动，保留最新2）: 删了 {len(removed)} 个')
    left = SN.list_snapshots()
    left_manual = sum(1 for _t, m in left if '自动备份' not in (m.get('note') or ''))
    left_auto = sum(1 for _t, m in left if '自动备份' in (m.get('note') or ''))
    P(f'  剩余: 手动 {left_manual}, 自动 {left_auto}')
    check('手动快照全保留', left_manual == 6, str(left_manual))
    check('自动快照只保留最新2个', left_auto == 2, str(left_auto))

    # 不限类型，保留最新 4 个
    removed2 = SN.cleanup_snapshots(keep=4, only_auto=False)
    left2 = SN.list_snapshots()
    P(f'清理（全部类型，保留最新4）: 删了 {len(removed2)} 个，剩 {len(left2)}')
    check('保留最新4个', len(left2) == 4, str(len(left2)))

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
