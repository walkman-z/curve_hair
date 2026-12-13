"""对象快照极简交互回归测试（v0.71.0）。

覆盖用户最终确认的 7 条设计规范：
  1) 统一单选列表：「当前（最新）」永远第 1 行，快照版本倒序，每行单按钮
  2) 操作栏「所见即所选」：看当前只拍快照；看快照才有应用/备注/删除
  3) 纯切换查看不进 Ctrl+Z 撤销栈（snap_show / snap_show_original 无 UNDO）
  4) 焦点离开自动归位，且绝不抢占用户新选中的对象
  5) 编辑模式无缝往返（切快照 → OBJECT，切回当前 → EDIT）
  6) 删掉正在看的快照 / 看着旧快照拍快照，都会自动切回「当前（最新）」
  7) 总览文案、只读 Panel.draw、图标合法、无快捷键

blender -b --factory-startup -P tools/test_object_snapshots_ux.py
"""
import ast
import os
import re
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_object_snapshots_ux.txt')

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


# ---------------------------------------------------------------- 场景助手

def mk_mesh(nm):
    import bpy
    me = bpy.data.meshes.new(nm)
    me.from_pydata([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)],
                   [(0, 1), (1, 2), (2, 3), (3, 0)], [])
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


_C2T_NG = [None]


def c2t_node_group():
    import bpy
    if _C2T_NG[0] is not None:
        return _C2T_NG[0]
    ng = bpy.data.node_groups.get('Curve to Tube')
    if ng is None:
        path = os.path.join(bpy.utils.system_resource('DATAFILES'),
                            'assets', 'nodes',
                            'geometry_nodes_essentials.blend')
        with bpy.data.libraries.load(path, link=False) as (src, dst):
            nms = [n for n in src.node_groups if 'Curve to Tube' in n]
            dst.node_groups = [nms[0]]
        ng = bpy.data.node_groups.get(nms[0])
    _C2T_NG[0] = ng
    return ng


def add_c2t(hair, prof):
    ng = c2t_node_group()
    m = hair.modifiers.new('Curve to Tube', 'NODES')
    m.node_group = ng
    m.properties.inputs['Socket_4']['value'] = 1
    m.properties.inputs['Socket_26']['value'] = 0
    m.properties.inputs['Socket_3']['value'] = prof
    return m


def set_active(ob):
    import bpy
    try:
        bpy.ops.object.select_all(action='DESELECT')
    except Exception:
        pass
    if ob is not None:
        try:
            ob.select_set(True)
        except Exception:
            pass
    try:
        bpy.context.view_layer.objects.active = ob
    except Exception:
        pass


# ---------------------------------------------------------------- 假布局

class _FakeOp:
    def __init__(self, idname):
        object.__setattr__(self, 'idname', idname)
        object.__setattr__(self, 'name', '')
        object.__setattr__(self, 'enabled', True)
        object.__setattr__(self, 'container_enabled', True)
        object.__setattr__(self, 'text', '')
        object.__setattr__(self, 'icon', '')
        object.__setattr__(self, 'depress', False)
        object.__setattr__(self, 'toggle', False)
        object.__setattr__(self, 'layout', None)


class _FakeLayout:
    def __init__(self, rec=None, parent=None):
        self.rec = rec if rec is not None else []
        self.parent = parent
        self.children = []
        self.items = []
        self.enabled = parent.enabled if parent is not None else True
        self.alert = False

    def _child(self):
        c = _FakeLayout(self.rec, self)
        self.children.append(c)
        return c

    def row(self, align=False):
        return self._child()

    def column(self, align=False):
        return self._child()

    def box(self):
        return self._child()

    def separator(self):
        self.items.append(('sep',))

    def label(self, text='', icon='NONE'):
        self.items.append(('label', text, icon))
        self.rec.append(('label', text, icon))

    def operator(self, idname, **kw):
        op = _FakeOp(idname)
        for k, v in kw.items():
            object.__setattr__(op, k, v)
        object.__setattr__(op, 'container_enabled', self.enabled)
        object.__setattr__(op, 'layout', self)
        self.items.append(('op', op))
        self.rec.append(('op', op))
        return op


def _walk(node):
    yield node
    for c in node.children:
        for n in _walk(c):
            yield n


def ops_of(rec):
    return [x[1] for x in rec if x[0] == 'op']


def ops(rec, idname=None):
    out = ops_of(rec)
    if idname is None:
        return out
    return [o for o in out if o.idname == idname]


def labels_of(rec):
    return [x[1] for x in rec if x[0] == 'label']


def snap_rows(rec):
    return [o for o in ops(rec, 'curve_hair.snap_show')
            if re.match(r'^v\d+ · ', o.text)]


class _FakeSelf:
    def __init__(self, layout):
        self.layout = layout


class _FakeCtx:
    def __init__(self, active=None, scene=None):
        self.active_object = active
        self.scene = scene


def draw_panel(active, scene):
    import curve_hair.object_snapshots as OS
    root = _FakeLayout()
    OS.CH_PT_object_snaps.draw(_FakeSelf(root), _FakeCtx(active, scene))
    return root, root.rec


# ---------------------------------------------------------------- 主测试

def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import hair_sets as HS
    from curve_hair import object_snapshots as OS
    from curve_hair import marks as MK

    sc = bpy.context.scene
    HS.ensure_group('ux_g1')

    src_path = os.path.join(ROOT, 'src', 'curve_hair', 'object_snapshots.py')
    with open(src_path, 'r', encoding='utf-8') as f:
        src = f.read()
    src_tree = ast.parse(src)

    # ============================================================ 1) 统一列表
    P('\n=== 1) 统一单选列表：当前（最新）第 1 行 + 版本倒序')
    m2 = mk_mesh('ux.list.mesh')
    snap_list = []
    for i in range(12):
        note = f'备注{i + 1}' if i % 3 == 0 else ''
        snap_list.append(OS.create_snapshot(m2, note))
    # 故意把 hc_snap_sel 指向 v5：新列表高亮只看实际可见性，不再受它影响
    m2[OS.SNAP_SEL] = snap_list[4].name

    root, rec = draw_panel(m2, sc)
    cur_ops = ops(rec, 'curve_hair.snap_show_original')
    check('有快照时第 1 行是「当前（最新）」',
          len(cur_ops) == 1 and cur_ops[0].text == '当前（最新）',
          str([(o.text, o.name) for o in cur_ops]))
    check('「当前（最新）」占满整行单按钮',
          cur_ops and len([it for it in cur_ops[0].layout.items
                           if it[0] == 'op']) == 1,
          str([it[1].idname for it in cur_ops[0].layout.items
               if it[0] == 'op']))
    check('查看当前时高亮 RADIOBUT_ON + depress',
          cur_ops and cur_ops[0].icon == 'RADIOBUT_ON'
          and cur_ops[0].depress is True and cur_ops[0].name == m2.name,
          str((cur_ops[0].icon, cur_ops[0].depress) if cur_ops else None))

    rows = snap_rows(rec)
    versions = []
    for op in rows:
        m = re.match(r'v(\d+)\s*·', op.text)
        versions.append(int(m.group(1)) if m else -1)
    check('12 个快照画出 12 行', len(rows) == 12, str(len(rows)))
    check('版本号倒序 v12 → v1', versions == list(range(12, 0, -1)),
          str(versions))
    check('每行只有单个 snap_show 按钮',
          all(len([it for it in o.layout.items
                   if it[0] == 'op']) == 1 for o in rows))
    check('列表行不再内联应用/备注/删除',
          not any(it[1].idname in {'curve_hair.snap_apply',
                                   'curve_hair.snap_set_note',
                                   'curve_hair.snap_delete'}
                  for o in rows for it in o.layout.items if it[0] == 'op'))
    check('编号完整：v1 / v2 / v12 不补零',
          any(o.text.startswith('v1 ·') for o in rows)
          and any(o.text.startswith('v2 ·') for o in rows)
          and any(o.text.startswith('v12 ·') for o in rows)
          and not any('v001' in o.text or 'v012' in o.text for o in rows),
          str([o.text for o in rows[:2]] + [o.text for o in rows[-1:]]))
    check('有备注显示备注，无备注显示时间',
          any(o.text == 'v1 · 备注1' for o in rows)
          and any(re.match(r'^v2 · \d{2}-\d{2} \d{2}:\d{2}$', o.text)
                  for o in rows),
          str([o.text for o in rows]))
    check('未预览时所有快照行 RADIOBUT_OFF / 不按下',
          all(o.icon == 'RADIOBUT_OFF' and o.depress is False for o in rows),
          str([(o.text, o.icon, o.depress) for o in rows[:3]]))

    # 无顶部横幅 / 冗余退出按钮 / 冗余切换按钮
    all_labels = labels_of(rec)
    all_texts = [o.text for o in ops_of(rec)]
    check('没有「正在预览」横幅',
          not any('正在预览' in t for t in all_labels), str(all_labels[:5]))
    check('没有退出预览按钮',
          not ops(rec, 'curve_hair.snap_hide_all'), str(all_texts))
    check('没有独立的「预览 vN / 切回原对象」按钮',
          not any(t.startswith('预览 v') or t == '切回原对象' for t in all_texts),
          str(all_texts))

    # 0 个快照：不画「当前（最新）」
    m0 = mk_mesh('ux.empty.mesh')
    root, rec = draw_panel(m0, sc)
    check('0 个快照时不画「当前（最新）」',
          not ops(rec, 'curve_hair.snap_show_original'),
          str([o.text for o in ops_of(rec)]))
    check('0 个快照显示空状态提示',
          any('这个对象还没有快照' in t for t in labels_of(rec)),
          str(labels_of(rec)))
    check('0 个快照仍可拍第一张',
          bool(ops(rec, 'curve_hair.snap_create')))

    # 空状态里的关联提示：竖排（label 一行，切换按钮下一行全宽）
    prof_h = mk_prof('ux.hint.prof')
    hair_h = mk_curve('ux.hint.curve')
    add_c2t(hair_h, prof_h)
    HS.migrate_object(hair_h, 'ux_g1')
    baked_h = mk_mesh('ux.hint.baked')
    MK.set_baked_source(baked_h, hair_h)
    HS.migrate_object(baked_h, 'ux_g1')
    OS.create_snapshot(baked_h, '烘焙版')
    root, rec = draw_panel(hair_h, sc)
    hint_labels = [t for t in labels_of(rec) if '关联的「ux.hint.baked」' in t]
    hint_ops = [o for o in ops(rec, 'curve_hair.snap_select_object')
                if o.text == '切换过去']
    check('关联提示 label 独立一行显示', bool(hint_labels), str(hint_labels))
    check('关联切换按钮全宽且指向烘焙网格',
          hint_ops and hint_ops[0].name == baked_h.name
          and len([it for it in hint_ops[0].layout.items
                   if it[0] == 'op']) == 1,
          str([(o.text, o.name) for o in hint_ops]))

    # ============================================================ 2) 连续单选
    P('\n=== 2) 连续单选切换：当前 → v1 → v2 → 当前')
    OS.exit_all_previews(bpy.context)
    v1, v2, v3 = snap_list[0], snap_list[1], snap_list[2]

    set_active(m2)
    res = bpy.ops.curve_hair.snap_show(name=v1.name, toggle=False)
    check('点 v1 执行成功', res == {'FINISHED'}, str(res))
    check('看 v1：v1 可见 / 原对象隐藏',
          v1.hide_viewport is False and m2.hide_viewport is True,
          f'{v1.hide_viewport} {m2.hide_viewport}')
    root, rec = draw_panel(m2, sc)
    cur = ops(rec, 'curve_hair.snap_show_original')[0]
    row_v1 = [o for o in snap_rows(rec) if o.name == v1.name][0]
    row_v2 = [o for o in snap_rows(rec) if o.name == v2.name][0]
    check('看 v1：当前行 OFF、v1 行 ON',
          cur.icon == 'RADIOBUT_OFF' and cur.depress is False
          and row_v1.icon == 'RADIOBUT_ON' and row_v1.depress is True
          and row_v2.icon == 'RADIOBUT_OFF' and row_v2.depress is False,
          str((cur.icon, row_v1.icon, row_v2.icon)))

    res = bpy.ops.curve_hair.snap_show(name=v2.name, toggle=False)
    check('点 v2 执行成功', res == {'FINISHED'}, str(res))
    check('看 v2：v2 可见 / v1 隐藏',
          v2.hide_viewport is False and v1.hide_viewport is True,
          f'{v2.hide_viewport} {v1.hide_viewport}')
    root, rec = draw_panel(m2, sc)
    cur = ops(rec, 'curve_hair.snap_show_original')[0]
    row_v1 = [o for o in snap_rows(rec) if o.name == v1.name][0]
    row_v2 = [o for o in snap_rows(rec) if o.name == v2.name][0]
    check('看 v2：当前行 OFF、v2 行 ON',
          cur.icon == 'RADIOBUT_OFF' and cur.depress is False
          and row_v2.icon == 'RADIOBUT_ON' and row_v2.depress is True
          and row_v1.icon == 'RADIOBUT_OFF' and row_v1.depress is False,
          str((cur.icon, row_v1.icon, row_v2.icon)))

    res = bpy.ops.curve_hair.snap_show_original(name=m2.name)
    check('点「当前（最新）」执行成功', res == {'FINISHED'}, str(res))
    check('切回当前：原对象可见 / 全部快照隐藏',
          m2.hide_viewport is False
          and all(s.hide_viewport for s in OS.list_snapshots(m2)),
          f'{m2.hide_viewport} {[s.hide_viewport for s in OS.list_snapshots(m2)]}')
    root, rec = draw_panel(m2, sc)
    cur = ops(rec, 'curve_hair.snap_show_original')[0]
    check('切回当前：当前行 ON、快照行全 OFF',
          cur.icon == 'RADIOBUT_ON' and cur.depress is True
          and all(o.icon == 'RADIOBUT_OFF' and o.depress is False
                  for o in snap_rows(rec)),
          str(cur.icon))
    check('切换过程中始终没有退出预览按钮',
          not any(o.idname == 'curve_hair.snap_hide_all' for o in ops_of(rec)))

    # ============================================================ 3) 操作栏
    P('\n=== 3) 操作栏「所见即所选」')
    OS.exit_all_previews(bpy.context)
    root, rec = draw_panel(m2, sc)
    ids = [o.idname for o in ops_of(rec)]
    check('看当前：只画拍快照，不画应用/备注/删除',
          'curve_hair.snap_create' in ids
          and not ({'curve_hair.snap_apply', 'curve_hair.snap_set_note',
                    'curve_hair.snap_delete'} & set(ids)), str(ids))

    set_active(m2)
    bpy.ops.curve_hair.snap_show(name=v1.name, toggle=False)
    root, rec = draw_panel(m2, sc)
    ids = [o.idname for o in ops_of(rec)]
    check('看 v1：画出应用/备注/删除',
          {'curve_hair.snap_apply', 'curve_hair.snap_set_note',
           'curve_hair.snap_delete'} <= set(ids), str(ids))
    check('看 v1：也保留拍快照', 'curve_hair.snap_create' in ids, str(ids))
    check('看 v1：详情行含版本与时间',
          any(re.match(r'^v1 · \d{2}-\d{2} \d{2}:\d{2}', t)
              for t in labels_of(rec)), str(labels_of(rec)))
    check('看 v1：有备注时单独显示备注行',
          any(t == '备注：备注1' for t in labels_of(rec)),
          str(labels_of(rec)))
    apply_ops = ops(rec, 'curve_hair.snap_apply')
    check('正常快照应用按钮可用（未禁用）',
          apply_ops and apply_ops[0].layout.enabled is True
          and apply_ops[0].enabled is True,
          str([(o.enabled, o.layout.enabled) for o in apply_ops]))

    prof = mk_prof('ux.broken.prof')
    hair_bad = mk_curve('ux.broken.hair')
    add_c2t(hair_bad, prof)
    HS.migrate_object(hair_bad, 'ux_g1')
    snap_bad = OS.create_snapshot(hair_bad, '坏快照')
    p_bad = OS.snapshot_profile_ob(snap_bad)
    bpy.data.objects.remove(p_bad, do_unlink=True)
    check('轮廓副本删除后判定损坏', OS.snap_is_broken(snap_bad) is True)
    OS.show_snapshot(snap_bad)
    root, rec = draw_panel(hair_bad, sc)
    bad_rows = [o for o in snap_rows(rec) if '轮廓丢失' in o.text]
    bad_apply = ops(rec, 'curve_hair.snap_apply')
    check('损坏行文案「轮廓丢失」且 alert',
          bad_rows and bad_rows[0].layout.alert is True,
          str([(o.text, o.layout.alert) for o in bad_rows]))
    check('损坏时应用按钮放在 enabled=False 的子容器',
          bad_apply and bad_apply[0].layout.enabled is False
          and bad_apply[0].enabled is True
          and bad_apply[0].container_enabled is False,
          str([(o.enabled, o.container_enabled, o.layout.enabled)
               for o in bad_apply]))
    OS.show_original(hair_bad)

    # 撤销栈：纯切换不 UNDO，真正改数据才 UNDO
    check('snap_show 不含 UNDO',
          'UNDO' not in OS.CH_OT_snap_show.bl_options,
          str(OS.CH_OT_snap_show.bl_options))
    check('snap_show_original 不含 UNDO',
          'UNDO' not in OS.CH_OT_snap_show_original.bl_options,
          str(OS.CH_OT_snap_show_original.bl_options))
    for cls, nm in ((OS.CH_OT_snap_create, 'snap_create'),
                    (OS.CH_OT_snap_apply, 'snap_apply'),
                    (OS.CH_OT_snap_delete, 'snap_delete'),
                    (OS.CH_OT_snap_set_note, 'snap_set_note'),
                    (OS.CH_OT_snap_restore_orphan, 'snap_restore_orphan')):
        check(f'{nm} 仍含 UNDO', 'UNDO' in cls.bl_options,
              str(cls.bl_options))

    # ============================================================ 4) 焦点归位
    P('\n=== 4) 焦点离开自动归位（不抢占新选中对象）')
    OS.exit_all_previews(bpy.context)
    a = mk_mesh('ux.focus.a')
    b = mk_mesh('ux.focus.b')
    sa = OS.create_snapshot(a, '焦点')
    uid_a = MK.curve_uid(a)

    set_active(a)
    bpy.ops.curve_hair.snap_show(name=sa.name, toggle=False)
    check('进入查看：a 隐藏 / 快照可见',
          a.hide_viewport is True and sa.hide_viewport is False,
          f'{a.hide_viewport} {sa.hide_viewport}')
    check('进入查看：uid 加入监控', uid_a in OS._WATCHED_PREVIEWS,
          str(OS._WATCHED_PREVIEWS))

    set_active(b)
    OS.auto_restore_unfocused_previews(bpy.context)
    check('切到 obj2 后自动归位：原对象恢复 / 快照隐藏',
          a.hide_viewport is False and sa.hide_viewport is True,
          f'{a.hide_viewport} {sa.hide_viewport}')
    check('自动归位后 active_object 仍是 obj2',
          bpy.context.view_layer.objects.active is b,
          str(getattr(bpy.context.view_layer.objects.active, 'name', None)))
    check('自动归位后监控记录清理', uid_a not in OS._WATCHED_PREVIEWS,
          str(OS._WATCHED_PREVIEWS))

    # active=None（点空白 / 删对象）
    set_active(a)
    bpy.ops.curve_hair.snap_show(name=sa.name, toggle=False)
    set_active(None)
    OS.auto_restore_unfocused_previews(bpy.context)
    check('active=None 时同样自动归位',
          a.hide_viewport is False and sa.hide_viewport is True,
          f'{a.hide_viewport} {sa.hide_viewport}')
    check('active=None 时保持 None（不抢占）',
          bpy.context.view_layer.objects.active is None,
          str(getattr(bpy.context.view_layer.objects.active, 'name', None)))

    # 选中该对象自己的快照对象时不误藏
    set_active(a)
    bpy.ops.curve_hair.snap_show(name=sa.name, toggle=False)
    set_active(sa)
    OS.auto_restore_unfocused_previews(bpy.context)
    check('点选自己的快照时不误藏',
          sa.hide_viewport is False and a.hide_viewport is True,
          f'{sa.hide_viewport} {a.hide_viewport}')
    check('点选自己的快照时仍保持监控', uid_a in OS._WATCHED_PREVIEWS,
          str(OS._WATCHED_PREVIEWS))

    # depsgraph handler 也能触发归位
    set_active(a)
    bpy.ops.curve_hair.snap_show(name=sa.name, toggle=False)
    set_active(b)
    OS.on_depsgraph_update(sc, bpy.context.evaluated_depsgraph_get())
    check('depsgraph handler 触发自动归位',
          a.hide_viewport is False and sa.hide_viewport is True,
          f'{a.hide_viewport} {sa.hide_viewport}')
    check('depsgraph 归位后 active 仍是 obj2',
          bpy.context.view_layer.objects.active is b,
          str(getattr(bpy.context.view_layer.objects.active, 'name', None)))
    OS.show_original(a)

    # ============================================================ 5) 编辑模式
    P('\n=== 5) 编辑模式无缝往返')
    OS.exit_all_previews(bpy.context)
    em = mk_mesh('ux.edit.mesh')
    es = OS.create_snapshot(em, '编辑往返')
    uid_e = MK.curve_uid(em)
    set_active(em)
    entered = False
    try:
        bpy.ops.object.mode_set(mode='EDIT')
        entered = bpy.context.mode.startswith('EDIT')
    except Exception as e:
        P('  进入编辑模式失败:', repr(e))
    check('能进入 EDIT 模式', entered, str(bpy.context.mode))

    res = bpy.ops.curve_hair.snap_show(name=es.name, toggle=False)
    check('看快照后切到 OBJECT 模式',
          res == {'FINISHED'} and bpy.context.mode == 'OBJECT',
          f"{res} {bpy.context.mode}")
    check('看快照：快照可见 / 原对象隐藏',
          es.hide_viewport is False and em.hide_viewport is True,
          f'{es.hide_viewport} {em.hide_viewport}')
    check('记录「待返回编辑模式」', uid_e in OS._RETURN_TO_EDIT,
          str(OS._RETURN_TO_EDIT))

    res = bpy.ops.curve_hair.snap_show_original(name=em.name)
    check('切回当前：原对象可见 / 快照隐藏',
          res == {'FINISHED'} and em.hide_viewport is False
          and es.hide_viewport is True,
          f'{em.hide_viewport} {es.hide_viewport}')
    check('自动恢复 EDIT 模式',
          bpy.context.mode.startswith('EDIT'), str(bpy.context.mode))
    check('恢复 EDIT 后 active 是原对象',
          bpy.context.view_layer.objects.active is em,
          str(getattr(bpy.context.view_layer.objects.active, 'name', None)))
    check('返回编辑后清理记录', uid_e not in OS._RETURN_TO_EDIT,
          str(OS._RETURN_TO_EDIT))
    try:
        bpy.ops.object.mode_set(mode='OBJECT')
    except Exception:
        pass

    # 中途点选别的物体：自动归位但绝不强切编辑模式
    other = mk_mesh('ux.edit.other')
    set_active(em)
    try:
        bpy.ops.object.mode_set(mode='EDIT')
    except Exception:
        pass
    bpy.ops.curve_hair.snap_show(name=es.name, toggle=False)
    set_active(other)
    OS.auto_restore_unfocused_previews(bpy.context)
    check('编辑态中途点选别的物体：原对象恢复显示',
          em.hide_viewport is False and es.hide_viewport is True,
          f'{em.hide_viewport} {es.hide_viewport}')
    check('自动归位不强切 EDIT 模式',
          not bpy.context.mode.startswith('EDIT'), str(bpy.context.mode))
    check('自动归位清理待返回编辑记录', uid_e not in OS._RETURN_TO_EDIT,
          str(OS._RETURN_TO_EDIT))
    OS.show_original(em)

    # ============================================================ 6) 删除/新建
    P('\n=== 6) 删除正在看的快照 / 看着旧快照拍快照')
    OS.exit_all_previews(bpy.context)
    d = mk_mesh('ux.delete.mesh')
    d1 = OS.create_snapshot(d, 'v1')
    d2 = OS.create_snapshot(d, 'v2')
    set_active(d)
    bpy.ops.curve_hair.snap_show(name=d1.name, toggle=False)
    d1_name = d1.name
    check('删前正在看 d1', d1.hide_viewport is False and d.hide_viewport is True,
          f'{d1.hide_viewport} {d.hide_viewport}')
    res = bpy.ops.curve_hair.snap_delete(name=d1.name)
    check('删除正在看的快照成功', res == {'FINISHED'}, str(res))
    check('d1 已从数据中移除',
          bpy.data.objects.get(d1_name) is None, str(d1_name))
    check('删完自动切回原对象（视口不空）',
          d.hide_viewport is False and OS.current_preview_of(d) is None,
          f'{d.hide_viewport} {OS.current_preview_of(d)}')
    check('另一个快照保持隐藏', d2.hide_viewport is True,
          str(d2.hide_viewport))

    c = mk_mesh('ux.create.preview.mesh')
    c1 = OS.create_snapshot(c, '旧版本')
    set_active(c)
    bpy.ops.curve_hair.snap_show(name=c1.name, toggle=False)
    n_before = len(OS.list_snapshots(c))
    check('拍新快照前正在看旧版本',
          c.hide_viewport is True and c1.hide_viewport is False,
          f'{c.hide_viewport} {c1.hide_viewport}')
    res = bpy.ops.curve_hair.snap_create()
    check('看着旧快照拍快照成功', res == {'FINISHED'}, str(res))
    check('快照数量 +1', len(OS.list_snapshots(c)) == n_before + 1,
          str(len(OS.list_snapshots(c))))
    check('拍完自动切回「当前（最新）」',
          c.hide_viewport is False and OS.current_preview_of(c) is None,
          f'{c.hide_viewport} {OS.current_preview_of(c)}')
    check('拍完所有快照保持隐藏',
          all(s.hide_viewport for s in OS.list_snapshots(c)),
          str([s.hide_viewport for s in OS.list_snapshots(c)]))

    # ============================================================ 7) 视图隐藏
    P('\n=== 7) 视图模式隐藏时「当前」行微提示')
    HS.ensure_group('ux_viewmode')
    hv = mk_curve('ux.view.curve')
    HS.migrate_object(hv, 'ux_viewmode')
    OS.create_snapshot(hv, '视图')
    HS.apply_view_mode('MESH')      # 只看网格 → 曲线被隐藏
    set_active(hv)
    root, rec = draw_panel(hv, sc)
    cur_ops = ops(rec, 'curve_hair.snap_show_original')
    check('MESH 模式下曲线第 1 行提示「视图隐藏」',
          cur_ops and '视图隐藏' in cur_ops[0].text,
          str(cur_ops[0].text if cur_ops else None))
    HS.apply_view_mode('CURVE')
    root, rec = draw_panel(hv, sc)
    cur_ops = ops(rec, 'curve_hair.snap_show_original')
    check('CURVE 模式下不再提示视图隐藏',
          cur_ops and '视图隐藏' not in cur_ops[0].text,
          str(cur_ops[0].text if cur_ops else None))
    HS.apply_view_mode('MESH')

    # ============================================================ 8) 总览/只读
    P('\n=== 8) 底部总览文案 / Panel.draw 只读 / 图标')
    owners = OS.list_snapshot_owners()
    total = sum(e['count'] for e in owners)
    sc[OS.OVERVIEW_OPEN] = False
    root, rec = draw_panel(m2, sc)
    toggle_ops = ops(rec, 'curve_hair.snap_toggle_overview')
    expect = f'全部快照 ({len(owners)} 对象 · {total} 版本)'
    check('总览按钮同时标注对象数与版本数',
          toggle_ops and toggle_ops[0].text == expect,
          str(toggle_ops[0].text if toggle_ops else None) + ' vs ' + expect)
    check('折叠时用 TRIA_RIGHT',
          toggle_ops and toggle_ops[0].icon == 'TRIA_RIGHT',
          str(toggle_ops[0].icon if toggle_ops else None))

    panel_cls = next((n for n in src_tree.body
                      if isinstance(n, ast.ClassDef)
                      and n.name == 'CH_PT_object_snaps'), None)
    draw_fn = next((n for n in (panel_cls.body if panel_cls else [])
                    if isinstance(n, ast.FunctionDef) and n.name == 'draw'), None)
    writes = []
    if draw_fn is not None:
        for node in ast.walk(draw_fn):
            if isinstance(node, ast.Assign):
                targets = node.targets
            elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
                targets = [node.target]
            else:
                targets = []
            for t in targets:
                if isinstance(t, ast.Subscript):
                    writes.append(f'line {node.lineno}')
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                    and node.func.id in {'setattr', 'delattr'}:
                writes.append(f'line {node.lineno}:{node.func.id}')
    check('AST：Panel.draw 不写 ob[...] / scene[...]', not writes, str(writes))

    before_sc = set(sc.keys())
    before_ob = set(m2.keys())
    try:
        draw_panel(m2, sc)
        real_ok = True
        real_err = ''
    except Exception as e:
        real_ok = False
        real_err = f'{type(e).__name__}: {e}'
    check('真实调用 Panel.draw 不抛异常', real_ok, real_err)
    check('Panel.draw 前后 scene 自定义属性未变',
          set(sc.keys()) == before_sc,
          f'{before_sc} -> {set(sc.keys())}')
    check('Panel.draw 前后对象自定义属性未变',
          set(m2.keys()) == before_ob,
          f'{before_ob} -> {set(m2.keys())}')

    icons = set()

    def collect_strings(node):
        for n in ast.walk(node):
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                yield n.value

    for node in ast.walk(src_tree):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg == 'icon':
                    icons.update(collect_strings(kw.value))
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == 'icon':
                    icons.update(collect_strings(node.value))
    valid = set()
    for fn_name in ('operator', 'label'):
        fn = bpy.types.UILayout.bl_rna.functions.get(fn_name)
        if fn is None:
            continue
        valid |= {i.identifier for i in fn.parameters['icon'].enum_items}
    missing = sorted(icons - valid)
    check('全模块图标 0 非法', not missing,
          f'非法: {missing} | 共 {len(icons)} 个: {sorted(icons)}')
    for must in ('RADIOBUT_ON', 'RADIOBUT_OFF', 'CHECKMARK', 'TRASH',
                 'TRIA_RIGHT', 'TRIA_DOWN'):
        check(f'使用到合法图标 {must}', must in icons and must in valid)
    check('源码没有注册任何快捷键',
          not re.search(r'\bkeymaps\b|\bkeymap_items\b|\bkmi\b', src),
          'found keymap symbols')

    # ============================================================ 8.5) 真实 GUI 隐藏后 active_object=None 回归
    P('\n=== 8.5) 点击 v2 隐藏原对象后 context.active_object=None 仍停留列表页')
    # 模拟用户图一→图二场景：点击 v2 后，src.hide_viewport=True，
    # 真实 GUI 的 VIEW_3D 上下文里 context.active_object 变为 None。
    m_gui = mk_mesh('ux.gui_keep')
    bpy.context.view_layer.objects.active = m_gui
    m_gui.select_set(True)
    bpy.ops.curve_hair.snap_create(name=m_gui.name, note='1')
    bpy.ops.curve_hair.snap_create(name=m_gui.name, note='2')
    g_snaps = OS.list_snapshots(m_gui)
    bpy.ops.curve_hair.snap_show(name=g_snaps[-1].name, toggle=False)

    # 情况 A：context.active_object=None，view_layer.objects.active=m_gui
    class _GuiHiddenCtx:
        def __init__(self, vl_act):
            self.active_object = None
            self.scene = bpy.context.scene
            self.view_layer = type('_VL', (), {
                'objects': type('_Objs', (), {'active': vl_act})()
            })()

    rec_a = _FakeLayout()
    OS.CH_PT_object_snaps.draw(_FakeSelf(rec_a), _GuiHiddenCtx(m_gui))
    lbls_a = labels_of(rec_a.rec)
    ops_a = [o.idname for o in ops_of(rec_a.rec)]
    show_ops_a = [o for o in ops_of(rec_a.rec) if o.idname == 'curve_hair.snap_show']
    check('GUI 情况A：绝不退回「先选中一个网格或曲线对象」',
          not any('先选中' in t for t in lbls_a), str(lbls_a))
    check('GUI 情况A：仍画出「当前（最新）」和快照列表且 v2 高亮',
          'curve_hair.snap_show_original' in ops_a
          and len(show_ops_a) == 2
          and any(o.name == g_snaps[-1].name and o.depress for o in show_ops_a),
          str(ops_a))
    check('GUI 情况A：拍快照按钮 poll 仍可用',
          OS.CH_OT_snap_create.poll(_GuiHiddenCtx(m_gui)) is True)

    # 情况 B：极端情况连 view_layer.objects.active 也变 None（仅 _LAST_PREVIEW_UID 存活）
    rec_b = _FakeLayout()
    OS.CH_PT_object_snaps.draw(_FakeSelf(rec_b), _GuiHiddenCtx(None))
    lbls_b = labels_of(rec_b.rec)
    ops_b = [o.idname for o in ops_of(rec_b.rec)]
    show_ops_b = [o for o in ops_of(rec_b.rec) if o.idname == 'curve_hair.snap_show']
    check('GUI 情况B：连 vl.active=None 时也停留在快照列表页且 v2 高亮',
          not any('先选中' in t for t in lbls_b)
          and 'curve_hair.snap_show_original' in ops_b
          and len(show_ops_b) == 2
          and any(o.name == g_snaps[-1].name and o.depress for o in show_ops_b),
          str(ops_b))
    check('GUI 情况B：拍快照按钮 poll 仍可用',
          OS.CH_OT_snap_create.poll(_GuiHiddenCtx(None)) is True)
    # 若基准 active 本身就是 None，auto_restore 不应误把刚点出的 v2 立刻隐藏
    uid_g = MK.curve_uid(m_gui)
    OS._WATCHED_BASE_ACTIVE[uid_g] = None
    OS.auto_restore_unfocused_previews(_GuiHiddenCtx(None))
    check('GUI 情况B：基准为 None 时不误隐藏刚点出的 v2',
          g_snaps[-1].hide_viewport is False)
    # 但只要明确点选了别的物体 m_other，仍立刻自动归位且不抢选中
    m_other = mk_mesh('ux.gui_other')
    OS.auto_restore_unfocused_previews(_FakeCtx(m_other))
    check('GUI 情况B：点选别的物体后立即自动归位',
          g_snaps[-1].hide_viewport is True and m_gui.hide_viewport is False)

    # ============================================================ 8.6) 多 spline 分离与复制防串台/防跳号
    P('\n=== 8.6) 多 spline 分离 (P) 与未纳管复制防串台 / 防跳号')
    from curve_hair import hair_init as HI
    res_sep = HI.create_initial_hair()
    c_sep = res_sep['hair']
    bpy.ops.object.mode_set(mode='OBJECT')
    sp2 = c_sep.data.splines.new('NURBS')
    sp2.points.add(2)
    sp2.points[0].co = (1, 0, 0, 1)
    sp2.points[1].co = (1, -0.5, 0, 1)
    sp2.points[2].co = (1, -1.0, 0, 1)
    sp2.use_endpoint_u = True
    HS.ensure_group('分离测试组')
    HS.migrate_object(c_sep, '分离测试组')
    HS.apply_view_mode('CURVE')
    HS.prime_known_objects()
    bpy.context.view_layer.objects.active = c_sep
    c_sep.select_set(True)

    s_sep1 = OS.create_snapshot(c_sep, '合并v1')
    s_sep2 = OS.create_snapshot(c_sep, '合并v2')
    c_sep[OS.SNAP_SEL] = s_sep2.name
    orig_uid = MK.curve_uid(c_sep)

    # 进编辑模式分离第 2 条 spline
    bpy.ops.object.mode_set(mode='EDIT')
    for s in c_sep.data.splines:
        for p in s.points:
            p.select = False
    for p in c_sep.data.splines[1].points:
        p.select = True
    bpy.ops.curve.separate()
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.context.view_layer.update()
    HS.adopt_new_objects()

    sep_cands = [o for o in bpy.data.objects
                 if o.type == 'CURVE' and o.name.startswith(c_sep.name)
                 and o is not c_sep and not OS.is_snapshot(o)]
    check('P 分离成功产生新曲线对象', len(sep_cands) == 1, str([o.name for o in sep_cands]))
    if sep_cands:
        c_new = sep_cands[0]
        check('分离后原对象仍保留原 hc_uid 与 2 个快照',
              MK.curve_uid(c_sep) == orig_uid and len(OS.list_snapshots(c_sep)) == 2)
        check('分离出的新对象已清掉重复 hc_uid 与快照属性',
              not c_new.get(MK.CURVE_UID)
              and OS.SNAP_LAST_VER not in c_new.keys()
              and OS.SNAP_SEL not in c_new.keys(),
              str(dict(c_new.items())))
        check('分离出的新对象 list_snapshots 为空（绝不串台）',
              OS.list_snapshots(c_new) == [])
        s_new1 = OS.create_snapshot(c_new, '新对象首版')
        check('分离出的新对象首次拍照从 v1 起步（不跳号到 v3）',
              s_new1 is not None and int(s_new1.get(OS.SNAP_VERSION, 0)) == 1,
              str(s_new1.get(OS.SNAP_VERSION) if s_new1 else None))
        check('新对象拍照不影响原对象快照数量',
              len(OS.list_snapshots(c_sep)) == 2
              and MK.curve_uid(c_new) != orig_uid)

    # 未纳管对象直接 copy()（不经过 hair_sets.adopt_new_objects）：双保险兜底
    m_raw = mk_mesh('ux.raw_orig')
    OS.create_snapshot(m_raw, 'r1')
    OS.create_snapshot(m_raw, 'r2')
    m_dup = m_raw.copy()
    m_dup.data = m_raw.data.copy()
    bpy.context.scene.collection.objects.link(m_dup)
    check('未纳管副本（撞 UID）list_snapshots 返回空不串台',
          OS.list_snapshots(m_dup) == [])
    check('未纳管原对象 list_snapshots 仍完整返回 2 个快照',
          len(OS.list_snapshots(m_raw)) == 2)
    s_dup1 = OS.create_snapshot(m_dup, '副本首版')
    check('未纳管副本首次拍照获配新 UID 且从 v1 起步',
          s_dup1 is not None
          and int(s_dup1.get(OS.SNAP_VERSION, 0)) == 1
          and MK.curve_uid(m_dup) != MK.curve_uid(m_raw),
          str(s_dup1.get(OS.SNAP_VERSION) if s_dup1 else None))

    # ============================================================ 9) handlers
    P('\n=== 9) persistent handler 生命周期')
    def contains(coll, fn):
        return any(h is fn for h in coll)

    check('on_depsgraph_update 带 persistent 标记',
          hasattr(OS.on_depsgraph_update, '_bpy_persistent'))
    check('on_load_post 带 persistent 标记',
          hasattr(OS.on_load_post, '_bpy_persistent'))
    check('on_depsgraph_update 已注册',
          contains(bpy.app.handlers.depsgraph_update_post,
                   OS.on_depsgraph_update))
    check('on_load_post 已注册',
          contains(bpy.app.handlers.load_post, OS.on_load_post))

    OS._WATCHED_PREVIEWS.add('ux.fake')
    OS._RETURN_TO_EDIT.add('ux.fake')
    try:
        bpy.ops.wm.read_homefile(use_empty=True)
        loaded = True
    except Exception as e:
        loaded = False
        P('  read_homefile 失败:', repr(e))
    check('read_homefile(use_empty=True) 可执行', loaded)
    check('切文件后 on_depsgraph_update 仍存活',
          contains(bpy.app.handlers.depsgraph_update_post,
                   OS.on_depsgraph_update))
    check('切文件后 on_load_post 仍存活',
          contains(bpy.app.handlers.load_post, OS.on_load_post))
    check('切文件后监控状态被清空',
          not OS._WATCHED_PREVIEWS and not OS._RETURN_TO_EDIT,
          f'{OS._WATCHED_PREVIEWS} {OS._RETURN_TO_EDIT}')

    curve_hair.unregister()
    check('注销后 on_depsgraph_update 已移除',
          not contains(bpy.app.handlers.depsgraph_update_post,
                       OS.on_depsgraph_update))
    check('注销后 on_load_post 已移除',
          not contains(bpy.app.handlers.load_post, OS.on_load_post))
    check('注销后监控集合清空',
          not OS._WATCHED_PREVIEWS and not OS._RETURN_TO_EDIT,
          f'{OS._WATCHED_PREVIEWS} {OS._RETURN_TO_EDIT}')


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
    if fail[0]:
        sys.exit(1)
