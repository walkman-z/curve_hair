"""发型集合管理：分组集合、视图显示切换、迁移。

设计要点（v0.43.0）：
- 【Collection 就是分组】，不另存一份模型。用户在 Outliner 里直接能看到、能拖拽。
  每个集合打 `hc_group` 标记，插件只认自己标记过的集合。
- 【单分组】：一个对象只属于一个分组集合（移动时先 unlink 所有旧集合再 link）。
- 【不嵌套】：分组平铺在根集合下。
- 【轮廓统一放一个集合】，永不显示/渲染，但仍可在帧编辑器里编辑。
- 显示切换走【对象级 hide_viewport + hide_set + hide_render】（不用 collection 的 hide 标志）。
- 【单一真相】所有显隐写入都必须经过 desired_visible() 推导（v0.55.0）。
  组眼睛、视图模式、对象行眼睛只改各自的开关状态，再由它统一算出该不该可见，
  避免两套逻辑各写一遍导致视图层和开关状态对不上。

为什么不用 collection 的 hide 标志（HairMesh 实测踩过）：
    禁用 active collection 会让 Blender 把它从 active 里踢出去，行为不可控。
我们同时维护 hide_render（HairMesh 漏了这点，导致隐藏的组渲染时仍出现）。
"""

import bpy

# ---------------------------------------------------------------- 标记常量

ROOT_NAME = 'HC 头发'            # 根集合名
GROUP_PREFIX = 'HC_'             # 分组集合名前缀（避免和用户的集合撞名）
GROUP_TAG = 'hc_group'           # 分组集合上：组名【不含前缀】
GROUP_ID = 'hc_group_id'         # 分组集合上：稳定 id（改名不影响）
TYPE_TAG = 'hc_type'             # 对象上：'curve' / 'mesh' / 'profile'
GROUP_OF = 'hc_group_of'         # 对象上：所属分组的【短名】

PROFILES_COLL_NAME = 'HC 轮廓'    # 轮廓专用集合（永不显示）

# 对象分类
T_CURVE = 'curve'      # 发型曲线（NURBS）
T_MESH = 'mesh'        # 由曲线烘焙出的网格
T_PROFILE = 'profile'  # 轮廓曲线


# ---------------------------------------------------------------- 根集合

def root_collection(create=True):
    """插件的根集合「HC 头发」。

    v0.69.0：优先按 `hc_root` 标记查找。同名但【没有标记】的集合是用户
    自己的数据（或旧版本遗留），绝不复用 —— 创建时编号避让并打上标记。
    """
    # 1) 标记优先（用户可能改了集合名）
    for c in bpy.data.collections:
        if c.get('hc_root'):
            return c
    # 2) 名字对上了但也要有标记才算我们的
    col = bpy.data.collections.get(ROOT_NAME)
    if col is not None and col.get('hc_root'):
        return col
    if not create:
        return None
    # 3) 名字被无标记集合占着 → 编号避让，绝不搬用户的集合
    base = ROOT_NAME
    cand = base
    i = 2
    while bpy.data.collections.get(cand) is not None:
        cand = f'{base} ({i})'
        i += 1
    col = bpy.data.collections.new(cand)
    bpy.context.scene.collection.children.link(col)
    col['hc_root'] = True
    return col


def profiles_collection(create=True):
    """轮廓专用集合（挂在根集合下）。

    v0.69.0：和根集合一样，优先按 `hc_profiles` 标记查找；同名但无标记
    的集合（用户自己的「HC 轮廓」）绝不复用，编号避让。
    """
    # 1) 标记优先
    for c in bpy.data.collections:
        if c.get('hc_profiles'):
            return c
    # 2) 名字对上了但也要有标记
    col = bpy.data.collections.get(PROFILES_COLL_NAME)
    if col is not None and col.get('hc_profiles'):
        return col
    if not create:
        return None
    root = root_collection(create)
    if root is None:
        return None
    base = PROFILES_COLL_NAME
    cand = base
    i = 2
    while bpy.data.collections.get(cand) is not None:
        cand = f'{base} ({i})'
        i += 1
    col = bpy.data.collections.new(cand)
    root.children.link(col)
    col['hc_profiles'] = True
    return col


def unhide_profile_collection():
    """确保「HC 轮廓」集合没有被大纲「排除」(exclude)。

    v0.65.3：轮廓集合被 exclude 后，里面的对象不属于 view_layer.objects，
    导致「编辑轮廓」之类的操作一设活动对象就抛
        错误: 视图层 'ViewLayer' 不包含对象 'xxx'
    轮廓本来的设计是「集合可见、对象自身隐藏」，不需要也不该被排除。

    返回 True 表示现在集合可访问。
    """
    col = profiles_collection(create=False)
    if col is None:
        return False
    vl = bpy.context.view_layer
    try:
        if col.name in [c.name for c in vl.layer_collection.children]:
            pass
    except Exception:
        return False

    def find_lc(lc, target):
        if lc.collection == target:
            return lc
        for ch in lc.children:
            r = find_lc(ch, target)
            if r is not None:
                return r
        return None

    lc = find_lc(vl.layer_collection, col)
    changed = False
    # 只处理找到的这一层（LayerCollection 没有 parent 属性，别往上爬）
    if lc is not None and lc.exclude:
        try:
            lc.exclude = False
            changed = True
        except Exception:
            pass
    if changed:
        try:
            vl.update()
        except Exception:
            pass
    return True


def hide_profiles():
    """把轮廓集合里的所有对象隐藏掉（显式调用，不做成 getter 的副作用）。"""
    col = profiles_collection(create=False)
    if col is None:
        return 0
    n = 0
    for ob in col.objects:
        _set_visible(ob, False)
        n += 1
    return n


def coll_name(short_name):
    """短名 → 集合真名（带前缀）。"""
    short_name = (short_name or '').strip()
    if not short_name:
        return ''
    if short_name.startswith(GROUP_PREFIX):
        return short_name          # 已经是真名
    return GROUP_PREFIX + short_name


def short_name(coll_or_name):
    """集合真名 → 短名（去前缀）。也接受短名本身。"""
    name = coll_or_name.name if hasattr(coll_or_name, 'name') else str(coll_or_name or '')
    if name.startswith(GROUP_PREFIX):
        return name[len(GROUP_PREFIX):]
    return name


def find_group_coll(name):
    """按短名找分组集合（只认带标记的，绝不返回用户的同名集合）。"""
    tag = short_name(name)
    want = coll_name(tag)
    col = bpy.data.collections.get(want)
    # 标记必须【等于】这个短名，不能只判 truthy（否则别的分组撞名会被误认）
    if col is not None and col.get(GROUP_TAG) == tag:
        return col
    # 名字被占但标记不在（比如用户手动改了名）：按标记扫
    for c in bpy.data.collections:
        if c.get(GROUP_TAG) == tag:
            return c
    return None


def group_collections():
    """所有分组集合（根集合下、带 hc_group 标记的子集合），按名字排序。"""
    root = root_collection(create=False)
    if root is None:
        return []
    out = [c for c in root.children if c.get(GROUP_TAG)]
    out.sort(key=lambda c: c.name)
    return out


def group_names():
    """所有分组的短名（不含前缀），按短名排序。"""
    out = [c.get(GROUP_TAG) or short_name(c) for c in group_collections()]
    out.sort()
    return out


def get_group(short_name):
    """按短名取分组集合。"""
    if not short_name:
        return None
    return find_group_coll(short_name)


# 默认分组（初始化用）
DEFAULT_GROUPS = ('hair_front', 'hair_side', 'hair_back', 'hair_detail',
                  'hair_inside')


def missing_default_groups():
    """还没创建过的默认分组名列表。"""
    have = set(group_names())
    return [g for g in DEFAULT_GROUPS if g not in have]


def init_default_groups():
    """创建默认分组（只创建不存在的）。

    返回 (新建列表, 已存在列表)。
    """
    exist = set(group_names())
    made = []
    existed = []
    for name in DEFAULT_GROUPS:
        if name in exist:
            existed.append(name)
            continue
        col = ensure_group(name)
        if col is not None:
            made.append(name)
    return made, existed


def ensure_group(name):
    """取得或创建分组集合。返回集合对象（失败返回 None）。

    安全规则（v0.43.1，修两个会破坏用户数据的 bug）：
      1) 只用【带前缀】的名字（HC_前发），绝不占用用户的同名集合
      2) 绝不把已存在的集合从用户的父集合里搬走
         —— 名字被非插件集合占着时，编号避让（HC_前发.001 → HC_前发 (2)）
    """
    short = short_name((name or '').strip())
    if not short:
        return None
    root = root_collection(create=True)
    if root is None:
        return None

    # 已存在（带标记）→ 直接返回
    existing = find_group_coll(short)
    if existing is not None:
        existing[GROUP_TAG] = short
        if GROUP_ID not in existing.keys():
            existing[GROUP_ID] = short
        return existing

    # 建新的：名字带前缀；撞名就编号避让，绝不复用别人的集合
    base = GROUP_PREFIX + short
    cand = base
    i = 2
    while bpy.data.collections.get(cand) is not None:
        cand = f'{base} ({i})'
        i += 1
    col = bpy.data.collections.new(cand)
    root.children.link(col)
    col[GROUP_TAG] = short
    col[GROUP_ID] = short
    col['hc_visible'] = True
    return col


def remove_group(name, move_to_root=True):
    """删除分组集合。组内对象默认上移到根集合（不删对象）。"""
    col = find_group_coll(short_name(name))
    if col is None:
        return False
    short = col.get(GROUP_TAG) or short_name(col)
    root = root_collection(create=False)
    for ob in list(col.objects):
        if move_to_root and root is not None:
            if ob.name not in root.objects:
                root.objects.link(ob)
        try:
            col.objects.unlink(ob)
        except Exception:
            pass
        # 清掉归属标记（否则残留旧组名，UI 会误判）
        if ob.get(GROUP_OF) == short:
            try:
                del ob[GROUP_OF]
            except Exception:
                pass
        # 组没了，显隐要按【当前视图模式/对象眼睛】重新算一遍
        sync_object_visibility(ob)
    bpy.data.collections.remove(col)
    return True


# ---------------------------------------------------------------- 对象归属

SNAP_OF_TAG = 'hc_snap_of'          # 快照对象上的标记（源对象 uid）
SNAP_PROFILE_COPY = 'hc_snap_profile_copy'   # 轮廓副本标记


def is_snapshot(ob):
    """是不是快照对象（含轮廓副本）。快照一律不参与分组 / 视图模式 / 烘焙。

    v0.67.0：快照改为真实对象存于 HC 快照 集合下，必须在这里排除，
    否则会被当成普通发型对象纳入管理。
    """
    if ob is None:
        return False
    try:
        return bool(ob.get(SNAP_OF_TAG)) or bool(ob.get(SNAP_PROFILE_COPY))
    except Exception:
        return False


def object_type(ob):
    """对象的分类：curve / mesh / profile；未知返回 None。

    v0.53.0：加了按 ob.type 的回退 —— 老文件里的对象没有 hc_type 标记，
    之前会返回 None 导致「只看网格」跳过它们（用户反馈网格不显示）。
    """
    if ob is None:
        return None
    if is_snapshot(ob):
        return None
    t = ob.get(TYPE_TAG)
    if t:
        return t
    # 兼容旧数据：按已有标记推断
    if ob.get('hc_profile'):
        return T_PROFILE
    if ob.get('hc_baked_from') or ob.get('hc_baked_from_name'):
        return T_MESH
    if ob.type == 'CURVE' and ob.get('hc_haircurve'):
        return T_CURVE
    # 最后按数据类型兜底（保证视图模式能作用于所有同类对象）
    if ob.type == 'MESH':
        return T_MESH
    if ob.type == 'CURVE':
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
        tag = c.get(GROUP_TAG)
        if tag:
            return tag
    return None


def move_object_to_group(ob, group_name, detach_all=True):
    """把对象移入分组集合。

    v0.49.0：默认【解绑所有其它集合】——「收纳」的语义是把这个对象
    收进插件的集合体系，不该继续留在用户原来的散落集合里
    （实测：hair.back 收进 HC_测试收纳 之后仍留在 HAIR.CURTVE.BACK）。
    detach_all=False 时只解绑分组集合（保留用户其它集合归属）。
    """
    col = ensure_group(group_name)
    if col is None or ob is None:
        return False
    for c in list(ob.users_collection):
        if detach_all or c.get(GROUP_TAG) or c.get('hc_root'):
            try:
                c.objects.unlink(ob)
            except Exception:
                pass
    if ob.name not in col.objects:
        col.objects.link(ob)
    ob[GROUP_OF] = short_name(group_name)
    sync_object_visibility(ob, short_name(group_name))
    _remember(ob)
    return True


def move_object_to_profiles(ob):
    """把轮廓对象移入轮廓集合。"""
    if ob is None or is_snapshot(ob):
        return False
    col = profiles_collection(create=True)
    if col is None:
        return False
    for c in list(ob.users_collection):
        try:
            c.objects.unlink(ob)
        except Exception:
            pass
    if ob.name not in col.objects:
        col.objects.link(ob)
    # 轮廓不归任何分组，旧的归属标记必须清掉
    if ob.get(GROUP_OF) is not None:
        try:
            del ob[GROUP_OF]
        except Exception:
            pass
    tag_object(ob, T_PROFILE)
    _set_visible(ob, False)
    # 确保集合没被大纲排除（否则里面的对象不可访问）
    try:
        unhide_profile_collection()
    except Exception:
        pass
    return True


# ---------------------------------------------------------------- 显示控制

def _set_visible(ob, on, render=True, temp=None):
    """对象级显隐。

    v0.56.0：【以用户为准】。三层状态各归各的：
      · hide_viewport / hide_render —— 【插件开关】层
        （组眼睛、视图模式、收纳同步只写这两项）
      · hide_get() —— 【用户】层
        3D 视图 H（object.hide_view_set）写它
        Alt+H（object.hide_view_clear）清它
      · temp 参数决定本函数要不要碰用户层：
        temp=None  → 【不碰】（默认，所有批量操作走这条）
        temp=True  → 一并显示（清 hide_get）
        temp=False → 一并隐藏（置 hide_get）

    为什么批量操作不碰用户层：
      用户按 H 把某个对象藏起来，是用户的决定。之后切组眼睛、切视图模式
      都不该把它变回来 —— 否则「插件操作会覆盖我的 H」。
      想恢复就按 Alt+H（Blender 原生行为，全部显示）。

    实测（Blender 5.2 / GUI）：
      H     → hide_get=True，hide_viewport 不变
      Alt+H → 全场景 hide_get=False，hide_viewport 不变
    """
    try:
        ob.hide_viewport = not on
    except Exception:
        pass
    if temp is not None:
        try:
            ob.hide_set(not temp)
        except Exception:
            pass
    if render:
        try:
            ob.hide_render = not on
        except Exception:
            pass


def plugin_visible(ob):
    """插件所有的显隐状态是否可见（只看 hide_viewport / hide_render）。

    和 is_hidden() 的区别：is_hidden 回答「用户现在看得见吗」（含 H 临时隐藏），
    本函数回答「插件设的显隐开关是什么」。一致性自检必须用这个 ——
    用户按 H 是合法操作，不该被当成插件的状态错误。
    """
    if ob is None:
        return False
    try:
        return not (ob.hide_viewport or ob.hide_render)
    except Exception:
        return False


VIEW_MODE_KEY = 'hc_view_mode'      # scene 上存当前视图模式


def current_view_mode():
    """当前视图模式（存在 scene 上，默认 DEFAULT_VIEW_MODE）。"""
    try:
        return bpy.context.scene.get(VIEW_MODE_KEY, DEFAULT_VIEW_MODE)
    except Exception:
        return DEFAULT_VIEW_MODE


OBJ_HIDDEN = 'hc_obj_hidden'        # 对象上：单对象眼睛开关（True = 用户手动关掉）
JUST_ADOPTED = 'hc_just_adopted'    # 对象上：刚被自动纳管，暂时强制可见（v0.62.0）


def object_hidden(ob):
    """对象自己的显隐开关（大纲对象行眼睛）。"""
    if ob is None:
        return False
    return bool(ob.get(OBJ_HIDDEN, False))


def set_object_hidden(ob, hidden):
    """写对象的显隐开关，并立刻同步视图层。

    这是【用户显式操作】的入口（大纲对象行眼睛 / 捕获到的 H / Alt+H），
    所以会一并把用户的临时隐藏层对齐：隐藏时置上、显示时清掉。
    内部批量操作（组眼睛、视图模式）不走这里，用 sync_object_visibility，
    不会碰用户层。

    v0.69.0：点击大纲眼睛也算「用户显式接管」，清掉 JUST_ADOPTED 的临时
    强制可见标记；另外用户点「显示」但其它开关（视图模式/组眼睛）仍判定
    不可见时，只用 hide_viewport 隐藏，绝不写 hide_set(True) —— 否则下次
    载入时会被 capture_user_hide 固化成 hc_obj_hidden=True（闭眼闭环）。
    """
    if ob is None:
        return
    if ob.get(JUST_ADOPTED):
        try:
            del ob[JUST_ADOPTED]
        except Exception:
            pass
    if hidden:
        ob[OBJ_HIDDEN] = True
    else:
        try:
            del ob[OBJ_HIDDEN]
        except Exception:
            pass
    want = desired_visible(ob)
    # 只有「用户明确要隐藏」时才把 hide_get 置上（供 Alt+H 捕获配对）；
    # 用户点显示但 desired 仍为 False → temp=True，不写 hide_set(True)。
    temp = False if (hidden and not want) else True
    sync_object_visibility(ob, explicit=True, temp=temp)


def sync_object_visibility(ob, group_name=None, explicit=False, temp=None):
    """把对象的实际显隐对齐到 desired_visible() 的判定。

    explicit=True 表示这是用户的显式指令：把 hide_get 也一起对齐。
    explicit=False（默认）只写插件开关层（hide_viewport/hide_render），
    保留用户按 H 的临时隐藏。

    temp 可显式覆盖用户层（见 set_object_hidden 的闭眼闭环说明）。
    """
    if ob is None:
        return
    want = desired_visible(ob, group_name)
    if temp is None:
        temp = want if explicit else None
    _set_visible(ob, want, temp=temp)
    # 自己改过 hide_get（explicit 模式）就必须更新捕获快照，
    # 否则下一轮 capture_user_hide 会把这次改动当成用户操作。
    if explicit:
        pid = _oid(ob)
        if pid is not None:
            try:
                _last_hide_get[pid] = bool(ob.hide_get())
            except Exception:
                pass


def mode_allows(ob, mode=None):
    """【纯类型判定】当前视图模式允许这个对象显示吗？

    只看对象本身（类型 / 是否独立网格 / 是否轮廓），不看组眼睛、
    不看对象眼睛、不看 hide_get —— 那是各开关自己的事。

    视图模式按钮改成了【强制】语义（v0.59.0）：点一下就把所有对象
    按这里的结果一刀切，并把个体开关一并清掉。
    """
    if ob is None:
        return False
    kind = object_type(ob)
    if kind == T_PROFILE:
        return False

    if mode is None:
        mode = current_view_mode()
    if mode == 'HIDEALL':
        return False
    # 独立网格（无源曲线的饰品）在任何非全隐藏模式都显示
    if is_standalone_mesh(ob):
        return True
    if mode == 'MESH':
        return kind == T_MESH
    if mode == 'CURVE':
        return kind == T_CURVE
    return True


def clear_individual_overrides(ob):
    """清掉对象的「个体不想显示」状态（对象眼睛 + 用户 H 标记）。

    视图模式强制切换时调用 —— 否则个体开关会压住强制结果，
    出现「刚点完只看网格，某个网格还是看不见」。
    """
    if ob is None:
        return False
    changed = False
    if ob.get(OBJ_HIDDEN):
        try:
            del ob[OBJ_HIDDEN]
            changed = True
        except Exception:
            pass
    try:
        if ob.hide_get():
            ob.hide_set(False)
            changed = True
    except Exception:
        pass
    if changed:
        pid = _oid(ob)
        if pid is not None:
            try:
                _last_hide_get[pid] = False
            except Exception:
                pass
    return changed


def desired_visible(ob, group_name=None):
    """【单一真相】该对象此刻应该可见吗？

    所有显隐写入都必须从这里推导，不允许各自拍脑袋。规则（全部满足才可见）：
      1. 不是轮廓（轮廓永远隐藏）
      2. 不在轮廓集合里（兜底：即使 hc_type 标记丢了也不能露出来）
      3. 对象自己的眼睛开关没被关掉（大纲对象行）
      4. 所属分组可见（组眼睛；不属于分组时视为可见）
      5. 视图模式允许该类型：
         HIDEALL → 全都不显示
         MESH    → 网格 + 独立网格（饰品等无源曲线的网格）
         CURVE   → 曲线 + 独立网格
         独立网格两种模式都显示 —— 它们没有曲线形态可切换，
         切到「只看曲线」编辑发型时，后脑勺头发/发饰仍然要看得见。

    注意：用户的 H 临时隐藏（hide_get）【不】参与这个判定 ——
    那是视图层的临时状态，不属于插件的开关体系。
    """
    if ob is None:
        return False

    kind = object_type(ob)
    if kind == T_PROFILE:
        return False

    # 兜底：轮廓集合里的任何东西都不显示，防止标记丢失时露馅
    pc = profiles_collection(create=False)
    if pc is not None:
        try:
            if ob.name in pc.objects:
                return False
        except Exception:
            pass

    # 刚复制/分离出来的对象：暂时强制可见（见 adopt_new_objects）。
    # 眼睛图标必须和实际一致，否则会显示成闭眼、点一下反而消失。
    if ob.get(JUST_ADOPTED):
        return True

    if object_hidden(ob):
        return False

    gname = group_name if group_name is not None else group_of_object(ob)
    if gname and not group_visible(gname):
        return False

    mode = current_view_mode()
    if mode == 'HIDEALL':
        return False
    # 独立网格（无源曲线的饰品）在任何模式都显示
    if is_standalone_mesh(ob):
        return True
    if mode == 'MESH':
        return kind == T_MESH
    if mode == 'CURVE':
        return kind == T_CURVE
    return True


def eye_visible(ob, group_name=None):
    """大纲眼睛图标该显示「睁开」还是「闭上」。

    和 desired_visible 的区别：JUST_ADOPTED 的对象实际被强制可见，
    眼睛也必须显示为睁开（否则用户点一下反而把它隐藏掉）。
    """
    if ob is None:
        return False
    if ob.get(JUST_ADOPTED):
        return True
    return desired_visible(ob, group_name)


def set_group_visible(group_name, on):
    """显示/隐藏一个分组：组内所有对象一起切换（级联靠遍历实现，我们不做嵌套）。

    v0.55.0：先写组状态 `hc_visible`，再按 desired_visible 逐个同步 ——
    打开组眼睛不等于无脑点亮：当前若是「只看网格」，组里的曲线仍应隐藏。
    这样组眼睛和视图模式两个开关不会互相覆盖。
    """
    col = get_group(group_name)
    if col is None:
        return 0
    # 先落盘组状态，desired_visible 才能读到新值
    col['hc_visible'] = bool(on)
    n = 0
    for ob in col.objects:
        # 切组眼睛后恢复正常规则，「刚采纳」的临时可见状态失效
        if ob.get(JUST_ADOPTED):
            try:
                del ob[JUST_ADOPTED]
            except Exception:
                pass
        sync_object_visibility(ob, short_name(group_name))
        n += 1
    return n


def group_visible(group_name):
    col = get_group(group_name)
    if col is None:
        return True
    return bool(col.get('hc_visible', True))


def set_visible_by_type(kind, on, only_in_group=None):
    """按对象类型批量显隐（内部工具，生产代码已不再使用）。

    v0.55.0：显隐统一由 desired_visible() 推导，本函数保留只为兼容外部
    脚本；插件内部一律走 sync_object_visibility / apply_view_mode。
    """
    n = 0
    if only_in_group is not None:
        g = get_group(only_in_group)
        targets = [g] if g is not None else []
    else:
        targets = group_collections()

    for g in targets:
        if g is None:
            continue
        if not group_visible(g.get(GROUP_TAG) or short_name(g)):
            continue        # 分组本身是隐藏的，不动
        for ob in g.objects:
            if object_type(ob) == kind:
                _set_visible(ob, on)
                n += 1
    return n


VIEW_MODES = (
    ('HIDEALL', '全部隐藏', '曲线和网格都隐藏，只留场景里的其它物体'),
    ('MESH', '只看网格', '隐藏发型曲线，只显示烘焙出的网格'),
    ('CURVE', '只看曲线', '隐藏网格，只显示发型曲线'),
)

VIEW_MODES_KEYS = tuple(k for k, _l, _d in VIEW_MODES)
DEFAULT_VIEW_MODE = 'MESH'


def is_standalone_mesh(ob):
    """独立网格：收纳进来的网格，但不是由曲线烘焙出来的。

    典型是后脑勺头发、发饰、饰品这类本来就用网格做的部件。
    它们没有源曲线，所以「只看网格 / 只看曲线」时都应当显示 ——
    切到只看曲线是为了编辑发型曲线，这些饰品仍然得看得见。
    """
    if ob is None or ob.type != 'MESH':
        return False
    if object_type(ob) == T_PROFILE:
        return False
    # v0.63.0：来源标记有两个字段（UID + 名字），任一存在都算"有来源"
    return not (ob.get('hc_baked_from') or ob.get('hc_baked_from_name'))


def apply_view_mode(mode):
    """视图模式切换：HIDEALL / MESH / CURVE。轮廓永远隐藏。

    v0.54.0：自己把模式记到 scene 上 —— 之前只在 UI 的 setter 里写，
    直接调用本函数（测试、或收纳时同步）读不到当前模式。
    v0.55.0：整场重算，而不是分类型开关 —— set_visible_by_type 只处理
    匹配类型的对象，若某个对象类型判定变了（标记丢失/改类型），就会
    残留上一轮的隐藏状态。
    v0.59.0：【改为强制语义】。点按钮就是「按类型一刀切」：
      · 清掉所有对象的个体开关（对象眼睛 hc_obj_hidden + 用户 H 标记）
      · 把分组眼睛全部打开（组眼睛是另一把开关，不清掉它就压住强制结果）
      · 再按 mode_allows() 逐个写显隐
    这样点「只看网格」一定能得到「只剩网格」（饰品等独立网格也显示），
    不会出现「点了但某个对象还是看不见」。

    注意：这个函数是【用户按钮】的入口。插件内部需要「尊重当前开关」的
    场合（收纳、per-group 同步、快照恢复）继续用 sync_object_visibility，
    那个走 desired_visible 的综合判定。
    """
    try:
        bpy.context.scene[VIEW_MODE_KEY] = mode
    except Exception:
        pass

    for g in group_collections():
        short = g.get(GROUP_TAG) or short_name(g)
        # 组眼睛一并打开，否则隐藏组里的对象不会被强制显示
        try:
            g['hc_visible'] = True
        except Exception:
            pass
        for ob in g.objects:
            if is_snapshot(ob):
                continue
            if ob.get(JUST_ADOPTED):
                try:
                    del ob[JUST_ADOPTED]
                except Exception:
                    pass
            clear_individual_overrides(ob)
            _set_visible(ob, mode_allows(ob, mode))

    # v0.64.0：根集合里【还没分组的】插件对象也要跟着视图模式走。
    # 「初始化样条」按用户要求建在根集合（不自动进分组），如果不处理，
    # 切「只看网格」时新曲线不会隐藏 —— 语义不一致。
    root = root_collection(create=False)
    if root is not None:
        for ob in root.objects:
            if is_snapshot(ob):
                continue
            if ob.get(TYPE_TAG) == T_PROFILE:
                continue
            if not (ob.get(TYPE_TAG) or ob.get('hc_baked_from')
                    or ob.get('hc_baked_from_name')):
                continue        # 不是插件对象，别碰
            if ob.get(JUST_ADOPTED):
                try:
                    del ob[JUST_ADOPTED]
                except Exception:
                    pass
            clear_individual_overrides(ob)
            _set_visible(ob, mode_allows(ob, mode))

    # 轮廓恒定隐藏（也清掉个体标记，避免它们干扰后续判定）
    pc = profiles_collection(create=False)
    if pc is not None:
        for ob in pc.objects:
            clear_individual_overrides(ob)
    hide_profiles()

    # 切换视图模式后把正在预览的快照也收起来，避免原对象和快照叠在一起。
    # 局部 import + try 避免 hair_sets ←→ object_snapshots 的循环依赖。
    try:
        from . import object_snapshots as OS
        OS.hide_all_snapshots()
    except Exception:
        pass


# ---------------------------------------------------------------- 分组着色
#
# 实体模式（Solid）的颜色来源是【全局】的 shading.color_type。装个探针实测：
#   · 切到 'OBJECT' 时，每个对象用【自己的 ob.color】上色
#   · 曲线、带倒角曲线、Curve to Tube 生成的管体、烘焙网格 —— 【全都有效】
#     （C&T 管体虽然求值后没有 color attribute，但 OBJECT 模式按
#       "绘制对象" 取色，所以照样跟随源曲线的 ob.color）
#   · 默认是 'MATERIAL'，用材质的 diffuse_color
#
# 所以我们只要把分组颜色写进组内每个对象的 ob.color，再把视图切到 OBJECT
# 模式，就能在实体模式下按分组区分颜色。
#
# 用户决定（v0.65.0）：
#   · 组色板直接控制（点了就刷，再点关掉）
#   · 只改插件管理的对象，用户的其它对象一律不动
#   · 关闭时只把视图模式切回 MATERIAL，ob.color 的值保留（下次开启不用重刷）

COLOR_TINT_KEY = 'hc_color_tint'      # scene：着色总开关（True = 实体模式按组上色）
DEFAULT_GROUP_COLOR = (0.5, 0.6, 1.0)
_ORIG_COLOR_KEY = 'hc_orig_color'     # 对象：开启前的原始 ob.color（用于彻底还原）


def group_color(group_name):
    """读分组颜色（3 元组）。没设过就用默认色。"""
    col = get_group(group_name)
    if col is None:
        return DEFAULT_GROUP_COLOR
    try:
        c = col.get('hc_color')
        if c and len(c) >= 3:
            return (float(c[0]), float(c[1]), float(c[2]))
    except Exception:
        pass
    return DEFAULT_GROUP_COLOR


def set_group_color(group_name, color):
    """写分组颜色，并立刻刷到对象上。

    v0.65.1：改颜色本身就说明用户想看到颜色 —— 自动开启着色总开关
    （以及把实体着色切到「物体」）。之前要用户先点总开关再改色，
    顺序反了就会觉得「改颜色没效果」。
    """
    col = get_group(short_name(group_name))
    if col is None:
        return False
    try:
        col['hc_color'] = [float(color[0]), float(color[1]), float(color[2])]
    except Exception:
        return False
    # 自动启用（幂等）
    try:
        bpy.context.scene[COLOR_TINT_KEY] = True
    except Exception:
        pass
    apply_group_colors()
    set_view_color_type('OBJECT')
    return True


def color_tint_enabled():
    try:
        return bool(bpy.context.scene.get(COLOR_TINT_KEY, False))
    except Exception:
        return False


def _iter_plugin_objects_for_color():
    """所有插件管理、需要上色的对象（分组内的 + 根集合带标记的，不含轮廓）。

    轮廓永远隐藏，不参与着色。
    """
    out = []
    seen = set()
    for g in group_collections():
        short = g.get(GROUP_TAG) or short_name(g)
        for ob in g.objects:
            if ob.name in seen:
                continue
            if is_snapshot(ob):
                continue
            if object_type(ob) == T_PROFILE:
                continue
            seen.add(ob.name)
            out.append((ob, short))
    root = root_collection(create=False)
    if root is not None:
        for ob in root.objects:
            if ob.name in seen:
                continue
            if is_snapshot(ob):
                continue
            if object_type(ob) == T_PROFILE:
                continue
            if not (ob.get(TYPE_TAG) or ob.get('hc_baked_from')
                    or ob.get('hc_baked_from_name')):
                continue
            seen.add(ob.name)
            out.append((ob, None))
    return out


def apply_group_colors():
    """把各分组的颜色刷到组内对象的 ob.color。返回上色的对象数。

    没分组的对象（根集合里刚建的初始化样条）用默认色，避免它们保持
    用户之前的颜色显得突兀。
    """
    n = 0
    for ob, gname in _iter_plugin_objects_for_color():
        rgb = group_color(gname) if gname else DEFAULT_GROUP_COLOR
        try:
            # 记住原色，方便彻底还原（目前只用到 color_tint_reset 的调试场景）
            if _ORIG_COLOR_KEY not in ob.keys():
                ob[_ORIG_COLOR_KEY] = [float(c) for c in ob.color]
            ob.color = (rgb[0], rgb[1], rgb[2], 1.0)
            n += 1
        except Exception:
            pass
    return n


def _view3d_shadings():
    """当前所有 3D 视图的 shading 设置。"""
    out = []
    try:
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                if area.type != 'VIEW_3D':
                    continue
                for space in area.spaces:
                    if space.type == 'VIEW_3D':
                        out.append(space.shading)
    except Exception:
        pass
    return out


def set_view_color_type(color_type):
    """把 3D 视图的实体模式着色方式切成指定值。返回改了几个视图。"""
    n = 0
    for shading in _view3d_shadings():
        try:
            if shading.color_type != color_type:
                shading.color_type = color_type
                n += 1
        except Exception:
            pass
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                try:
                    area.tag_redraw()
                except Exception:
                    pass
    return n


def set_color_tint(on):
    """打开/关闭「实体模式按分组上色」。

    打开：刷颜色 + 切 shading 到 OBJECT
    关闭：只切回 MATERIAL，ob.color 保留（用户要求）
    """
    try:
        bpy.context.scene[COLOR_TINT_KEY] = bool(on)
    except Exception:
        pass
    if on:
        n = apply_group_colors()
        set_view_color_type('OBJECT')
        return n
    set_view_color_type('MATERIAL')
    return 0


def reset_group_colors():
    """把对象的 ob.color 还原成开启前的值（目前仅测试/调试用）。"""
    n = 0
    for ob, _g in _iter_plugin_objects_for_color():
        try:
            orig = ob.get(_ORIG_COLOR_KEY)
            if orig and len(orig) >= 4:
                ob.color = tuple(float(c) for c in orig[:4])
                n += 1
            if _ORIG_COLOR_KEY in ob.keys():
                del ob[_ORIG_COLOR_KEY]
        except Exception:
            pass
    return n


# ---------------------------------------------------------------- 一致性自检

def is_hidden(ob):
    """对象当前【用户实际】是否看不见（三种隐藏状态任一为隐藏即算）。

    用途：大纲眼睛图标、对象行眼睛的点击判定 —— 用户按 H 临时隐藏后
    图标应当显示为隐藏，点一下能显示出来。
    """
    if ob is None:
        return True
    try:
        if ob.hide_viewport or ob.hide_render or ob.hide_get():
            return True
    except Exception:
        pass
    return not ob.visible_get()


def check_consistency():
    """自检：插件设的显隐开关，是否和 desired_visible() 的判定一致。

    只比对【插件所有】的 hide_viewport / hide_render，不管 hide_get() ——
    用户按 H 临时隐藏是合法操作，不该被算作插件状态错误。

    返回不一致记录列表 [{'name', 'kind', 'desired', 'actual', 'group'}]，
    空列表 = 视图层和插件开关状态完全一致。
    """
    bad = []
    for g in group_collections():
        short = g.get(GROUP_TAG) or short_name(g)
        for ob in g.objects:
            if is_snapshot(ob):
                continue
            if ob.get(JUST_ADOPTED):
                continue    # 刚复制/分离出来，故意强制可见（见 adopt_new_objects）
            want = desired_visible(ob, short)
            actual = plugin_visible(ob)
            if want != actual:
                bad.append({
                    'name': ob.name,
                    'kind': object_type(ob),
                    'group': short,
                    'desired': want,
                    'actual': actual,
                })
    # v0.64.0：根集合里还没分组的插件对象（初始化样条建在这里）
    root = root_collection(create=False)
    if root is not None:
        for ob in root.objects:
            if is_snapshot(ob):
                continue
            if ob.get(TYPE_TAG) == T_PROFILE:
                continue
            if not (ob.get(TYPE_TAG) or ob.get('hc_baked_from')
                    or ob.get('hc_baked_from_name')):
                continue
            if ob.get(JUST_ADOPTED):
                continue
            want = desired_visible(ob)
            actual = plugin_visible(ob)
            if want != actual:
                bad.append({
                    'name': ob.name,
                    'kind': object_type(ob),
                    'group': None,
                    'desired': want,
                    'actual': actual,
                })

    pc = profiles_collection(create=False)
    if pc is not None:
        for ob in pc.objects:
            if plugin_visible(ob):
                bad.append({
                    'name': ob.name,
                    'kind': T_PROFILE,
                    'group': PROFILES_COLL_NAME,
                    'desired': False,
                    'actual': True,
                })
    return bad


def resync_all():
    """把场景里所有插件对象的【插件显隐开关】重算一遍，返回修正条数。

    v0.56.0：不再清用户的 hide_get —— 用户按 H 的临时隐藏会保留（并已被
    capture_user_hide 并入 hc_obj_hidden）。这里只重算插件开关层。
    """
    n = 0
    for g in group_collections():
        short = g.get(GROUP_TAG) or short_name(g)
        for ob in g.objects:
            if is_snapshot(ob):
                continue
            before = plugin_visible(ob)
            sync_object_visibility(ob, short)
            if plugin_visible(ob) != before:
                n += 1

    # v0.69.0：根集合里未分组的插件对象也要同步（和 apply_view_mode /
    # check_consistency 保持一致），否则 resync 永远修不到它们。
    root = root_collection(create=False)
    if root is not None:
        for ob in root.objects:
            if is_snapshot(ob):
                continue
            if object_type(ob) == T_PROFILE:
                continue
            if not (ob.get(TYPE_TAG) or ob.get('hc_baked_from')
                    or ob.get('hc_baked_from_name')):
                continue
            if ob.get(JUST_ADOPTED):
                continue
            before = plugin_visible(ob)
            sync_object_visibility(ob)
            if plugin_visible(ob) != before:
                n += 1

    hide_profiles()
    return n


def _remember(*objs):
    """把这些对象登记为已知（插件自己搬动/创建的后不该被当新对象再采纳）。"""
    for o in objs:
        pid = _oid(o) if o is not None else None
        if pid is not None:
            _known_object_ids.add(pid)


def _apply_group_color(ob, group_name):
    """分组着色开启时，把目标分组颜色同步到刚收纳的对象上。"""
    if ob is None or not color_tint_enabled():
        return
    try:
        rgb = group_color(group_name) if group_name else DEFAULT_GROUP_COLOR
        if _ORIG_COLOR_KEY not in ob.keys():
            ob[_ORIG_COLOR_KEY] = [float(c) for c in ob.color]
        ob.color = (rgb[0], rgb[1], rgb[2], 1.0)
    except Exception:
        pass


def migrate_object(ob, group_name):
    """把任意头发对象收进分组。

    - 曲线：连同它用的轮廓（进轮廓集合）和由它烘焙的网格（同组）
    - 网格：直接收进分组（有些发型本来就用网格做的，没有源曲线）
    - 轮廓：不收进分组，统一进轮廓集合

    返回 {'curve': bool, 'mesh': bool, 'profile': bool} 或 None。
    """
    from . import marks as MK
    from . import profiles as PR

    if ob is None or not group_name:
        return None
    if is_snapshot(ob):
        return None          # 快照不参与分组管理

    short = short_name(group_name)
    col = ensure_group(short)
    if col is None:
        return None

    done = {'curve': False, 'mesh': False, 'profile': False}

    # ---- 网格：独立收纳（不必有源曲线）
    if ob.type == 'MESH':
        if object_type(ob) == T_PROFILE:
            return None
        for c in list(ob.users_collection):
            try:
                c.objects.unlink(ob)
            except Exception:
                pass
        if ob.name not in col.objects:
            col.objects.link(ob)
        tag_object(ob, T_MESH, short)
        if ob.get(JUST_ADOPTED):
            try:
                del ob[JUST_ADOPTED]
            except Exception:
                pass
        sync_object_visibility(ob, short)
        _apply_group_color(ob, short)
        _remember(ob)
        done['mesh'] = True
        return done

    # ---- 曲线：连同轮廓 + 烘焙网格
    if ob.type != 'CURVE':
        return None

    for c in list(ob.users_collection):
        try:
            c.objects.unlink(ob)
        except Exception:
            pass
    if ob.name not in col.objects:
        col.objects.link(ob)
    tag_object(ob, T_CURVE, short)
    # 明确由用户收纳：临时「刚采纳」强制可见标记失去意义
    if ob.get(JUST_ADOPTED):
        try:
            del ob[JUST_ADOPTED]
        except Exception:
            pass
    sync_object_visibility(ob, short)
    _apply_group_color(ob, short)
    _remember(ob)
    done['curve'] = True

    # 它用的轮廓 → 轮廓集合（统一一个集合，不进分组）
    prof, _kind = MK.curve_profile(ob)
    if prof is None:
        try:
            prof, _k = PR.profile_source(ob)
        except Exception:
            prof = None
    if prof is not None and prof != ob:
        move_object_to_profiles(prof)
        done['profile'] = True

    # 由它烘焙出的网格
    # v0.63.0：按【UID】匹配（曲线改名后仍然认得出）。
    # 旧文件里 hc_baked_from 存的还是名字 —— baked_by() 内部会兜底按名字比。
    baked = [m for m in bpy.data.objects
             if not is_snapshot(m) and MK.baked_by(m, ob)]
    # 退路：命名约定 <曲线名>_mesh（标记完全丢失的情况）。
    # 注意：如果这个网格已经明确指向【别的曲线】，绝不能抢过来。
    if not baked:
        alt = bpy.data.objects.get(f'{ob.name}_mesh')
        if alt is not None and alt.type == 'MESH' and not is_snapshot(alt):
            has_other_src = bool(alt.get('hc_baked_from')
                                 or alt.get('hc_baked_from_name'))
            if not has_other_src or MK.baked_by(alt, ob):
                baked = [alt]
    for m in baked:
        for c in list(m.users_collection):
            try:
                c.objects.unlink(m)
            except Exception:
                pass
        if m.name not in col.objects:
            col.objects.link(m)
        tag_object(m, T_MESH, short)
        if m.get(JUST_ADOPTED):
            try:
                del m[JUST_ADOPTED]
            except Exception:
                pass
        sync_object_visibility(m, short)
        _apply_group_color(m, short)
        _remember(m)
    done['mesh'] = bool(baked)

    return done


# 兼容旧名字
def migrate_curve(curve_obj, group_name):
    return migrate_object(curve_obj, group_name)


def migratable_objects(context):
    """当前选中里可以收纳进分组的对象（曲线 + 网格，排除轮廓）。"""
    out = []
    for ob in context.selected_objects:
        if is_snapshot(ob):
            continue
        if ob.type not in {'CURVE', 'MESH'}:
            continue
        if ob.get(TYPE_TAG) == T_PROFILE:
            continue
        out.append(ob)
    return out


def migrate_selected(context, group_name):
    """收纳当前选中的曲线和网格。

    - 选中曲线：连同轮廓（进轮廓集合）和由它烘焙的网格（同组）
    - 选中网格：直接收进分组（有些发型本来就用网格做的，没有源曲线）
    """
    objs = migratable_objects(context)
    results = {}
    for ob in objs:
        r = migrate_object(ob, group_name)
        if r:
            results[ob.name] = r
    return results


# ------------------------------------------------------ 用户 H / Alt+H 捕获
#
# 设计（v0.56.0，按用户要求「以用户为准」）：
#   用户在 3D 视图按 H 隐藏对象，Blender 只写 hide_get()。我们把这个结果
#   【并入插件开关】hc_obj_hidden —— 即「用户不想看它」。之后切组眼睛、
#   切视图模式，对象都保持不显示，不会被插件的批量操作冲掉。
#   按 Alt+H 时 hide_get 被全场景清掉，同样并入：开关打开、恢复显示。
#
# 为什么用 depsgraph 观察而不是拦截 keymap：
#   · --background 下 keymap 是空的，无法可靠测试
#   · 覆盖原生 H 会和用户自定义快捷键冲突
#   而 hide_get 只有用户操作会写（插件批量操作只碰 hide_viewport/hide_render，
#   实测两层完全隔离），所以观察它不会误伤插件的自身操作。

_last_hide_get = {}         # 对象指针 → 上一轮 hide_get()（v0.62.1 起不用名字）


def _pending_objs():
    """所有可能被用户 H 的插件对象。

    包含两层：
      · 分组集合里的对象（正常收纳过的）
      · 根集合里还没分组的、但带插件标记的对象（刚创建/待收纳）
    绝不包含用户的其它对象 —— 只认插件自己的标记。
    """
    out = []
    seen = set()
    for g in group_collections():
        for ob in g.objects:
            if is_snapshot(ob):
                continue
            if ob.name not in seen:
                seen.add(ob.name)
                out.append(ob)
    root = root_collection(create=False)
    if root is not None:
        for ob in root.objects:
            if ob.name in seen:
                continue
            if is_snapshot(ob):
                continue
            if ob.get(TYPE_TAG) or ob.get('hc_baked_from') or ob.get('hc_baked_from_name') or ob.get('hc_haircurve'):
                seen.add(ob.name)
                out.append(ob)
    return out


def capture_user_hide():
    """把用户 H / Alt+H 造成的变化并入插件开关。

    返回本次被捕获（状态有变）的对象名列表。

    规则（只看用户层 hide_get）：
      · hide_get = True  → hc_obj_hidden = True（用户不想看它）
      · hide_get = False → 清 hc_obj_hidden（用户要它回来）

    首次见到某对象时也按上述规则【采纳】当前状态 —— 否则「先按 H 再触发
    捕获」的时序会漏掉，打开旧文件里已被 H 的对象也接不上。
    只处理插件管的非轮廓对象；轮廓本来就永久隐藏，不参与。
    """
    global _last_hide_get
    if not _data_ready():
        return []
    changed = []
    for ob in _pending_objs():
        if object_type(ob) == T_PROFILE:
            continue
        try:
            cur = bool(ob.hide_get())
        except Exception:
            continue
        pid = _oid(ob)
        prev = _last_hide_get.get(pid)
        if prev is not None and cur == prev:
            continue
        _last_hide_get[pid] = cur

        has_flag = bool(ob.get(OBJ_HIDDEN, False))
        if cur and not has_flag:
            # 用户按 H：标记为插件不显示，并把插件开关层也对齐
            # （只写标记不够 —— desired_visible 变了但视图层还没变，
            #   自检会报不一致；这里同步一次但不碰 hide_get，它已是 True）
            ob[OBJ_HIDDEN] = True
            sync_object_visibility(ob)
            changed.append(ob.name)
        elif (not cur) and has_flag:
            # 用户 Alt+H：清掉开关，回到 desired 判定的显示状态
            try:
                del ob[OBJ_HIDDEN]
            except Exception:
                pass
            sync_object_visibility(ob, explicit=True)
            changed.append(ob.name)
    return changed


def prime_user_hide():
    """记录当前 hide_get 快照（不产生任何动作）。

    在插件批量操作前后调用，避免把插件自己造成的状态变化当成用户 H。
    （插件操作不写 hide_get，理论上不会误判；这里作为额外保险。）
    """
    global _last_hide_get
    _last_hide_get = {}
    if not _data_ready():
        return
    for ob in _pending_objs():
        pid = _oid(ob)
        if pid is None:
            continue
        try:
            _last_hide_get[pid] = bool(ob.hide_get())
        except Exception:
            pass


# ------------------------------------------------------ 新对象自动纳管
#
# 用户的两种常用操作会产生「新的曲线对象」：
#   (1) 复制已有曲线对象（Shift+D / Ctrl+C+V）
#   (2) 编辑模式下选一条 spline 按 P 分离
#
# 实测（Blender 5.2）两种操作都会让新对象【继承】源对象的
#   · 所在集合（所以自动就在插件分组里了）
#   · 自定义属性 hc_type / hc_group_of
#   · 修改器（含细分）
# 但也会继承 hide_render=True（源对象烘焙后被隐藏过）——
# 结果就是「分离出来的曲线看不见」或者「复制出来是隐藏的」。
#
# 所以这里只需要做一件事：发现新出现的插件对象时，把它的显隐对齐到
# 当前视图模式，让它立刻可见可操作。分组归属已经天然继承了，无需处理。

_known_object_ids = set()       # 对象 as_pointer()，不是名字


def _oid(ob):
    """对象的稳定标识（内存指针）。

    v0.62.1：不能用 name —— 改名后旧名失效，对象会被当成新对象再次采纳
    （实测：只看网格模式下给曲线改名，它会被强制显示并打上 JUST_ADOPTED）。
    用指针还能顺带解决「删除后同名重建」被漏掉的问题。
    """
    try:
        return ob.as_pointer()
    except Exception:
        return None


def _data_ready():
    """bpy.data 是否可用。

    插件 register() 执行时 Blender 还在加载扩展，bpy.data 是 _RestrictData
    （没有 collections/objects）。任何访问数据的操作都必须先过这里，
    否则 register 直接抛异常、整个插件加载失败（v0.62.1 踩过）。
    """
    try:
        _ = bpy.data.collections
        return True
    except Exception:
        return False


def _all_plugin_objects():
    """当前场景里所有插件管的对象（分组内的 + 根集合里带标记的）。"""
    if not _data_ready():
        return []
    out = []
    seen = set()
    for g in group_collections():
        for ob in g.objects:
            if is_snapshot(ob):
                continue
            if object_type(ob) == T_PROFILE:
                continue        # 轮廓不参与自动纳管（永不显示）
            pid = _oid(ob)
            if pid is None or pid in seen:
                continue
            seen.add(pid)
            out.append(ob)
    root = root_collection(create=False)
    if root is not None:
        for ob in root.objects:
            pid = _oid(ob)
            if pid is None or pid in seen:
                continue
            if is_snapshot(ob):
                continue
            if object_type(ob) == T_PROFILE:
                continue        # 防止轮廓对象被强行点亮
            if (ob.get(TYPE_TAG) or ob.get('hc_baked_from')
                    or ob.get('hc_baked_from_name')):
                seen.add(pid)
                out.append(ob)
    return out


def prime_known_objects():
    """记录当前已知的插件对象（插件自己创建对象后、切换文件后调用）。

    v0.62.1：改用对象指针做键；另外在 load_post 时也必须重新 prime，
    否则打开已有文件后所有对象都不在名单里，会被当成「新建的」全部点亮。

    register() 阶段 bpy.data 还不可用，此时直接跳过（不报错）。
    """
    global _known_object_ids
    if not _data_ready():
        _known_object_ids = set()
        return
    _known_object_ids = set()
    for ob in _all_plugin_objects():
        pid = _oid(ob)
        if pid is not None:
            _known_object_ids.add(pid)


def adopt_new_objects():
    """把新出现的插件对象纳入管理并同步显隐。

    返回被采纳的对象名列表。

    判定「新对象」：在插件管的集合里、带插件标记、但不在已知名单里。
    采纳动作：
      · 补全 hc_type 标记（继承时通常已有，缺了按 ob.type 推断）
      · 补全 hc_group_of（继承时通常已有，缺了按所在集合推断）
      · 清掉继承来的隐藏状态 —— 用户刚复制/分离出来，一定要看得见
      · 按当前视图模式同步显隐
    """
    global _known_object_ids
    if not _data_ready():
        return []
    current = {}
    for ob in _all_plugin_objects():
        pid = _oid(ob)
        if pid is not None:
            current[pid] = ob

    new_ids = [pid for pid in current if pid not in _known_object_ids]
    adopted = []
    for pid in new_ids:
        ob = current[pid]
        _known_object_ids.add(pid)
        try:
            kind = object_type(ob)
            if not ob.get(TYPE_TAG) and kind:
                # 按类型补标记（避免独立网格被当成无主的）
                gname = group_of_object(ob)
                tag_object(ob, kind, gname or '')
            # 分组标记缺失但对象已在某个分组集合里 → 补上
            if not ob.get(GROUP_OF):
                gname = group_of_object(ob)
                if gname:
                    ob[GROUP_OF] = gname
            # P 分离 spline / Shift+D 复制会把原对象的全部自定义属性克隆过来。
            # 若新对象的 hc_uid 与场景中另一个非快照对象重复，必须立刻清除
            # 副本继承的 hc_uid 与快照状态（hc_snap_last_ver / hc_snap_sel），
            # 避免新对象串台显示/误覆盖原对象的快照，并保证新对象拍照从 v1 起步。
            try:
                uid = ob.get('hc_uid')
                if uid and any(
                    o is not ob and not is_snapshot(o)
                    and o.get('hc_uid') == uid
                    for o in bpy.data.objects
                ):
                    for k in ('hc_uid', 'hc_snap_last_ver', 'hc_snap_sel'):
                        if k in ob.keys():
                            del ob[k]
            except Exception:
                pass
            # 刚复制/分离出来的对象：清掉继承的隐藏状态，让它【立刻可见】。
            #
            # v0.62.0：这里刻意【不】按当前视图模式重算 —— 用户刚复制/分离
            # 出一条曲线，就是想接着编辑它；如果当前是「只看网格」，
            # 按模式重算会把它立刻藏起来，用户会以为操作失败了。
            # 显隐在下一次切视图模式 / 切组眼睛时按规则走。
            ob.hide_viewport = False
            ob.hide_render = False
            try:
                ob.hide_set(False)
            except Exception:
                pass
            if ob.get(OBJ_HIDDEN):
                try:
                    del ob[OBJ_HIDDEN]
                except Exception:
                    pass
            # 打标记：让一致性自检知道这是「刚复制/分离出来、故意强制可见」，
            # 不是状态错误。下一次切视图模式会清掉这个标记并正常按规则走。
            try:
                ob[JUST_ADOPTED] = True
            except Exception:
                pass
            # 同步捕获快照，避免下一轮把这次改动误判成用户按 H
            try:
                pid2 = _oid(ob)
                if pid2 is not None:
                    _last_hide_get[pid2] = bool(ob.hide_get())
            except Exception:
                pass
            adopted.append(ob.name)
        except Exception:
            pass

    # ABA 指针清理：对象删除后 _known_object_ids / _last_hide_get 还留着
    # 已失效的 as_pointer，长期积累（指针复用还可能误判）。只保留仍存活的。
    try:
        live = {_oid(o) for o in bpy.data.objects}
    except Exception:
        live = set()
    _known_object_ids.intersection_update(live)
    for pid in list(_last_hide_get):
        if pid not in live:
            try:
                del _last_hide_get[pid]
            except Exception:
                pass
    return adopted


_IN_DEPSGRAPH = False       # 模块级重入守卫（depsgraph 回调里可能再次触发更新）


@bpy.app.handlers.persistent
def on_depsgraph_update(scene, depsgraph):
    """depsgraph 回调：捕获用户 H / Alt+H + 采纳新对象。"""
    global _IN_DEPSGRAPH
    if _IN_DEPSGRAPH:
        return
    _IN_DEPSGRAPH = True
    try:
        try:
            adopt_new_objects()
        except Exception:
            pass
        try:
            capture_user_hide()
        except Exception:
            pass
    finally:
        _IN_DEPSGRAPH = False


@bpy.app.handlers.persistent
def on_load_post(*_args):
    """打开/新建文件后重建「已知对象」名单。

    v0.62.1：不做这一步的话，换文件后场景里所有插件对象都不在名单里，
    会被 adopt_new_objects 当成「新建的」而全部强制显示 ——
    直接把用户的视图模式状态冲掉。
    """
    try:
        prime_known_objects()
        _last_hide_get.clear()
    except Exception:
        pass
    # v0.65.3：把它修好，别等用户点「编辑轮廓」时才补救。
    # 轮廓集合被大纲「排除」后，里面的对象不属于 view_layer，
    # 任何设活动对象的操作都会抛「视图层不包含对象」。
    try:
        unhide_profile_collection()
    except Exception:
        pass


def register():
    if on_depsgraph_update not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(on_depsgraph_update)
    if on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(on_load_post)
    prime_known_objects()


def unregister():
    global _last_hide_get, _known_object_ids
    # 用 while 而不是 if：热重载期间若 handler 被重复挂上，一次清干净。
    while on_depsgraph_update in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(on_depsgraph_update)
    while on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(on_load_post)
    _last_hide_get = {}
    _known_object_ids = set()
