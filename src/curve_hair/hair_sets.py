"""发型集合管理：分组集合、视图显示切换、迁移。

设计要点（v0.43.0）：
- 【Collection 就是分组】，不另存一份模型。用户在 Outliner 里直接能看到、能拖拽。
  每个集合打 `hc_group` 标记，插件只认自己标记过的集合。
- 【单分组】：一个对象只属于一个分组集合（移动时先 unlink 所有旧集合再 link）。
- 【不嵌套】：分组平铺在根集合下。
- 【轮廓统一放一个集合】，永不显示/渲染，但仍可在帧编辑器里编辑。
- 显示切换走【对象级 hide_viewport + hide_render】（不用 collection 的 hide 标志）。

为什么不用 collection 的 hide 标志（HairMesh 实测踩过）：
    禁用 active collection 会让 Blender 把它从 active 里踢出去，行为不可控。
我们同时维护 hide_render（HairMesh 漏了这点，导致隐藏的组渲染时仍出现）。
"""

import bpy

# ---------------------------------------------------------------- 标记常量

ROOT_NAME = 'HC 头发'            # 根集合名
GROUP_TAG = 'hc_group'           # 分组集合上：组名（便于改名后识别）
GROUP_ID = 'hc_group_id'         # 分组集合上：稳定 id（改名不影响）
TYPE_TAG = 'hc_type'             # 对象上：'curve' / 'mesh' / 'profile'
GROUP_OF = 'hc_group_of'         # 对象上：所属分组集合名

PROFILES_COLL_NAME = 'HC 轮廓'    # 轮廓专用集合（永不显示）

# 对象分类
T_CURVE = 'curve'      # 发型曲线（NURBS）
T_MESH = 'mesh'        # 由曲线烘焙出的网格
T_PROFILE = 'profile'  # 轮廓曲线


# ---------------------------------------------------------------- 根集合

def root_collection(create=True):
    """插件的根集合「HC 头发」。"""
    col = bpy.data.collections.get(ROOT_NAME)
    if col is not None:
        return col
    if not create:
        return None
    col = bpy.data.collections.new(ROOT_NAME)
    bpy.context.scene.collection.children.link(col)
    col['hc_root'] = True
    return col


def profiles_collection(create=True):
    """轮廓专用集合（挂在根集合下）。"""
    root = root_collection(create)
    if root is None:
        return None
    col = bpy.data.collections.get(PROFILES_COLL_NAME)
    if col is None and create:
        col = bpy.data.collections.new(PROFILES_COLL_NAME)
        root.children.link(col)
        col['hc_profiles'] = True
    if col is not None:
        _hide_collection_objects(col)
    return col


def _hide_collection_objects(col):
    """轮廓集合永远不显示也不渲染。"""
    for ob in col.objects:
        _set_visible(ob, False)


def group_collections():
    """所有分组集合（根集合下、带 hc_group 标记的子集合），按名字排序。"""
    root = root_collection(create=False)
    if root is None:
        return []
    out = [c for c in root.children if c.get(GROUP_TAG)]
    out.sort(key=lambda c: c.name)
    return out


def group_names():
    return [c.name for c in group_collections()]


def get_group(name):
    if not name:
        return None
    return bpy.data.collections.get(name)


def ensure_group(name):
    """取得或创建分组集合。返回集合对象。"""
    name = (name or '').strip()
    if not name:
        return None
    root = root_collection(create=True)
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
        root.children.link(col)
    elif col.name not in root.children and not col.get('hc_profiles'):
        # 已存在同名集合但在别处：挪到根集合下
        for other in list(bpy.data.collections):
            if col.name in other.children:
                other.children.unlink(col)
        root.children.link(col)
    col[GROUP_TAG] = name
    if GROUP_ID not in col.keys():
        col[GROUP_ID] = name
    return col


def remove_group(name, move_to_root=True):
    """删除分组集合。组内对象默认上移到根集合（不删对象）。"""
    col = bpy.data.collections.get(name)
    if col is None or not col.get(GROUP_TAG):
        return False
    root = root_collection(create=False)
    if move_to_root and root is not None:
        for ob in list(col.objects):
            if ob.name not in root.objects:
                root.objects.link(ob)
            col.objects.unlink(ob)
    bpy.data.collections.remove(col)
    return True


# ---------------------------------------------------------------- 对象归属

def object_type(ob):
    """对象的分类：curve / mesh / profile；未知返回 None。"""
    if ob is None:
        return None
    t = ob.get(TYPE_TAG)
    if t:
        return t
    # 兼容旧数据：按已有标记推断
    if ob.get('hc_profile'):
        return T_PROFILE
    if ob.get('hc_baked_from'):
        return T_MESH
    if ob.type == 'CURVE' and ob.get('hc_haircurve'):
        return T_CURVE
    return None


def tag_object(ob, kind, group_name=''):
    if ob is None:
        return
    ob[TYPE_TAG] = kind
    if group_name:
        ob[GROUP_OF] = group_name


def group_of_object(ob):
    """对象当前所属的分组集合名；不在任何分组里返回 None。"""
    if ob is None:
        return None
    for c in ob.users_collection:
        if c.get(GROUP_TAG):
            return c.name
    return None


def move_object_to_group(ob, group_name):
    """把对象移入分组集合（单分组：先从所有分组集合 unlink）。"""
    col = ensure_group(group_name)
    if col is None or ob is None:
        return False
    for c in list(ob.users_collection):
        if c.get(GROUP_TAG) or c.get('hc_root'):
            c.objects.unlink(ob)
    if ob.name not in col.objects:
        col.objects.link(ob)
    ob[GROUP_OF] = group_name
    return True


def move_object_to_profiles(ob):
    """把轮廓对象移入轮廓集合。"""
    col = profiles_collection(create=True)
    if col is None or ob is None:
        return False
    for c in list(ob.users_collection):
        c.objects.unlink(ob)
    if ob.name not in col.objects:
        col.objects.link(ob)
    tag_object(ob, T_PROFILE)
    _set_visible(ob, False)
    return True


# ---------------------------------------------------------------- 显示控制

def _set_visible(ob, on, render=True):
    """对象级显隐。同时维护 hide_render（HairMesh 漏了这点）。"""
    try:
        ob.hide_viewport = not on
    except Exception:
        pass
    if render:
        try:
            ob.hide_render = not on
        except Exception:
            pass


def set_group_visible(group_name, on):
    """显示/隐藏一个分组：组内所有对象一起切换（级联靠遍历实现，我们不做嵌套）。"""
    col = get_group(group_name)
    if col is None:
        return 0
    n = 0
    for ob in col.objects:
        _set_visible(ob, on)
        n += 1
    # 记住分组自己的状态（面板上显示）
    col['hc_visible'] = bool(on)
    return n


def group_visible(group_name):
    col = get_group(group_name)
    if col is None:
        return True
    return bool(col.get('hc_visible', True))


def set_visible_by_type(kind, on, only_in_group=None):
    """按对象类型批量显隐（用于「只看网格 / 只看曲线」）。

    only_in_group: 限定分组名；None = 所有分组。
    """
    n = 0
    for g in group_collections() if only_in_group is None else [get_group(only_in_group)]:
        if g is None:
            continue
        if not group_visible(g.name):
            continue        # 分组本身是隐藏的，不动
        for ob in g.objects:
            if object_type(ob) == kind:
                _set_visible(ob, on)
                n += 1
    return n


VIEW_MODES = (
    ('BOTH', '全部', '曲线和网格都显示'),
    ('MESH', '只看网格', '隐藏发型曲线，只显示烘焙出的网格'),
    ('CURVE', '只看曲线', '隐藏网格，只显示发型曲线'),
)


def apply_view_mode(mode):
    """视图模式切换：BOTH / MESH / CURVE。轮廓永远隐藏。"""
    if mode == 'MESH':
        set_visible_by_type(T_CURVE, False)
        set_visible_by_type(T_MESH, True)
    elif mode == 'CURVE':
        set_visible_by_type(T_MESH, False)
        set_visible_by_type(T_CURVE, True)
    else:
        set_visible_by_type(T_CURVE, True)
        set_visible_by_type(T_MESH, True)
    # 轮廓恒定隐藏
    pc = profiles_collection(create=False)
    if pc is not None:
        _hide_collection_objects(pc)


# ---------------------------------------------------------------- 迁移

def migrate_curve(curve_obj, group_name):
    """把一条曲线连同它的轮廓、烘焙网格收进指定分组。

    返回 {'curve': bool, 'profile': bool, 'mesh': bool}。
    """
    from . import marks as MK
    from . import profiles as PR

    if curve_obj is None or curve_obj.type != 'CURVE':
        return None
    if not group_name:
        return None

    col = ensure_group(group_name)
    if col is None:
        return None

    done = {'curve': False, 'profile': False, 'mesh': False}

    # 1) 曲线本身
    for c in list(curve_obj.users_collection):
        if c.get(GROUP_TAG) or c.get('hc_root'):
            c.objects.unlink(curve_obj)
    if curve_obj.name not in col.objects:
        col.objects.link(curve_obj)
    tag_object(curve_obj, T_CURVE, group_name)
    done['curve'] = True

    # 2) 它用的轮廓 → 轮廓集合（统一一个集合，不进分组）
    prof, _kind = MK.curve_profile(curve_obj)
    if prof is None:
        try:
            prof, _k = PR.profile_source(curve_obj)
        except Exception:
            prof = None
    if prof is not None:
        move_object_to_profiles(prof)
        done['profile'] = True

    # 3) 由它烘焙出的网格（按 hc_baked_from 找）
    baked = []
    for ob in bpy.data.objects:
        if ob.type == 'MESH' and ob.get(MK.BAKED_FROM) == curve_obj.name:
            baked.append(ob)
    for ob in baked:
        for c in list(ob.users_collection):
            if c.get(GROUP_TAG) or c.get('hc_root'):
                c.objects.unlink(ob)
        if ob.name not in col.objects:
            col.objects.link(ob)
        tag_object(ob, T_MESH, group_name)
    done['mesh'] = bool(baked)

    return done


def migrate_selected(context, group_name):
    """迁移当前选中的曲线（只处理 CURVE 类型，网格/轮廓自动跟随）。"""
    curves = [o for o in context.selected_objects if o.type == 'CURVE']
    results = {}
    for ob in curves:
        r = migrate_curve(ob, group_name)
        if r:
            results[ob.name] = r
    return results


def register():
    """本模块只有工具函数，没有需要注册的类。"""
    pass


def unregister():
    pass
