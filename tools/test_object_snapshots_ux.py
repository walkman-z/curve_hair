"""对象快照 UX 重构回归测试（v0.70.0）。

覆盖：
  1) 一键秒拍：不弹窗、直接 execute、自动记录 hc_snap_sel、原对象保持可见
  2) 窄面板布局：单行单按钮、版本号完整、倒序、顶部单个合并 label
  3) Toggle 对比：点开预览 / 再点切回原对象
  4) 预览态横幅：任何选中状态都置顶；无预览时不画冗余退出按钮
  5) exit_all_previews / snap_hide_all：隐藏快照同时恢复被隐藏的原对象
  6) 损坏快照的「应用」按钮位于 enabled=False 的子布局容器
  7) 孤儿快照恢复：剥离 hc_snap_*、移出集合、曲线轮廓副本一起恢复
  8) 曲线 ↔ 烘焙网格关联提示
  9) list_snapshot_owners / 全局总览折叠严格保持 Panel.draw() 只读
 10) 全模块图标枚举 0 非法图标；没有注册任何快捷键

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
            ob.hide_set(False)
        except Exception:
            pass
        try:
            ob.select_set(True)
        except Exception:
            pass
    try:
        bpy.context.view_layer.objects.active = ob
    except Exception:
        pass


def make_orphan(snap_source):
    """删除快照对应的源对象，制造孤儿快照。"""
    import bpy
    bpy.data.objects.remove(snap_source, do_unlink=True)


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


def labels_of(rec):
    return [x[1] for x in rec if x[0] == 'label']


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

    # ============================================================ 1) 一键秒拍
    P('\n=== 1) 一键秒拍（不弹窗、自动选定、原对象保持可见）')
    m1 = mk_mesh('ux.create.mesh')
    set_active(m1)
    res = bpy.ops.curve_hair.snap_create()
    check('bpy.ops 直接执行成功（无弹窗）', res == {'FINISHED'}, str(res))
    snaps1 = OS.list_snapshots(m1)
    check('确实创建了 1 个快照', len(snaps1) == 1, str(len(snaps1)))
    s1 = snaps1[0] if snaps1 else None
    check('快照备注默认空', s1 is not None and not s1.get(OS.SNAP_NOTE),
          str(s1.get(OS.SNAP_NOTE) if s1 else None))
    check('自动记录 hc_snap_sel',
          s1 is not None and m1.get(OS.SNAP_SEL) == s1.name,
          f'{m1.get(OS.SNAP_SEL)} vs {getattr(s1, "name", None)}')
    check('拍完原对象仍可见（不打断建模）',
          m1.hide_viewport is False, str(m1.hide_viewport))
    check('新快照默认隐藏',
          s1 is not None and s1.hide_viewport is True,
          str(getattr(s1, 'hide_viewport', None)))
    check('CH_OT_snap_create 不定义 invoke 弹窗',
          'invoke' not in OS.CH_OT_snap_create.__dict__)

    class _OpSelf:
        note = ''

        def __init__(self):
            self.reports = []

        def report(self, level, msg):
            self.reports.append((set(level), msg))

    fake_self = _OpSelf()
    res2 = OS.CH_OT_snap_create.execute(fake_self, _FakeCtx(m1, sc))
    msgs = [m for _lv, m in fake_self.reports]
    check('execute 直接返回 FINISHED', res2 == {'FINISHED'}, str(res2))
    check('状态栏 report 含「已拍摄快照 v」',
          any('已拍摄快照 v' in m for m in msgs), str(msgs))
    check('第二次秒拍版本递增为 v2',
          any(OS._version_of(s) == 2 for s in OS.list_snapshots(m1)),
          str([OS._version_of(s) for s in OS.list_snapshots(m1)]))

    # ============================================================ 2) 窄面板
    P('\n=== 2) 窄面板布局：单行单按钮 / 版本号完整 / 倒序')
    OS.exit_all_previews(bpy.context)
    m2 = mk_mesh('ux.list.mesh')
    snap_list = []
    for i in range(12):
        note = '' if i % 2 else f'备注{i + 1}'
        snap_list.append(OS.create_snapshot(m2, note))
    m2[OS.SNAP_SEL] = snap_list[4].name
    root, rec = draw_panel(m2, sc)
    ids = [x[1].idname for x in rec if x[0] == 'op']

    cur_labels = [t for t in labels_of(rec) if t.startswith('当前：')]
    check('顶部当前对象只有一个合并 label', len(cur_labels) == 1,
          str(cur_labels))
    check('当前对象 label 占满一行（名字+类型合并）',
          cur_labels and cur_labels[0] == '当前：ux.list.mesh（网格）',
          str(cur_labels))

    rows = [x[1] for x in rec if x[0] == 'op'
            and x[1].idname == 'curve_hair.snap_show' and ' · ' in x[1].text]
    check('12 个快照画出 12 个列表行按钮', len(rows) == 12, str(len(rows)))
    row_versions = []
    for op in rows:
        m = re.match(r'v(\d+)\s*·', op.text)
        row_versions.append(int(m.group(1)) if m else -1)
    check('列表按版本号倒序（最新在最上）',
          row_versions == list(range(12, 0, -1)), str(row_versions))
    check('v1 / v2 / v12 编号完整不补零',
          any(r.text.startswith('v1 ·') for r in rows)
          and any(r.text.startswith('v2 ·') for r in rows)
          and any(r.text.startswith('v12 ·') for r in rows),
          str([r.text for r in rows[:2]] + [r.text for r in rows[-1:]]))
    check('没有 v001 / v012 这种三位补零',
          not any('v001' in r.text or 'v012' in r.text for r in rows),
          str([r.text for r in rows]))

    single_ok = True
    inline_extra = []
    for op in rows:
        op_items = [it for it in op.layout.items if it[0] == 'op']
        if len(op_items) != 1 or op_items[0][1].idname != 'curve_hair.snap_show':
            single_ok = False
        inline_extra += [it[1].idname for it in op_items
                         if it[1].idname in {'curve_hair.snap_apply',
                                             'curve_hair.snap_set_note',
                                             'curve_hair.snap_delete'}]
    check('每个快照行只放一个主按钮', single_ok)
    check('列表行内不再塞 apply/note/delete', not inline_extra,
          str(inline_extra))
    check('选定快照行用 RADIOBUT_ON 标识',
          any(r.icon == 'RADIOBUT_ON' and r.name == snap_list[4].name
              for r in rows),
          str([(r.name, r.icon, r.depress) for r in rows[:3]]))
    check('主操作栏画出「拍快照」',
          any(x[1].text == '拍快照' for x in rec
              if x[0] == 'op' and x[1].idname == 'curve_hair.snap_create'))
    check('选定快照详情行显示含轮廓/时间信息',
          any(' · ' in t and ('备注' not in t) for t in labels_of(rec)),
          str(labels_of(rec)[:6]))

    # ============================================================ 3) Toggle
    P('\n=== 3) Toggle 对比：点开预览 / 再点切回原对象')
    OS.exit_all_previews(bpy.context)
    target = snap_list[-1]
    res = bpy.ops.curve_hair.snap_show(name=target.name, toggle=True)
    check('点未预览快照进入预览', res == {'FINISHED'}, str(res))
    check('预览时快照可见 / 源对象隐藏',
          target.hide_viewport is False and m2.hide_viewport is True,
          f'snap={target.hide_viewport} src={m2.hide_viewport}')
    check('预览时自动记录 hc_snap_sel',
          m2.get(OS.SNAP_SEL) == target.name,
          str(m2.get(OS.SNAP_SEL)))
    res = bpy.ops.curve_hair.snap_show(name=target.name, toggle=True)
    check('再点同一快照切回原对象', res == {'FINISHED'}, str(res))
    check('切回后源对象可见 / 快照隐藏',
          target.hide_viewport is True and m2.hide_viewport is False,
          f'snap={target.hide_viewport} src={m2.hide_viewport}')
    check('切回后仍保持选定该快照',
          m2.get(OS.SNAP_SEL) == target.name, str(m2.get(OS.SNAP_SEL)))

    # ============================================================ 4) 横幅
    P('\n=== 4) 预览态横幅：置顶显示、无预览不冗余')
    OS.exit_all_previews(bpy.context)
    m3 = mk_mesh('ux.preview.mesh')
    s3 = OS.create_snapshot(m3, '')
    OS.show_snapshot(s3)
    root, rec = draw_panel(None, sc)
    first_box = root.children[0] if root.children else None
    check('active_object=None 时横幅仍在最顶部',
          first_box is not None and first_box.alert is True)
    banner_labels = [t for t in labels_of(rec) if '正在预览：' in t]
    check('横幅显示源对象名与版本号',
          banner_labels and 'ux.preview.mesh' in banner_labels[0]
          and 'v1' in banner_labels[0], str(banner_labels))
    exit_ops = [x[1] for x in rec if x[0] == 'op'
                and x[1].idname == 'curve_hair.snap_hide_all']
    check('横幅带全宽退出预览按钮',
          len(exit_ops) == 1 and exit_ops[0].layout is first_box,
          str([(o.text, o.layout is first_box) for o in exit_ops]))

    other = mk_mesh('ux.no.snaps.mesh')
    root, rec = draw_panel(other, sc)
    first_box = root.children[0] if root.children else None
    check('选中另一个无快照对象时横幅仍置顶',
          first_box is not None and first_box.alert is True)
    check('横幅仍在（退出按钮存在）',
          any(x[1].idname == 'curve_hair.snap_hide_all'
              for x in rec if x[0] == 'op'))

    m5 = mk_mesh('ux.preview.two')
    s5 = OS.create_snapshot(m5, '')
    OS.show_snapshot(s5)
    root, rec = draw_panel(m2, sc)
    multi = [t for t in labels_of(rec) if '个对象正在预览快照' in t]
    check('多个对象预览时横幅显示数量', bool(multi), str(multi))

    OS.exit_all_previews(bpy.context)
    root, rec = draw_panel(m2, sc)
    check('无预览时不再画冗余退出按钮',
          not any(x[1].idname == 'curve_hair.snap_hide_all'
                  for x in rec if x[0] == 'op'),
          str([x[1].idname for x in rec if x[0] == 'op']))

    # ============================================================ 5) 退出恢复
    P('\n=== 5) exit_all_previews / snap_hide_all 恢复被隐藏的原对象')
    OS.exit_all_previews(bpy.context)
    HS.set_group_visible('ux_g1', True)
    m6 = mk_mesh('ux.managed.mesh')
    HS.migrate_object(m6, 'ux_g1')
    s6 = OS.create_snapshot(m6, '')
    m7 = mk_mesh('ux.unmanaged.mesh')
    s7 = OS.create_snapshot(m7, '')
    OS.show_snapshot(s6)
    OS.show_snapshot(s7)
    check('预览时两个源对象都被隐藏',
          m6.hide_viewport is True and m7.hide_viewport is True,
          f'{m6.hide_viewport} {m7.hide_viewport}')
    set_active(mk_mesh('ux.active.other'))
    res = bpy.ops.curve_hair.snap_hide_all()
    check('snap_hide_all 执行成功', res == {'FINISHED'}, str(res))
    check('退出后快照全部隐藏',
          s6.hide_viewport is True and s7.hide_viewport is True,
          f'{s6.hide_viewport} {s7.hide_viewport}')
    check('受管对象按 desired_visible 恢复显示',
          m6.hide_viewport is False, str(m6.hide_viewport))
    check('未纳管对象恢复 hide_viewport=False',
          m7.hide_viewport is False, str(m7.hide_viewport))

    # 自动选中恢复后的原对象
    OS.show_snapshot(s6)
    set_active(None)
    n = OS.exit_all_previews(bpy.context)
    check('exit_all_previews 返回退出数量', n >= 1, str(n))
    check('active_object 为空时自动选中恢复的原对象',
          bpy.context.view_layer.objects.active == m6,
          str(getattr(bpy.context.view_layer.objects.active, 'name', None)))

    # 隐藏分组里恢复仍要遵循 desired_visible
    HS.set_group_visible('ux_g1', False)
    OS.show_snapshot(s6)
    OS.exit_all_previews(bpy.context)
    check('受管对象在隐藏分组里不被强行点亮',
          m6.hide_viewport is True, str(m6.hide_viewport))
    HS.set_group_visible('ux_g1', True)

    # API 的 restore_originals=True 同样要恢复源对象
    OS.show_snapshot(s7)
    OS.hide_all_snapshots(restore_originals=True)
    check('hide_all_snapshots(restore_originals=True) 恢复源对象',
          s7.hide_viewport is True and m7.hide_viewport is False,
          f'snap={s7.hide_viewport} src={m7.hide_viewport}')

    # ============================================================ 6) 损坏禁用
    P('\n=== 6) 损坏快照：应用按钮位于 enabled=False 的子布局')
    prof = mk_prof('ux.broken.prof')
    hair = mk_curve('ux.broken.hair')
    add_c2t(hair, prof)
    HS.migrate_object(hair, 'ux_g1')
    snap_bad = OS.create_snapshot(hair, '坏快照')
    hair[OS.SNAP_SEL] = snap_bad.name
    p_bad = OS.snapshot_profile_ob(snap_bad)
    bpy.data.objects.remove(p_bad, do_unlink=True)
    check('轮廓副本删除后判定损坏', OS.snap_is_broken(snap_bad) is True)
    root, rec = draw_panel(hair, sc)
    apply_ops = [x[1] for x in rec if x[0] == 'op'
                 and x[1].idname == 'curve_hair.snap_apply']
    check('仍画出应用按钮', bool(apply_ops), str(len(apply_ops)))
    check('应用按钮真正位于 enabled=False 的子布局',
          apply_ops and apply_ops[0].layout.enabled is False,
          str([(o.enabled, o.container_enabled, o.layout.enabled)
               for o in apply_ops]))
    check('不是写无效的 op.enabled=False',
          apply_ops and apply_ops[0].enabled is True
          and apply_ops[0].container_enabled is False,
          str([(o.enabled, o.container_enabled) for o in apply_ops]))
    broken_rows = [x[1] for x in rec if x[0] == 'op'
                   and x[1].idname == 'curve_hair.snap_show'
                   and '轮廓丢失' in x[1].text]
    check('损坏行显示「轮廓丢失」且 alert=True',
          broken_rows and broken_rows[0].layout.alert is True,
          str([(r.text, r.layout.alert) for r in broken_rows]))
    ok_bad, msg_bad = OS.apply_snapshot(snap_bad, hair)
    check('底层 apply 仍拒绝损坏快照', ok_bad is False, msg_bad)
    try:
        res = bpy.ops.curve_hair.snap_apply(name=snap_bad.name)
    except RuntimeError:
        # bpy.ops 会把 report({'ERROR'}) 升级成异常，本质仍是 CANCELLED
        res = {'CANCELLED'}
    check('算子 execute 同样拦截损坏快照', res == {'CANCELLED'}, str(res))

    # ============================================================ 7) 孤儿恢复
    P('\n=== 7) 孤儿快照恢复（含曲线轮廓副本）')
    prof_o = mk_prof('ux.orphan.prof')
    hair_o = mk_curve('ux.orphan.hair')
    add_c2t(hair_o, prof_o)
    HS.migrate_object(hair_o, 'ux_g1')
    snap_o = OS.create_snapshot(hair_o, '孤儿')
    p_o = OS.snapshot_profile_ob(snap_o)
    uid_o = MK.curve_uid(hair_o)
    check('孤儿测试：轮廓副本存在', p_o is not None,
          getattr(p_o, 'name', None))
    check('源对象还在时不能恢复', OS.restore_orphan_snapshot(snap_o) is None)
    make_orphan(hair_o)
    check('源对象已删除', OS._find_source(uid_o) is None)
    restored = OS.restore_orphan_snapshot(snap_o)
    check('孤儿快照恢复成功', restored is snap_o,
          getattr(restored, 'name', None))
    check('恢复后不再是快照', OS.is_snapshot(restored) is False)
    check('恢复后剥离所有 hc_snap_* 属性',
          not [k for k in restored.keys() if str(k).startswith('hc_snap_')],
          str([k for k in restored.keys() if str(k).startswith('hc_snap_')]))
    check('恢复后可见可选、变换解锁',
          restored.hide_viewport is False and restored.hide_select is False
          and not any(restored.lock_location)
          and not any(restored.lock_scale),
          f'{restored.hide_viewport} {restored.hide_select}')
    check('恢复后链接到场景根集合',
          restored.name in [o.name for o in sc.collection.objects],
          str([c.name for c in restored.users_collection]))
    check('轮廓副本也恢复为独立对象',
          p_o is not None and OS.is_profile_copy(p_o) is False
          and p_o.hide_viewport is False and p_o.hide_select is False
          and not [k for k in p_o.keys()
                   if str(k).startswith('hc_snap_')],
          getattr(p_o, 'name', None))
    check('轮廓副本也链接到场景根集合',
          p_o is not None and p_o.name in [o.name for o in sc.collection.objects],
          str([c.name for c in p_o.users_collection]) if p_o else 'None')
    c2t_refs = []
    for mm in restored.modifiers:
        if mm.type != 'NODES':
            continue
        try:
            c2t_refs.append(mm.properties.inputs['Socket_3']['value'])
        except Exception:
            pass
    check('恢复后 C&T 仍指向恢复的轮廓副本',
          p_o is not None and p_o in c2t_refs,
          str([getattr(r, 'name', None) for r in c2t_refs]))
    check('空快照集合被清理',
          OS.snap_collection(uid_o, create=False) is None)
    check('恢复后自动选中',
          bpy.context.view_layer.objects.active == restored,
          str(getattr(bpy.context.view_layer.objects.active, 'name', None)))
    check('恢复后可以再拍快照 (§ 后续能力)',
          OS.create_snapshot(restored, '恢复后') is not None)

    # ============================================================ 8) 关联提示
    P('\n=== 8) 曲线 ↔ 烘焙网格关联提示')
    OS.exit_all_previews(bpy.context)
    # 网格有快照 → 选中曲线时提示
    prof_h = mk_prof('ux.hint.prof')
    hair_h = mk_curve('ux.hint.curve')
    add_c2t(hair_h, prof_h)
    HS.migrate_object(hair_h, 'ux_g1')
    baked_h = mk_mesh('ux.hint.baked')
    MK.set_baked_source(baked_h, hair_h)
    HS.migrate_object(baked_h, 'ux_g1')
    OS.create_snapshot(baked_h, '烘焙版')
    root, rec = draw_panel(hair_h, sc)
    hint = [t for t in labels_of(rec) if '关联的「ux.hint.baked」' in t]
    hint_ops = [x[1] for x in rec if x[0] == 'op'
                and x[1].idname == 'curve_hair.snap_select_object'
                and x[1].text == '切换过去']
    check('曲线无快照、烘焙网格有快照时显示关联提示', bool(hint), str(hint))
    check('关联提示带「切换过去」按钮并指向网格',
          hint_ops and hint_ops[0].name == baked_h.name,
          str([(o.text, o.name) for o in hint_ops]))

    # 曲线有快照 → 选中烘焙网格时提示
    prof_h2 = mk_prof('ux.hint2.prof')
    hair_h2 = mk_curve('ux.hint2.curve')
    add_c2t(hair_h2, prof_h2)
    HS.migrate_object(hair_h2, 'ux_g1')
    baked_h2 = mk_mesh('ux.hint2.baked')
    MK.set_baked_source(baked_h2, hair_h2)
    HS.migrate_object(baked_h2, 'ux_g1')
    OS.create_snapshot(hair_h2, '曲线版')
    root, rec = draw_panel(baked_h2, sc)
    hint2 = [t for t in labels_of(rec) if '关联的「ux.hint2.curve」' in t]
    hint2_ops = [x[1] for x in rec if x[0] == 'op'
                 and x[1].idname == 'curve_hair.snap_select_object'
                 and x[1].text == '切换过去']
    check('网格无快照、曲线有快照时显示关联提示', bool(hint2), str(hint2))
    check('反向提示按钮指向曲线',
          hint2_ops and hint2_ops[0].name == hair_h2.name,
          str([(o.text, o.name) for o in hint2_ops]))

    check('related_object 双向可查',
          OS.related_object(hair_h) == baked_h
          and OS.related_object(baked_h2) == hair_h2,
          f'{getattr(OS.related_object(hair_h), "name", None)} '
          f'{getattr(OS.related_object(baked_h2), "name", None)}')

    # ============================================================ 9) 总览
    P('\n=== 9) list_snapshot_owners 与全局总览（Panel.draw 只读）')
    owners = OS.list_snapshot_owners()
    ent2 = [e for e in owners if e['uid'] == MK.curve_uid(m2)]
    check('list_snapshot_owners 汇总到 m2', len(ent2) == 1, str(len(ent2)))
    check('owners 条目字段完整', ent2 and set(ent2[0].keys()) ==
          {'uid', 'source', 'name', 'count', 'previewing'},
          str(set(ent2[0].keys()) if ent2 else None))
    check('owners count 正确（m2 = 12）',
          ent2 and ent2[0]['count'] == 12, str(ent2[0]['count'] if ent2 else None))
    check('owners source 指向真实对象',
          ent2 and ent2[0]['source'] is m2,
          str(getattr(ent2[0]['source'] if ent2 else None, 'name', None)))

    # 造一个孤儿组用于总览展示
    m_orphan = mk_mesh('ux.overview.orphan')
    OS.create_snapshot(m_orphan, '总览孤儿')
    make_orphan(m_orphan)

    OS.exit_all_previews(bpy.context)
    sc[OS.OVERVIEW_OPEN] = False
    root, rec = draw_panel(m2, sc)
    toggle_ops = [x[1] for x in rec if x[0] == 'op'
                  and x[1].idname == 'curve_hair.snap_toggle_overview']
    check('有快照时底部出现总览折叠按钮', bool(toggle_ops),
          str([o.text for o in toggle_ops]))
    check('折叠时用 TRIA_RIGHT', toggle_ops and toggle_ops[0].icon == 'TRIA_RIGHT',
          str(toggle_ops[0].icon if toggle_ops else None))
    check('折叠时不画对象行',
          not any(x[1].idname == 'curve_hair.snap_select_object'
                  and x[1].text.startswith('ux.')
                  for x in rec if x[0] == 'op'))

    res = bpy.ops.curve_hair.snap_toggle_overview()
    check('总览切换算子写 scene 折叠状态',
          res == {'FINISHED'} and sc.get(OS.OVERVIEW_OPEN) is True,
          str(sc.get(OS.OVERVIEW_OPEN)))
    root, rec = draw_panel(m2, sc)
    toggle_ops = [x[1] for x in rec if x[0] == 'op'
                  and x[1].idname == 'curve_hair.snap_toggle_overview']
    check('展开时用 TRIA_DOWN',
          toggle_ops and toggle_ops[0].icon == 'TRIA_DOWN',
          str(toggle_ops[0].icon if toggle_ops else None))
    owner_ops = [x[1] for x in rec if x[0] == 'op'
                 and x[1].idname == 'curve_hair.snap_select_object'
                 and x[1].text.startswith('ux.list.mesh')]
    check('展开后列出对象名与数量', bool(owner_ops),
          str([o.text for o in owner_ops]))
    orphan_ops = [x[1] for x in rec if x[0] == 'op'
                  and x[1].idname == 'curve_hair.snap_select_object'
                  and '原对象已删' in x[1].text]
    check('孤儿组在总览里标注「原对象已删」', bool(orphan_ops),
          str([o.text for o in orphan_ops]))
    check('孤儿组允许恢复/删除',
          any(x[1].idname == 'curve_hair.snap_restore_orphan'
              for x in rec if x[0] == 'op')
          and any(x[1].idname == 'curve_hair.snap_delete'
                  and x[1].name for x in rec if x[0] == 'op'))

    res = bpy.ops.curve_hair.snap_toggle_overview()
    check('再次切换回折叠',
          res == {'FINISHED'} and sc.get(OS.OVERVIEW_OPEN) is False,
          str(sc.get(OS.OVERVIEW_OPEN)))

    # ---- AST：draw 里不得写 ID 数据块（Subscript 赋值），也不得 setattr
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
                if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name):
                    # op.name = ... / box.alert = ... 是 UI 属性，不是 ID 数据块
                    pass
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                    and node.func.id in {'setattr', 'delattr'}:
                writes.append(f'line {node.lineno}:{node.func.id}')
    check('AST：Panel.draw 不写 ob[...] / scene[...]', not writes, str(writes))

    # 真实调用 + 前后 ID 自定义属性不变
    before_sc = set(sc.keys())
    before_ob = set(m2.keys())
    try:
        draw_panel(m2, sc)
        real_ok = True
        real_err = ''
    except Exception as e:
        real_ok = False
        real_err = f'{type(e).__name__}: {e}'
    check('真实调用 Panel.draw 不抛 ID 写异常', real_ok, real_err)
    check('Panel.draw 前后 scene 自定义属性未变',
          set(sc.keys()) == before_sc,
          f'{before_sc} -> {set(sc.keys())}')
    check('Panel.draw 前后对象自定义属性未变',
          set(m2.keys()) == before_ob,
          f'{before_ob} -> {set(m2.keys())}')

    # ============================================================ 10) 选中
    P('\n=== 10) 选中原对象 / 孤儿快照选中')
    OS.exit_all_previews(bpy.context)
    OS.show_snapshot(s1)
    check('预览后源对象隐藏', m1.hide_viewport is True)
    res = bpy.ops.curve_hair.snap_select_object(name=s1.name)
    check('选中原对象算子执行成功', res == {'FINISHED'}, str(res))
    check('选中原对象时先退出预览并恢复显示',
          m1.hide_viewport is False and s1.hide_viewport is True,
          f'{m1.hide_viewport} {s1.hide_viewport}')
    check('原对象被激活', bpy.context.view_layer.objects.active == m1,
          str(getattr(bpy.context.view_layer.objects.active, 'name', None)))

    # 选中快照对象本身：显示版本并提供「选中原对象」
    OS.exit_all_previews(bpy.context)
    root, rec = draw_panel(s1, sc)
    lbls = labels_of(rec)
    check('快照对象面板显示对象名与版本',
          any('当前是快照对象' in t for t in lbls)
          and any('版本：v1' in t for t in lbls), str(lbls))
    sel_src_ops = [x[1] for x in rec if x[0] == 'op'
                   and x[1].idname == 'curve_hair.snap_select_object'
                   and x[1].text == '选中原对象']
    check('快照对象面板提供「选中原对象」',
          sel_src_ops and sel_src_ops[0].name == m1.name,
          str([(o.text, o.name) for o in sel_src_ops]))

    # 孤儿快照对象面板：提供恢复 / 删除
    m_panel_orphan = mk_mesh('ux.panel.orphan')
    s_panel_orphan = OS.create_snapshot(m_panel_orphan, '面板孤儿')
    make_orphan(m_panel_orphan)
    root, rec = draw_panel(s_panel_orphan, sc)
    lbls = labels_of(rec)
    check('孤儿快照面板提示原对象已删除',
          any('原对象已删除（孤儿快照）' in t for t in lbls), str(lbls))
    check('孤儿快照面板提供「恢复为独立对象」',
          any(x[1].idname == 'curve_hair.snap_restore_orphan'
              and x[1].name == s_panel_orphan.name
              for x in rec if x[0] == 'op'))
    check('孤儿快照面板提供删除',
          any(x[1].idname == 'curve_hair.snap_delete'
              and x[1].name == s_panel_orphan.name
              for x in rec if x[0] == 'op'))

    # ============================================================ 11) 图标
    P('\n=== 11) 图标枚举合法性 / 无快捷键')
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
    for must in ('RADIOBUT_ON', 'RADIOBUT_OFF', 'RESTRICT_VIEW_OFF',
                 'LOOP_BACK', 'CHECKMARK', 'TRASH', 'TRIA_RIGHT',
                 'TRIA_DOWN'):
        check(f'使用到合法图标 {must}', must in icons and must in valid)
    check('源码没有注册任何快捷键',
          not re.search(r'\bkeymaps\b|\bkeymap_items\b|\bkmi\b', src),
          'found keymap symbols')

    # 收尾
    try:
        bpy.ops.object.mode_set(mode='OBJECT')
    except Exception:
        pass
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
