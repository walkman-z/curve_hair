"""v0.70.1：角色集合 / 头发管理 双面板 UI 重构 + 窄栏左右对齐。

覆盖：
  1) 双独立面板 + 子面板注册：CH_PT_sets（角色集合）、CH_PT_hair_sets
     （头发管理）、CH_PT_hair_mesh_tools（细分与着色，挂在头发管理下，
     默认折叠），全部属于「角色工具」分类
  2) 角色集合面板只列 body / head / cloth / item / 骨骼，绝不含 hair 子树、
     视图模式、初始化样条、批量烘焙、细分/着色
  3) 头发管理面板只列 hair 总组及其子组，含视图模式 / + 样条 / 批量烘焙 /
     + 组（自动归入头发），工具条按钮全部有可读中文文字
  4) 兼容旧文件里平铺的 hair_front / hair_side 分组
  5) 集合行结构：名字按钮自身绑定 group_select_objects（三态高亮），
     右侧 alignment=='RIGHT' 固定 4 图标（眼睛/五角星/收纳/更多）
  6) 对象行结构：左名字（选中高亮）+ 右眼睛贴右对齐；ARMATURE 图标
  7) 行尾「更多」popup 回调把控件画在 popup.layout 上
  8) 三个面板 draw() 严格只读（AST + 真实调用）+ 全项目图标枚举合法

blender -b --factory-startup -P tools/test_character_outliner_ui.py
"""
import ast
import glob
import os
import re
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_character_outliner_ui.txt')

L = []
ok = [0]
fail = [0]

CJK = re.compile(r'[\u4e00-\u9fff]')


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

def mkbox(nm):
    import bpy
    me = bpy.data.meshes.new(nm)
    me.from_pydata(
        [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
         (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)],
        [], [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4),
             (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)])
    me.update()
    ob = bpy.data.objects.new(nm, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


# ---------------------------------------------------------------- 假布局

class _Op:
    """记录算子属性赋值，模拟 layout.operator() 返回值。"""

    def __init__(self):
        object.__setattr__(self, 'kw', {})

    def __setattr__(self, k, v):
        if k == 'kw':
            object.__setattr__(self, k, v)
        else:
            self.kw[k] = v


class _L:
    """记录 label / op / prop 的扁平布局；op 附带所在 row 的 alignment。"""

    def __init__(self, rec=None):
        self.rec = rec if rec is not None else []
        self.active = True
        self.alert = False
        self.alignment = 'LEFT'
        self.ui_units_x = 0.0

    def row(self, align=False):
        return _L(self.rec)

    def split(self, factor=0.5, align=False):
        return _L(self.rec)

    def column(self, align=False):
        return _L(self.rec)

    def box(self):
        return _L(self.rec)

    def separator(self, *a, **k):
        pass

    def label(self, text='', icon='NONE'):
        self.rec.append(('label', text, icon))

    def operator(self, idname, **kw):
        o = _Op()
        # 记录 _Op 自己的 kw 字典：调用方随后 op.parent = ... 等赋值
        # 也要能在这里看到（真实 Blender 的算子项就是可继续赋值的对象）。
        o.kw.update(kw)
        self.rec.append(('op', idname, o.kw, self.alignment))
        return o

    def prop(self, data, attr, **kw):
        self.rec.append(('prop', str(attr), kw))


def ops_of(rec, idname):
    return [r[2] for r in rec if r[0] == 'op' and r[1] == idname]


def op_of(rec, idname):
    got = ops_of(rec, idname)
    return got[0] if got else None


def labels_of(rec):
    return [r[1] for r in rec if r[0] == 'label']


def texts_of(rec):
    """label 文本 + 算子 text（对象名 / 组名画在算子的 text 上）。"""
    out = []
    for r in rec:
        if r[0] == 'label':
            out.append(r[1])
        elif r[0] == 'op':
            out.append(r[2].get('text', ''))
    return out


def right_ids(rec):
    return [r[1] for r in rec if r[0] == 'op' and r[3] == 'RIGHT']


# ---------------------------------------------------------------- 绘制捕获

_CAP = {'groups': {}, 'objects': {}}


def install_capture(HO):
    """包装 _draw_group_row / _draw_object_row，记录每行深度和内容。"""
    orig_group = HO._draw_group_row
    orig_obj = HO._draw_object_row

    def group_hook(layout, context, col, **kw):
        rec = []
        orig_group(_L(rec), context, col, **kw)
        name = col.get(HO.HS.GROUP_TAG) or HO.HS.short_name(col)
        _CAP['groups'][name] = {'depth': kw.get('depth', 0), 'rec': rec}
        return orig_group(layout, context, col, **kw)

    def obj_hook(layout, context, ob, group_name, **kw):
        rec = []
        orig_obj(_L(rec), context, ob, group_name, **kw)
        _CAP['objects'][ob.name] = {
            'depth': kw.get('depth', 1),
            'rec': rec,
            'group': group_name,
        }
        return orig_obj(layout, context, ob, group_name, **kw)

    HO._draw_group_row = group_hook
    HO._draw_object_row = obj_hook
    return orig_group, orig_obj


def restore_capture(HO, orig):
    HO._draw_group_row, HO._draw_object_row = orig


def draw_capture(HO, fn, context):
    _CAP['groups'].clear()
    _CAP['objects'].clear()
    lay = _L()
    fn(lay, context)
    return lay


# ---------------------------------------------------------------- AST 只读扫描

def _root_name(node):
    while isinstance(node, ast.Attribute):
        node = node.value
    return node.id if isinstance(node, ast.Name) else ''


def _attr_text(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return '.'.join(reversed(parts))


def scan_readonly_panel(path):
    """扫描 draw* 函数：禁止 context.scene[...] / sc[...] 这类 ID 写入。"""
    with open(path, 'r', encoding='utf-8') as f:
        tree = ast.parse(f.read(), path)
    bad = []
    for fn in ast.walk(tree):
        if not isinstance(fn, ast.FunctionDef):
            continue
        if not (fn.name == 'draw' or fn.name.startswith('_draw')
                or fn.name.startswith('draw_')):
            continue
        for node in ast.walk(fn):
            targets = []
            if isinstance(node, ast.Assign):
                targets = node.targets
            elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
                targets = [node.target]
            for t in targets:
                if not isinstance(t, ast.Subscript):
                    continue
                base = t.value
                root = _root_name(base)
                text = _attr_text(base)
                if root in {'sc', 'scene', 'bpy'} or text.endswith('.scene'):
                    bad.append(f'{fn.name}:{node.lineno} {text}[...] = ...')
    return bad


def collect_icon_literals():
    files = glob.glob(os.path.join(ROOT, 'src', 'curve_hair', '*.py'))
    icons = set()
    for p in files:
        with open(p, 'r', encoding='utf-8') as f:
            tree = ast.parse(f.read(), p)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            for kw in node.keywords:
                if kw.arg != 'icon':
                    continue
                for sub in ast.walk(kw.value):
                    if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                        icons.add(sub.value)
    return icons


# ---------------------------------------------------------------- popup 假上下文

class _FakeWM:
    def __init__(self):
        self.draw = None
        self.title = ''

    def popup_menu(self, draw, title='', icon=''):
        self.draw = draw
        self.title = title
        return None


class _FakePopupCtx:
    def __init__(self):
        self.window_manager = _FakeWM()


class _FakePopup:
    def __init__(self):
        self.layout = _L()


# ---------------------------------------------------------------- 测试主体

def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import hair_sets as HS
    from curve_hair import hair_outliner as HO
    from curve_hair import panel as PN
    from curve_hair import reference as RF
    from curve_hair import object_snapshots as OS

    sc = bpy.context.scene
    vl = bpy.context.view_layer

    # ============ 0) 全项目图标枚举
    P('\n=== 0) 图标枚举')
    try:
        enum = bpy.types.UILayout.bl_rna.functions['label'] \
            .parameters['icon'].enum_items
        valid_icons = {i.identifier for i in enum}
    except Exception as e:
        valid_icons = set()
        P('  读取图标枚举失败:', e)
    check('读到 UILayout.label 图标枚举', bool(valid_icons), str(len(valid_icons)))

    used = collect_icon_literals()
    bad_icons = sorted(used - valid_icons)
    check('全项目 icon= 字面量全部合法', not bad_icons, f'BAD_ICONS: {bad_icons}')

    required = {
        'SOLO_ON', 'SOLO_OFF', 'COLLECTION_COLOR_04', 'OUTLINER_COLLECTION',
        'ARMATURE_DATA', 'MESH_DATA', 'CURVE_DATA', 'DOWNARROW_HLT',
        'BLANK1', 'HIDE_OFF', 'HIDE_ON', 'IMPORT', 'ADD', 'PRESET',
        'CHECKBOX_HLT', 'CHECKBOX_DEHLT', 'MOD_MESHDEFORM', 'MOD_CURVE',
        'RESTRICT_VIEW_OFF', 'VIEWZOOM', 'X',
    }
    check('双面板用到的图标全部合法', not (required - valid_icons),
          str(sorted(required - valid_icons)))

    # ============ 1) 双面板 / 子面板注册
    P('\n=== 1) 面板注册与分类')
    check('CH_PT_sets 已注册', hasattr(bpy.types, 'CH_PT_sets'))
    check('CH_PT_hair_sets 已注册', hasattr(bpy.types, 'CH_PT_hair_sets'))
    check('CH_PT_hair_mesh_tools 已注册', hasattr(bpy.types, 'CH_PT_hair_mesh_tools'))

    check('角色集合标题', HO.CH_PT_sets.bl_label == '角色集合',
          HO.CH_PT_sets.bl_label)
    check('头发管理标题', HO.CH_PT_hair_sets.bl_label == '头发管理',
          HO.CH_PT_hair_sets.bl_label)
    check('细分与着色标题', HO.CH_PT_hair_mesh_tools.bl_label == '细分与着色',
          HO.CH_PT_hair_mesh_tools.bl_label)

    for panel, name in ((HO.CH_PT_sets, '角色集合'),
                        (HO.CH_PT_hair_sets, '头发管理'),
                        (HO.CH_PT_hair_mesh_tools, '细分与着色')):
        check(f'{name} 分类为角色工具', panel.bl_category == '角色工具',
              panel.bl_category)

    check('角色集合 bl_order == -1', HO.CH_PT_sets.bl_order == -1,
          str(HO.CH_PT_sets.bl_order))
    check('头发管理 bl_order == 0', HO.CH_PT_hair_sets.bl_order == 0,
          str(HO.CH_PT_hair_sets.bl_order))
    check('细分与着色挂在头发管理下',
          HO.CH_PT_hair_mesh_tools.bl_parent_id == 'CH_PT_hair_sets',
          HO.CH_PT_hair_mesh_tools.bl_parent_id)
    check('细分与着色默认折叠',
          'DEFAULT_CLOSED' in HO.CH_PT_hair_mesh_tools.bl_options,
          str(HO.CH_PT_hair_mesh_tools.bl_options))

    check('初始化角色集合算子注册',
          hasattr(bpy.types, 'CURVE_HAIR_OT_groups_init_character'))
    check('初始化头发集合算子注册',
          hasattr(bpy.types, 'CURVE_HAIR_OT_groups_init_hair'))
    check('group_add 新增 role 属性',
          'role' in HO.CH_OT_group_add.__annotations__,
          str(sorted(HO.CH_OT_group_add.__annotations__)))
    check('旧 groups_init 算子保留',
          hasattr(bpy.types, 'CURVE_HAIR_OT_groups_init'))

    # ============ 2) 初始化角色集合：只含角色分组
    P('\n=== 2) 角色集合初始化')
    made, existed = HS.init_character_groups()
    P(f'  新建 {made} / 已存在 {existed}')
    check('角色默认分组齐全',
          HS.missing_character_groups() == [],
          str(HS.missing_character_groups()))
    check('初始化角色集合不创建 hair 总组',
          HS.hair_root_collection() is None,
          str(HS.hair_root_collection()))
    check('此时头发默认分组仍缺失',
          bool(HS.missing_hair_groups()),
          str(HS.missing_hair_groups()))
    check('角色初始化算子 poll 为 False',
          HO.CH_OT_groups_init_character.poll(bpy.context) is False)
    check('头发初始化算子 poll 为 True',
          HO.CH_OT_groups_init_hair.poll(bpy.context) is True)

    orig = install_capture(HO)
    try:
        # ---- 角色面板内容
        lay_char = draw_capture(HO, HO.draw_character_outliner, bpy.context)
        gc = _CAP['groups']
        for name in ('body', 'head', 'cloth', 'item', '骨骼'):
            check(f'角色面板画出「{name}」', name in gc, str(sorted(gc)))
        check('角色面板不含 hair', 'hair' not in gc, str(sorted(gc)))
        check('角色面板不含 hair_front', 'hair_front' not in gc, str(sorted(gc)))

        char_ops = [r[1] for r in lay_char.rec if r[0] == 'op']
        for ban in ('curve_hair.view_mode', 'curve_hair.create_initial_hair',
                    'curve_hair.bake_all_curves',
                    'curve_hair.mesh_subdiv', 'curve_hair.mesh_shade',
                    'curve_hair.groups_init_hair'):
            check(f'角色面板不含 {ban}', ban not in char_ops, str(char_ops))

        add_op = op_of(lay_char.rec, 'curve_hair.group_add')
        check('角色面板有「+ 新建」', add_op is not None
              and '+ 新建' in str(add_op.get('text', '')), str(add_op))
        tint_ops = ops_of(lay_char.rec, 'curve_hair.color_tint_toggle')
        check('角色面板有且仅有一个着色开关', len(tint_ops) == 1,
              str(len(tint_ops)))
        check('着色开关有文字', bool(tint_ops and tint_ops[0].get('text')),
              repr(tint_ops[0].get('text') if tint_ops else None))
        check('角色面板不再显示初始化入口（已齐全）',
              'curve_hair.groups_init_character' not in char_ops,
              str(char_ops))
        check('角色面板有搜索框',
              any(r[0] == 'prop' and r[1] == HO.FILTER_KEY
                  for r in lay_char.rec),
              str([r for r in lay_char.rec if r[0] == 'prop']))

        # ============ 3) 初始化头发集合：只含头发分组
        P('\n=== 3) 头发集合初始化与面板')
        made_h, existed_h = HS.init_hair_groups()
        P(f'  新建 {made_h} / 已存在 {existed_h}')
        check('头发默认分组齐全',
              HS.missing_hair_groups() == [],
              str(HS.missing_hair_groups()))
        check('hair 总组带 hc_role=hair',
              HS.get_group('hair').get(HS.GROUP_ROLE) == 'hair',
              str(HS.get_group('hair').get(HS.GROUP_ROLE)))

        hair_names = {it['name'] for it in HS.iter_hair_group_tree()}
        check('头发树含 hair',
              'hair' in hair_names, str(sorted(hair_names)))
        for name in ('hair_front', 'hair_side', 'hair_back',
                     'hair_detail', 'hair_inside'):
            check(f'头发树含「{name}」', name in hair_names, str(sorted(hair_names)))
        check('头发树不含角色分组',
              not ({'body', 'head', 'cloth', 'item', '骨骼'} & hair_names),
              str(sorted(hair_names)))

        char_names = {it['name'] for it in HS.iter_character_group_tree()}
        check('角色树仍不含 hair', 'hair' not in char_names, str(sorted(char_names)))
        check('角色树仍不含 hair_front', 'hair_front' not in char_names,
              str(sorted(char_names)))

        lay_hair = draw_capture(HO, HO.draw_hair_outliner, bpy.context)
        gh = _CAP['groups']
        check('头发面板画出 hair', 'hair' in gh, str(sorted(gh)))
        check('头发面板画出 hair_front', 'hair_front' in gh, str(sorted(gh)))
        check('头发面板缩进：hair 为 0',
              gh.get('hair', {}).get('depth') == 0,
              str(gh.get('hair', {}).get('depth')))
        check('头发面板缩进：hair_front 为 1',
              gh.get('hair_front', {}).get('depth') == 1,
              str(gh.get('hair_front', {}).get('depth')))
        for name in ('body', 'head', 'cloth', 'item', '骨骼'):
            check(f'头发面板不含「{name}」', name not in gh, str(sorted(gh)))

        hair_ops = [r[1] for r in lay_hair.rec if r[0] == 'op']
        check('头发面板有 3 个视图模式按钮',
              hair_ops.count('curve_hair.view_mode') == 3, str(hair_ops))
        for idname in ('curve_hair.create_initial_hair',
                       'curve_hair.bake_all_curves',
                       'curve_hair.group_add'):
            check(f'头发面板有 {idname}', idname in hair_ops, str(hair_ops))

        # 工具条按钮全部有可读中文文字
        tool_ids = ('curve_hair.create_initial_hair',
                    'curve_hair.bake_all_curves', 'curve_hair.group_add')
        for idname in tool_ids:
            txt = (op_of(lay_hair.rec, idname) or {}).get('text', '')
            check(f'{idname} 有非空可读文字', bool(txt) and bool(CJK.search(txt)),
                  repr(txt))

        gout = op_of(lay_hair.rec, 'curve_hair.group_add')
        check('+ 组自动归入 hair',
              gout is not None and gout.get('parent') == 'hair', str(gout))
        check('头发面板不再显示初始化入口（已齐全）',
              'curve_hair.groups_init_hair' not in hair_ops, str(hair_ops))

        prof_ops = ops_of(lay_hair.rec, 'curve_hair.move_to_profiles')
        check('头发面板底部有「移入轮廓」',
              len(prof_ops) == 1
              and '移入轮廓' in str(prof_ops[0].get('text', '')),
              str(prof_ops))
        prof_labels = [t for t in labels_of(lay_hair.rec) if 'HC 轮廓' in str(t)]
        check('头发面板底部显示轮廓集合计数', bool(prof_labels), str(prof_labels))

        # ============ 4) 旧文件平铺 hair_* 兼容
        P('\n=== 4) 平铺 hair_* 兼容')
        hair_col = HS.get_group('hair')
        side_col = HS.get_group('hair_side')
        root_col = HS.root_collection()
        hair_col.children.unlink(side_col)
        root_col.children.link(side_col)
        try:
            check('平铺 hair_side 仍判为头发组',
                  HS.is_hair_group(side_col) is True,
                  str(HS.is_hair_group(side_col)))
            flat_hair = {it['name'] for it in HS.iter_hair_group_tree()}
            flat_char = {it['name'] for it in HS.iter_character_group_tree()}
            check('平铺 hair_side 出现在头发树', 'hair_side' in flat_hair,
                  str(sorted(flat_hair)))
            check('平铺 hair_side 不出现在角色树', 'hair_side' not in flat_char,
                  str(sorted(flat_char)))
            lay_flat = draw_capture(HO, HO.draw_hair_outliner, bpy.context)
            check('平铺 hair_side 被头发面板画出', 'hair_side' in _CAP['groups'],
                  str(sorted(_CAP['groups'])))
        finally:
            root_col.children.unlink(side_col)
            hair_col.children.link(side_col)
        check('恢复后 hair_side 回到 hair 下',
              side_col.name in hair_col.children, str(hair_col.children))

        # ============ 5) 集合行左右对齐 / 名字按钮三态
        P('\n=== 5) 集合行左右对齐')
        body_ob = mkbox('ui.body_mesh')
        HS.move_object_to_group(body_ob, 'body')
        HS.tag_object(body_ob, HS.T_MESH, 'body')
        cloth_a = mkbox('ui.cloth_a')
        cloth_b = mkbox('ui.cloth_b')
        for o in (cloth_a, cloth_b):
            HS.move_object_to_group(o, 'cloth')
            HS.tag_object(o, HS.T_MESH, 'cloth')

        bpy.ops.object.select_all(action='DESELECT')
        body_ob.select_set(True)
        cloth_a.select_set(True)
        vl.objects.active = body_ob
        HO.set_expanded('body', True)
        lay_align = draw_capture(HO, HO.draw_character_outliner, bpy.context)

        body_row = _CAP['groups']['body']['rec']
        body_name = op_of(body_row, 'curve_hair.group_select_objects')
        check('集合名按钮文本是短名',
              body_name is not None and body_name.get('text') == 'body',
              str(body_name))
        check('活动对象在本组时名字按钮高亮',
              body_name is not None
              and body_name.get('icon') == 'COLLECTION_COLOR_04'
              and body_name.get('emboss') is True
              and body_name.get('depress') is True, str(body_name))
        check('名字按钮绑定 group_select_objects',
              body_name is not None and body_name.get('group') == 'body',
              str(body_name))

        cloth_row = _CAP['groups']['cloth']['rec']
        cloth_name = op_of(cloth_row, 'curve_hair.group_select_objects')
        check('部分选中时用普通集合图标',
              cloth_name is not None
              and cloth_name.get('icon') == 'OUTLINER_COLLECTION',
              str(cloth_name))
        check('部分选中时 emboss=True、depress=False',
              cloth_name is not None
              and cloth_name.get('emboss') is True
              and cloth_name.get('depress') is False, str(cloth_name))

        head_row = _CAP['groups']['head']['rec']
        head_name = op_of(head_row, 'curve_hair.group_select_objects')
        check('未命中时按钮弱化',
              head_name is not None
              and head_name.get('emboss') is False
              and head_name.get('depress') is False, str(head_name))

        for name in ('body', 'cloth', 'head'):
            rec = _CAP['groups'][name]['rec']
            rids = right_ids(rec)
            check(f'「{name}」右侧固定 4 图标',
                  rids == ['curve_hair.group_toggle_visible',
                           'curve_hair.group_toggle_solo',
                           'curve_hair.move_to_group',
                           'curve_hair.group_actions_menu'], str(rids))
            check(f'「{name}」行内不塞改色/删除',
                  not ops_of(rec, 'curve_hair.group_color')
                  and not ops_of(rec, 'curve_hair.group_remove'), str(rec))

        # ============ 6) 对象行左右对齐 / ARMATURE 图标
        P('\n=== 6) 对象行左右对齐')
        body_obj_row = _CAP['objects'].get('ui.body_mesh', {}).get('rec', [])
        sel_op = op_of(body_obj_row, 'curve_hair.select_object')
        check('对象行名字按钮绑定 select_object',
              sel_op is not None and sel_op.get('text') == 'ui.body_mesh',
              str(sel_op))
        check('选中对象行高亮',
              sel_op is not None and sel_op.get('emboss') is True
              and sel_op.get('depress') is True, str(sel_op))
        check('对象行眼睛贴右对齐',
              right_ids(body_obj_row) == ['curve_hair.object_toggle_visible'],
              str(right_ids(body_obj_row)))

        arm_data = bpy.data.armatures.new('ui.rig_data')
        arm = bpy.data.objects.new('ui.rig', arm_data)
        sc.collection.objects.link(arm)
        bpy.ops.object.select_all(action='DESELECT')
        arm.select_set(True)
        vl.objects.active = arm
        res = bpy.ops.curve_hair.move_to_group('EXEC_DEFAULT', group='骨骼')
        check('ARMATURE 可被收纳', res == {'FINISHED'}
              and HS.group_of_object(arm) == '骨骼',
              f'{res} {HS.group_of_object(arm)}')
        HO.set_expanded('骨骼', True)
        draw_capture(HO, HO.draw_character_outliner, bpy.context)
        arm_row = _CAP['objects'].get('ui.rig', {}).get('rec', [])
        arm_sel = op_of(arm_row, 'curve_hair.select_object')
        check('ARMATURE 行使用 ARMATURE_DATA 图标',
              arm_sel is not None and arm_sel.get('icon') == 'ARMATURE_DATA',
              str(arm_sel))
        check('ARMATURE 行眼睛贴右对齐',
              right_ids(arm_row) == ['curve_hair.object_toggle_visible'],
              str(right_ids(arm_row)))

        # ============ 7) 「更多」popup 画在 popup.layout 上
        P('\n=== 7) 集合更多菜单')
        class _FakeOpSelf:
            group = 'body'

            def report(self, *a, **k):
                pass

        pctx = _FakePopupCtx()
        pres = HO.CH_OT_group_actions_menu.invoke(_FakeOpSelf(), pctx, None)
        check('更多菜单 invoke 返回 FINISHED', pres == {'FINISHED'}, str(pres))
        check('popup_menu 被调用并收到回调',
              pctx.window_manager.draw is not None,
              str(pctx.window_manager.draw))
        fake_popup = _FakePopup()
        pctx.window_manager.draw(fake_popup, pctx)
        menu_ops = [r[1] for r in fake_popup.layout.rec if r[0] == 'op']
        for idname in ('curve_hair.group_add', 'curve_hair.group_color',
                       'curve_hair.group_rename', 'curve_hair.group_remove'):
            check(f'更多菜单包含 {idname}', idname in menu_ops, str(menu_ops))
        menu_add = op_of(fake_popup.layout.rec, 'curve_hair.group_add')
        check('更多菜单新建子集合带父组',
              menu_add is not None and menu_add.get('parent') == 'body',
              str(menu_add))

        # ============ 8) 一键选中 / 取消选中整组
        P('\n=== 8) group_select_objects')
        bpy.ops.object.select_all(action='DESELECT')
        res = bpy.ops.curve_hair.group_select_objects(
            'EXEC_DEFAULT', group='cloth')
        sel = {o.name for o in bpy.context.selected_objects}
        check('选组算子执行成功', res == {'FINISHED'}, str(res))
        check('一键选中 cloth 内对象',
              {'ui.cloth_a', 'ui.cloth_b'} <= sel, str(sel))
        res2 = bpy.ops.curve_hair.group_select_objects(
            'EXEC_DEFAULT', group='cloth')
        sel2 = {o.name for o in bpy.context.selected_objects}
        check('再点一次取消选中', res2 == {'FINISHED'}
              and 'ui.cloth_a' not in sel2 and 'ui.cloth_b' not in sel2,
              f'{res2} {sel2}')

        # ============ 9) 累加 Solo
        P('\n=== 9) 累加 Solo')
        bpy.ops.object.select_all(action='DESELECT')
        HS.set_group_visible('hair_back', False)
        bpy.ops.curve_hair.group_toggle_solo('EXEC_DEFAULT', group='head')
        bpy.ops.curve_hair.group_toggle_solo('EXEC_DEFAULT', group='hair_front')
        check('head 与 hair_front 同时点亮',
              HS.group_solo('head') and HS.group_solo('hair_front'),
              str([c.name for c in HS.solo_groups()]))
        lay_solo = draw_capture(HO, HO.draw_character_outliner, bpy.context)
        texts = labels_of(lay_solo.rec)
        check('角色面板顶部出现独显提示',
              any('独显中：2 个集合' in t for t in texts), str(texts))
        check('角色面板顶部有全部取消按钮',
              bool(ops_of(lay_solo.rec, 'curve_hair.group_clear_solo')),
              str([r for r in lay_solo.rec if r[0] == 'op'][:5]))
        head_star = op_of(_CAP['groups']['head']['rec'],
                          'curve_hair.group_toggle_solo')
        check('head 五角星为点亮态',
              head_star is not None
              and head_star.get('icon') == 'SOLO_ON'
              and head_star.get('depress') is True, str(head_star))
        bpy.ops.curve_hair.group_clear_solo('EXEC_DEFAULT')
        check('全部取消后无 Solo', not HS.any_solo_active(),
              str([c.name for c in HS.solo_groups()]))
        check('取消后 hair_back 眼睛保持原状态（闭眼）',
              HS.group_visible('hair_back') is False)
        lay_clear = draw_capture(HO, HO.draw_character_outliner, bpy.context)
        check('取消后顶部横幅消失',
              not any('独显中' in t for t in labels_of(lay_clear.rec)),
              str(labels_of(lay_clear.rec)))

        # ============ 10) group_add(parent=...) / role='hair'
        P('\n=== 10) 新建子集合与头发 role')
        HO.set_expanded('cloth', False)
        res = bpy.ops.curve_hair.group_add(
            'EXEC_DEFAULT', name='jacket', parent='cloth')
        check('新建子集合成功', res == {'FINISHED'}, str(res))
        jacket = HS.get_group('jacket')
        cloth = HS.get_group('cloth')
        check('jacket 挂在 cloth 下',
              jacket is not None and jacket.name in cloth.children,
              str([c.name for c in cloth.children]))
        check('父组 cloth 自动展开', HO.is_expanded('cloth') is True,
              str(HO.is_expanded('cloth')))

        # 没有 hair 总组时，面板用 role='hair' 让新组归入头发
        hair_col = HS.get_group('hair')
        del hair_col[HS.GROUP_ROLE]
        try:
            check('去掉 role 后 hair_root_collection 为 None',
                  HS.hair_root_collection() is None,
                  str(HS.hair_root_collection()))
            lay_no_root = draw_capture(HO, HO.draw_hair_outliner, bpy.context)
            gop = op_of(lay_no_root.rec, 'curve_hair.group_add')
            check('无 hair 总组时 + 组使用 role=hair',
                  gop is not None and gop.get('role') == 'hair', str(gop))
            check('无 hair 总组时平铺 hair_* 仍在头发面板',
                  'hair_front' in _CAP['groups'], str(sorted(_CAP['groups'])))
        finally:
            hair_col[HS.GROUP_ROLE] = 'hair'
        check('恢复 hair role 成功',
              HS.hair_root_collection() is hair_col,
              str(HS.hair_root_collection()))

        res = bpy.ops.curve_hair.group_add(
            'EXEC_DEFAULT', name='hair_extra', role='hair')
        extra = HS.get_group('hair_extra')
        check('group_add(role=hair) 创建带职能标记的组',
              res == {'FINISHED'} and extra is not None
              and extra.get(HS.GROUP_ROLE) == 'hair',
              f'{res} {getattr(extra, "name", None)}')
        check('role=hair 的新组归入头发树',
              'hair_extra' in {it['name'] for it in HS.iter_hair_group_tree()},
              str(sorted({it['name'] for it in HS.iter_hair_group_tree()})))
        HS.remove_group('hair_extra')

        # ============ 11) 深层过滤
        P('\n=== 11) 深层树过滤')
        pocket = HS.ensure_group('pocket', parent='jacket')
        check('三层子集合创建成功', pocket is not None)
        deep = mkbox('ui.deep_button')
        HS.move_object_to_group(deep, 'pocket')
        HS.tag_object(deep, HS.T_MESH, 'pocket')
        for nm in ('cloth', 'jacket', 'pocket'):
            HO.set_expanded(nm, False)
        sc[HO.FILTER_KEY] = 'deep_button'
        lay_flt = draw_capture(HO, HO.draw_character_outliner, bpy.context)
        names = set(_CAP['groups'])
        texts = texts_of(lay_flt.rec)
        check('深层对象被搜出',
              'ui.deep_button' in _CAP['objects']
              and 'ui.deep_button' in texts, str(texts[-20:]))
        check('深层路径 cloth→jacket→pocket 全部显示',
              {'cloth', 'jacket', 'pocket'} <= names, str(names))
        check('过滤时忽略折叠（pocket 深度 2）',
              _CAP['groups']['pocket']['depth'] == 2,
              str(_CAP['groups']['pocket']['depth']))
        check('深层对象行缩进为 3',
              _CAP['objects']['ui.deep_button']['depth'] == 3,
              str(_CAP['objects']['ui.deep_button']['depth']))
        sc[HO.FILTER_KEY] = ''

        # ============ 12) 三个面板 draw 严格只读
        P('\n=== 12) Panel.draw 只读')
        bad_ast = []
        for fn in ('hair_outliner.py', 'panel.py', 'reference.py',
                   'object_snapshots.py'):
            path = os.path.join(ROOT, 'src', 'curve_hair', fn)
            bad_ast.extend(f'{fn}: {b}' for b in scan_readonly_panel(path))
        check('AST 未发现 draw 函数写 ID 数据块', not bad_ast, str(bad_ast))

        for panel, name in ((HO.CH_PT_sets, '角色集合'),
                            (HO.CH_PT_hair_sets, '头发管理'),
                            (HO.CH_PT_hair_mesh_tools, '细分与着色'),
                            (PN.CH_PT_profile_tools, '轮廓 Shape'),
                            (OS.CH_PT_object_snaps, '对象快照'),
                            (RF.CH_PT_reference, '参考图')):
            lay = _L()
            fake_self = type('S', (), {'layout': lay})()
            try:
                panel.draw(fake_self, bpy.context)
                drew = True
                err = ''
            except Exception as e:
                drew = False
                err = f'{type(e).__name__}: {e}'
            check(f'{name}.draw() 真实调用不抛异常', drew, err)

        for fn, name in ((HO.draw_character_outliner, '角色集合大纲'),
                         (HO.draw_hair_outliner, '头发管理大纲'),
                         (HO.draw_outliner, '合并大纲')):
            lay = _L()
            try:
                fn(lay, bpy.context)
                drew = True
                err = ''
            except Exception as e:
                drew = False
                err = f'{type(e).__name__}: {e}'
            check(f'{name}真实绘制不抛异常', drew, err)
    finally:
        restore_capture(HO, orig)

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
