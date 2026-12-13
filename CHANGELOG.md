## [0.71.1] - 2026-12-13

### 改进：在「活动样条线」子面板直接提供渐变扭转参数控件（`curve_tilt.py`）

- **问题根因**：`v0.71.0` 仅将「扭转角度」「影响点数」「分布方式」「衰减曲线」「反转方向」作为算子自身属性依赖左下角 Redo 面板调整，而 Blender 左下角 Redo 面板默认折叠（或用户关闭了「调整上一步操作」），导致用户在 N 面板中只看到执行按钮，找不到设置数值的位置。
- **改进内容**：
  - 在 `bpy.types.Scene` 上幂等注册 `hc_tilt_angle` / `hc_tilt_span_count` / `hc_tilt_spacing` / `hc_tilt_falloff` / `hc_tilt_reverse`（热重载保留已填值，完全卸载时清理）。
  - 在 `CH_PT_active_spline_tools` 面板中直接绘制 **扭转角度（°）**、**影响点数（0=整条）**、**分布方式**、**衰减曲线** 与 **反转方向** 控件；点击「渐变扭转 / 拉匀倾斜」时自动透传面板参数，点击后仍可继续使用左下角 Redo 面板实时微调（调整后自动回写同步面板）。
  - `apply_gradual_tilt()` / `apply_smooth_tilt()` 修改控制点倾斜后调用 `data.update_tag()` 确保视口与几何节点管体即时刷新。

### 测试
- `tools/test_curve_tilt.py` 增至 **129 条断言全绿**（新增面板 5 控件渲染、参数透传、热重载保值、Redo 同步与完全卸载清理校验），装机版 `smoke_test.py` 与 `test_hot_reload.py` 全部通过。

## [0.71.0] - 2026-12-13

### 新增：曲线渐变扭转 / 拉匀倾斜 与「活动样条线」扩展子面板（`curve_tilt.py` / `profiles.py`）

- **曲线渐变扭转（`CH_OT_curve_gradual_tilt`，原生左下角 Redo 实时调参）**
  - 按每条样条线自身拓扑独立计算权重，绝不跨样条误伤其他发束；支持 NURBS、POLY 与 Bezier（含三选点标志兜底）及多样条同时编辑。
  - 选点模式自动适配：
    - 选单个末端（或起点）：沿样条向内渐变 `span_count` 个连续控制点（例如选中末端、`角度=60°`、`点数=4` 时，4 个控制点精确叠加 `15° / 30° / 45° / 60°`；`点数=0` 自动覆盖整条样条）。
    - 选单个中间点：向两侧按 `span_count` 对称渐变衰减。
    - 选多个点：取该样条选中起止区间做线性/曲线渐变（可勾选「反向」对调固定端与最大扭转端）。
  - 支持「按序号 (`INDEX`) / 按弧长 (`ARC_LENGTH`)」两种分布、「线性 / 平滑 / 缓入 / 缓出」四种衰减曲线，采用相对增量叠加并配合 Blender 原生 Redo 面板拖拽实时预览，可随时 `Ctrl+Z` 一步撤回。

- **拉匀倾斜（`CH_OT_curve_smooth_tilt`）**
  - 在当前选中控制点范围内，以首尾选中点的现有 `tilt` 为基准线性（或平滑/缓入/缓出、按序号/按弧长）插值拉平中间点的扭转值，方便一键修顺手调歪的局部扭转。

- **原生「活动样条线」子面板挂载（`CH_PT_active_spline_tools`）**
  - 通过 `bl_parent_id = 'VIEW3D_PT_active_spline'`（`Item` 侧边栏，仅 `EDIT_CURVE` 显示）直接挂在 Blender 原生活动样条线面板下方，不覆盖原生 UI；集成「渐变扭转」「拉匀倾斜」以及「编辑轮廓」「实例化 Shape」入口，并注册进 `__init__.py` 与 `reload.MODULE_ORDER`。

- **曲线编辑模式下就地「编辑轮廓」不退出编辑态（`profiles.py`）**
  - 根因：`CH_OT_edit_curve_profile.execute()` 旧实现无条件将 `view_layer.objects.active` 切换为隐藏的轮廓对象，导致在 `EDIT_CURVE` 下点击「编辑轮廓」时被强制踢回物体模式。
  - 修复：检测到当前处于 `EDIT_CURVE` 时跳过切换活动对象与选中轮廓，直接按 `profile=prof.name` 打开轮廓帧编辑器，编辑完帧后无缝留在原曲线编辑模式继续调点。

### 测试
- 新增 `tools/test_curve_tilt.py`（109 条断言全绿，覆盖 `15°/30°/45°/60°` 精确梯度、整条/起点/中点对称/多点区间/多曲线/Bezier/弧长/四衰减/反向/拉匀倾斜、编辑模式调用编辑轮廓保活、`Panel.draw()` AST 只读、`MODULE_ORDER` 与 Blender 5.2 图标枚举 `BAD_ICONS: []`）。
- 关联回归套件全部通过：`test_frame_and_profiles_fixes.py` (61)、`test_profile_exclude.py` (18)、`test_instance_profile.py` (17)、`test_panel_slim.py` (20) 及装机版 `smoke_test.py` / `test_hot_reload.py`。

## [0.70.1] - 2026-12-13

### UI 重构：拆分「角色集合」与「头发管理」双面板、根治窄栏错位（`hair_outliner.py` / `hair_sets.py`）

- **彻底拆开角色其他集合与头发集合**
  - **`角色集合` 面板（`CH_PT_sets`，`bl_order=-1`）**：只管理 `body` / `head` / `cloth` / `item` / `骨骼` 及自定义角色子集合；顶部瘦身为单行 `[ + 新建 ] [ 着色：开/关 ]`（去除整行刺眼大蓝条）、缺失时才显示「初始化角色集合」、单行搜索框与角色树，彻底剥离所有头发专属杂项。
  - **`头发管理` 面板（`CH_PT_hair_sets`，`bl_order=0`）**：集中全部头发专属工作流——单行视图切换（全部隐藏 / 只看网格 / 只看曲线）、全带中文文字的工具条（`+ 样条` / `批量烘焙` / `+ 组`，消灭无文字神秘图标）、头发集合树（支持 `hair` 总组及其子组，并兼容旧文件平铺 `hair_*` 分组）与紧凑轮廓入口（含「移入轮廓」文字按钮）。
  - **`细分与着色` 子面板（`CH_PT_hair_mesh_tools`，`bl_parent_id='CH_PT_hair_sets'`，`DEFAULT_CLOSED`）**：挂在「头发管理」下且默认折叠，不再平时占位或截断标题。

- **根治窄 N 面板下集合行左右错位与图标被顶出边界**
  - 根因：旧版一行并排塞了 7 个图标且中间集合名使用 `alignment='LEFT'` 按文字收缩，短名（如 `tail`）导致右侧按钮缩在中间，长名（如 `hair_side`/`hair_detail`）把行尾 `∨` 顶出右边界。
  - 修复：合并「选中指示」与「集合名」为一体（点击集合名即一键选组/反选，活动/全选高亮蓝色按下、部分选中浮起），每行采用 `split(factor=0.62)` 硬切左右两区——左侧严格左对齐（`pad.label(text='')` 有效缩进 + 折叠三角 + 集合名按钮），右侧固定 4 个统一无框图标（`[👁][☆][↓][⋮]`）`alignment='RIGHT'` 贴右笔直对齐；对象行同构 `split(factor=0.86)` 左侧名字 + 右侧贴边眼睛。

### 测试
- 更新 `tools/test_character_outliner_ui.py`（138 条断言全绿），连同 `test_character_sets` (94) / `test_sets_outliner_mesh_init_fixes` (94) / `test_panel_slim` (20) / `test_group_color` (32) / `test_init_groups` (51) / `test_mesh_tools` (66) / `test_hair_sets` (143) 及装机版 `smoke_test.py` / `test_hot_reload.py` 全部通过；全项目图标枚举 `BAD_ICONS: []`。

## [0.70.0] - 2026-12-13

### 架构升级：扩展为角色通用大纲与对象快照工具（「角色工具」/「角色集合」）

- **侧边栏更名与默认角色集合树**（`hair_sets.py` / `hair_outliner.py` / `panel.py` / `reference.py` / `object_snapshots.py`）
  - 4 个 N 面板侧边栏分类统一更名为「角色工具」，大纲面板更名为「角色集合」。
  - 角色根集合更名为 `HC 角色`（带 `hc_root` 标记）；初始化自动创建角色根空物体 `HC_Root`（`hc_char_root=True`）及完整默认层级树：
    `body`、`head`、`cloth`、`item`、`骨骼`、`hair`（`hc_role='hair'`，下辖 `hair_front` / `hair_side` / `hair_back` / `hair_detail` / `hair_inside`）。
  - 取消旧单层限制，**支持任意多层集合嵌套**（`iter_group_tree()` / `ensure_group(name, parent=...)`）；删除中间层分组时，其子集合与对象自动上移一层到父集合，绝不删物体。
  - 新增 `ARMATURE` 骨架类型纳管（`T_ARMATURE`），与独立网格一样在「只看网格 / 只看曲线」模式下保持可见，受组眼睛 / Solo / 全部隐藏 / 个体隐藏控制。

- **统一根空物体父级（仿 `mmd_tools`）**（`hair_sets.py` / `hair_init.py` / `marks.py`）
  - 新增 `attach_to_char_root()`：收纳、初始化样条、烘焙新网格与自动纳管时，仅对 `ob.parent is None` 的顶层物体设父级为 `HC_Root` 并保持世界变换（Keep Transform）；已有父级（如已绑定骨架/骨骼的网格）严格保护不篡改；`HC 轮廓` 绝不挂 `HC_Root`。

- **五角星累加 Solo + 选中集合高亮 + 紧凑行尾菜单**（`hair_sets.py` / `hair_outliner.py`，参考 `rig_creator`）
  - 五角星 Solo（`SOLO_ON` / `SOLO_OFF`）采用累加语义并融入 `desired_visible()` 单一真相：支持多组同时点亮独显、父组 Solo 显示全部子组、子组 Solo 穿透父组闭眼、取消全部 Solo 无损恢复原有眼睛状态；独显激活时顶部提供「全部取消」条。
  - 分组行新增三态选中指示与一键选组/反选按钮（`CH_OT_group_select_objects`），即使分组折叠也能一眼看出活动对象与选区所在集合；组内选中对象行同步高亮。
  - 改色 / 新建子集合 / 重命名 / 删除集合收进分组行尾「更多」弹出菜单（`popup.layout`），大幅减少行宽占用，多层缩进下窄 N 面板依旧清晰不挤压；过滤框升级为多层深树穿透搜索。

- **头发工具作用域严格隔离**（`mesh_tools.py` / `marks.py` / `hair_init.py`）
  - 细分 0/1/2/3、着色（平滑/平直/自动平滑）及批量烘焙仅作用于 `hair` 总组及其全部后代子集合（及根集合未分组头发），绝不误伤 `body` / `head` / `cloth` / `item` / `骨骼`。

- **网格快照外部父级与修改器依赖前置拦截**（`object_snapshots.py` / `docs/object-snapshots.md`）
  - 新增纯只读 `mesh_snapshot_block_reason(ob)`，网格快照仅允许「无父级或挂在 `HC_Root` 下」且「无任何外部对象/集合修改器依赖、无 `SURFACE_DEFORM`/`MESH_DEFORM`/`LAPLACIANDEFORM` 绑定型修改器」的自包含模型（局部修改器与 `Smooth by Angle` 及形态键 Shape Keys 完整支持）；超界时 API、算子与面板三层一致拦截并给出具体原因提示。
  - `apply_snapshot()` 仅在父级完全一致时还原局部变换，防止父级变动后瞬移；`ARMATURE` 选中时友好提示暂不支持快照。

### 测试
- 新增 3 个专项回归套件，合计 384 条断言全部通过：`test_character_sets.py` (94)、`test_character_outliner_ui.py` (134)、`test_mesh_snapshot_guard.py` (156)。
- 全量回归（全部自动化套件）与装机版 `smoke_test.py` / `test_hot_reload.py` 及全项目 Blender 5.2 图标枚举与 `Panel.draw()` 只读校验均 0 异常。

## [0.68.4] - 2026-12-13

### 修复
- **多 spline 曲线 `P` 分离或 `Shift+D` 复制后快照串台与首次拍照跳号**
  - 根因：Blender 的 `curve.separate()` 与 `Shift+D` 会把原对象的 `hc_uid`、`hc_snap_last_ver`、`hc_snap_sel` 等全部自定义属性克隆给新对象；`hair_sets.adopt_new_objects()` 未清理这些重复属性，导致选中新对象时会列出/预览/覆盖/删除原对象的快照，且新对象首次拍照时版本号会沿用旧水位跳号（如直接从 `v3` 起步）。
  - 修复（两道防线）：
    - `hair_sets.adopt_new_objects()`：采纳新对象时若发现 `hc_uid` 与已有非快照对象重复，立即清除新对象继承来的 `hc_uid`、`hc_snap_last_ver`、`hc_snap_sel`，使新对象成为干净独立的 0 快照对象；
    - `object_snapshots.py`：强化 `_find_by_uid()` 在撞 UID 时稳定选出真正原主人（按快照 `SNAP_SOURCE_NAME` / UID 原名 / 非 `.001` 后缀）；`list_snapshots()` 对非原主人的未纳管副本返回 `[]` 杜绝串台；`create_snapshot()` 在 `ensure_uid()` 重分配新 UID 时同步清除继承的 `hc_snap_last_ver` / `hc_snap_sel`，确保新对象首次拍照从 `v1` 开始。

### 测试
- `tools/test_object_snapshots_ux.py` 增至 119 条断言，新增真实 `bpy.ops.curve.separate()` 分离与未纳管 `copy()` 副本双场景回归；相关 6 个套件共 492 条断言及装机版 `smoke_test.py` / `test_hot_reload.py` 全部通过。

## [0.68.3] - 2026-12-12

### 修复
- **点击快照 `vX` 后 N 面板变成「先选中一个网格或曲线对象」、无法继续连续切换**（用户实测反馈）
  - 根因：点击 `v2` 时 `show_snapshot()` 会把原对象设为 `hide_viewport = True`；在真实 Blender 5.2 GUI 的 3D 视口上下文中，隐藏对象会导致 `context.active_object` 返回 `None`，而 `CH_PT_object_snaps.draw()` 与 `CH_OT_snap_create` 之前只读 `context.active_object`，于是面板直接落入 `ob is None` 分支，无法继续点 `v1` 或「当前（最新）」。此前无头测试传入了非空假上下文未能复现该差异。
  - 修复：
    - 新增 `_raw_active_object(context)`（优先 `context.active_object`，为空回退 `context.view_layer.objects.active`）与 `_resolve_panel_target(context)`（当两者均为空且当前存在正在预览的快照时，锁定回退到当前正在预览的源对象 `_LAST_PREVIEW_UID`）；
    - `CH_PT_object_snaps.draw()` 与 `CH_OT_snap_create` 统一改用 `_resolve_panel_target(context)` 且面板显式传递 `op.name = ob.name`；
    - `auto_restore_unfocused_previews()` 记录进入快照后的基准活动指针 `_WATCHED_BASE_ACTIVE`，避免把隐藏导致的 `active=None` 误判为失焦而立刻隐藏刚点出的快照，同时在点选别的物体时仍即时自动归位；
    - 新增 `_restore_focus()`，切回「当前（最新）」、应用快照、删除当前预览快照或看旧快照拍新快照恢复原对象后，顺手恢复活动与选中状态。

### 测试
- `tools/test_object_snapshots_ux.py` 增至 110 条断言，新增「真实 GUI 隐藏后 `context.active_object=None` 与 `view_layer.objects.active=None`」双场景回归测试；相关全部测试与装机版 `smoke_test.py` / `test_hot_reload.py` 全绿。

## [0.68.2] - 2026-12-12

### 交互精炼：对象快照统一单选列表、焦点离开自动归位与编辑态无缝往返（`object_snapshots.py`）

- **「当前（最新）」置顶的统一单选列表（所见即所选）**
  - 移除顶部预览横幅与冗余的「退出预览 / 预览 vX」按钮；当对象有快照时，列表第 1 行固定为「当前（最新）」（原对象本身，视图模式隐藏时自动标示「当前（最新 · 视图隐藏）」），下方按版本号倒序排列 `vN ... v1`。
  - 列表项改为纯粹的单选切换：可连续点击 `v1` → `v2` → `当前（最新）` 秒切；看「当前」时底部仅保留「拍快照」，看某个 `vX` 时底部自然显示该版本详情与「应用 / 备注 / 删除」。
  - 0 个快照时不画多余的「当前（最新）」，仅保留空状态提示、竖排关联曲线/网格跳转提示与「拍快照」。

- **焦点离开自动归位（且绝不抢占新选中的物体）**
  - 新增 `@bpy.app.handlers.persistent` 的 `on_depsgraph_update` / `on_load_post` 与 `auto_restore_unfocused_previews()`（带重入守卫与空集合零开销早退）。
  - 正在查看某对象的快照时，若点选了别的物体或焦点变为 `None`，自动将该对象切回原对象，同时绝不修改 `active_object`、选区与模式；若是在 Outliner 中点击该对象自己的快照，则不误隐藏。

- **建模手感细节补齐**
  - **纯切换不污染 `Ctrl+Z`**：`CH_OT_snap_show` 与 `CH_OT_snap_show_original` 改为 `bl_options = {'REGISTER'}`（去掉 `'UNDO'`），反复对比后按一次 `Ctrl+Z` 依然直接撤回上一步建模操作。
  - **编辑模式无缝往返**：在 `EDIT` 模式点 `vX` 对比时，先 `update_from_editmode()` 并安全切到 `OBJECT` 模式；点回「当前（最新）」时自动切回 `EDIT` 模式继续调点。
  - **防空视口**：删除当前正在看的快照时自动恢复原对象；看着旧快照点「拍快照」拍完后自动切回「当前（最新）」。

### 测试
- 更新 `tools/test_object_snapshots_ux.py`（103 条断言）与 `tools/test_object_snapshots_fixes.py`（83 条断言）；`test_object_snapshots.py` (67) / `test_persistent_handlers.py` (22) / `test_hair_sets.py` (143) / `smoke_test.py` / `test_hot_reload.py` 全部通过；Blender 5.2 图标枚举 `BAD_ICONS: []`。

## [0.68.1] - 2026-12-12

### 交互重构：对象快照人机交互与窄侧边栏布局（`object_snapshots.py`）

- **解决窄 N 面板下版本号被截断成 `v0`、无法区分快照的问题**
  - 根因：原版在每一行快照水平硬塞 6 个控件（单选按钮、时间、备注、应用、备注图标、删除图标），在 Blender 默认 ~240px 侧边栏下全部被挤压截断；顶部「当前对象」分成两列也会把对象名截断。
  - 改进：
    - 顶部当前对象合并为单个全宽 `label`；
    - 快照列表按版本号**倒序显示**（最新在最上面），每一行仅保留**一个 100% 宽度按钮**，完整清晰显示编号与备注/时间（`v1 · 备注` / `v2 · 12-12 16:30`）；
    - 将「应用 / 备注 / 删除」统一下移到列表下方操作栏，针对当前选定快照操作，并修复旧版 `op.enabled = False` 对 `OperatorProperties` 无效的 Bug（改为独立子布局 `sub.enabled = False` 真正禁用损坏快照的应用按钮）。

- **一键秒拍 + 原地连点 Toggle 对比（不加快捷键）**
  - `CH_OT_snap_create` 去除强制弹窗，点击「拍快照」立即保存并自动选定新版本，保持原对象可见不打断建模；需要写备注时再点「备注」。
  - `CH_OT_snap_show` 增加 `toggle=True`：点未预览行立即预览该快照，**再点一次自己立即切回原对象**，鼠标留在原地连点即可快速对比；主操作栏同步提供「预览 vX / 切回原对象」按钮。

- **预览态醒目横幅与退出恢复防失踪**
  - 根因：旧版 `hide_all_snapshots()` 只隐藏快照而不恢复被预览隐藏的原对象，若用户预览时误点空白丢失选中，模型会从视口彻底消失。
  - 改进：只要场景中任意对象处于快照预览态，面板最顶部即显示醒目 `alert` 横幅与「退出预览并恢复原对象」按钮（`exit_all_previews()` 隐藏快照后按 `hair_sets` 规则恢复全部对应源对象并自动重选）；无预览态时不再常驻冗余按钮。

- **边界体验与文档同步**
  - 选中快照对象时提供「选中原对象」；源对象已删除的孤儿快照提供「恢复为独立对象」（连同曲线轮廓副本一起恢复并清理空集合）与「删除此孤儿快照」。
  - 当前对象无快照但关联的曲线/烘焙网格有快照时显示关联切换提示；底部新增严格只读的可折叠「全部快照对象」总览。
  - 同步更新 `docs/object-snapshots.md`。

### 测试
- 新增 `tools/test_object_snapshots_ux.py`（105 条断言）并更新 `tools/test_object_snapshots_fixes.py`（79 条断言）；`test_object_snapshots.py` (67) / `test_hair_sets.py` (143) / `smoke_test.py` / `test_hot_reload.py` 全部通过；Blender 5.2 全项目图标枚举与 `Panel.draw()` 只读性检查 0 异常。

## [0.68.0] - 2026-12-12

全项目 15 个模块系统性 Code Review 后集中修复 6 个批次（含全部 5 个 P0 与 20+ 项 P1/P2 缺陷），新增 6 个专项无头回归套件共 376 条断言。

### 修复

- **系统性 handler 持久化与热重载残留兜底**（`hair_sets.py` / `marks.py` / `tube2.py` / `reload.py`）
  - 根因：`on_depsgraph_update`、`on_load_post`、`_on_load_post`、`_depsgraph_update` 均未加 `@bpy.app.handlers.persistent`，用户执行 `File > Open/New` 后 Blender 会自动移除所有非 persistent handler，导致自动纳管、H 键捕获、UID 迁移、HC 轮廓防排除永久失效。
  - 修复：4 个核心 handler 全部补充 `@bpy.app.handlers.persistent`，`unregister()` 改用 `while ... remove()` 清空；`reload.py` 新增 `_sweep_stale_handlers()` 在热重载时按包前缀兜底清理异常残留 handler，并删除死常量 `_UNSAFE_CLASSES`。

- **烘焙崩溃、UID 冲突与顶点组丢失**（`marks.py`）
  - **P0 批量烘焙默认视图下崩溃**：默认「只看网格」模式将曲线 `hide_viewport=True`，`CH_OT_bake_all_curves` 直接调 `select_set(True)` 抛 `RuntimeError`。改为先校验视图层归属并在 `try/finally` 中临时打开 `hide_viewport`（失败还原）。
  - **P1 `Shift+D` 撞 UID 与按名覆写**：复制曲线会保留 `hc_uid`，原 `ensure_uid()` 不检重且 `_bake_marked` 先按名后按 UID 查找，导致覆写原曲线网格或用户同名普通网格。现 `ensure_uid()` 检测非快照对象重复并给副本重新分配 UID；`_bake_marked` 改为 UID 优先，按名兜底严格校验归属且跳过快照。
  - **P1 失败未恢复隐藏与静默关闭用户修改器**：`CANCELLED` 分支现已恢复 `src.hide_viewport = True`；删除前置修改器报错前把用户修改器 `show_viewport` 设为 `False` 的副作用。
  - **P1 顶点组置换与 Mirror Merge/退化面丢失**：`build_point_vertex_groups` 应用 `solve_by_index` 置换；`apply_vertex_groups` 优先按组名从求值网格迁移 deform 权重，Mirror Merge 或 Caps 清理后不再整批丢弃顶点组。
  - **P2 清理**：空网格早退释放 `me`；`c2t_modifier()` 退路排除 `Smooth by Angle`；关闭菜单绘制期同步写盘日志（`_DEBUG_MENU_LOG = False`）。

- **轮廓帧编辑器与轮廓操作**（`profile_frame.py` / `profiles.py` / `panel.py`）
  - **P0 幽灵模态与缺 `cancel()`**：外部调用 `_end()` 无法终止已注册的 modal handler 且切文件/删对象时 `_draw_frames()` 持续抛 `ReferenceError`。新增 `_closed` / `_op_stale()` 入口校验、实现 `cancel()`、`_draw_frames()` 防护失效 `StructRNA`、`unregister()` 先结束存活会话。
  - **P0 多 spline 同时删点（`X` 键）崩溃**：`splines.clear()` 使外层缓存的 `sps` 失效且未降序遍历，`_remap_marks_delete` 误判 `active_k == 0`。改为 `sorted(per_k.items(), reverse=True)` 逐轮重取 `_splines()` 且仅当 `k == 0` 重映射标记。
  - **P1/P2 交互与绘制**：G/S 数值输入补 `v == 'PRESS'` 与小键盘 `.`/`-`；拖点/G/S/标边均设 `dirty = True` 压撤销；`_dot()`/填充/框选绘制前显式 `bind()` 着色器；修复空轮廓、悬停次级 spline 误标主 spline、`_marquee_cur`、双击删点选区移位、`area` 判空与开放轮廓插点。
  - **P1/P2 轮廓与面板**：`instance_profile()` 清除新轮廓 `hc_uid`；无帧编辑器时实例化保持曲线为 active 避免 `exclude` 崩溃或面板变空，有编辑器时清空历史与交互态；`ensure_in_view_layer` 递归解除祖先 `exclude`；`set_curve_profile` 对齐 `Socket_3`/`Socket_27`；排除快照对象；`panel.py` 所有 `layout.operator()` 补判空。

- **对象快照与跨模块隔离**（`object_snapshots.py` / `hair_sets.py` / `mesh_tools.py`）
  - **P0 业务属性污染**：快照对象与轮廓副本复制后现统一剥离 `hc_uid` / `hc_baked_from` / `hc_type` / `hc_group_of` / `hc_obj_hidden` / `hc_profile` 等源属性（轮廓副本保留 `hc_marks`），并补齐 `hair_sets.py`、`mesh_tools.py`、`marks.py`、`profiles.py` 的 `is_snapshot` 隔离，避免烘焙覆盖或收纳挪走快照。
  - **P1 面板补回「应用快照」按钮与「隐藏全部快照」**：为快照行补齐 `curve_hair.snap_apply`（损坏时禁用）、过滤非 `CURVE`/`MESH` 对象、所有算子 `_op()` 判空。
  - **P1 `apply_snapshot` 完整恢复与安全拦截**：轮廓副本丢失直接拦停不写坏 C&T；`create_snapshot` 编辑态先 `update_from_editmode()`；应用时安全切 `OBJECT`、按「清旧组→换 data→对齐组名」保留顶点组权重、写回 `hc_marks`/变换/OBJECT 材质槽、清理孤儿 `target.data`；修改器复制改为通用 `bl_rna.properties` + `NODES` 完整开关与属性输入；修复 Bevel 曲线快照与精准 C&T 定位。
  - **P1 UID 查集合、版本递增与显隐对齐**：`snap_collection()` 按 `hc_snap_of` 查找解决中文长名 >63 字节截断建重复集合；版本号记录 `hc_snap_last_ver` 严格单调递增；`show_original()` 走 `hair_sets.sync_object_visibility()`，`apply_view_mode()` 自动隐藏预览快照。

- **集合、大纲、网格工具与初始化**（`hair_outliner.py` / `hair_sets.py` / `mesh_tools.py` / `hair_init.py`）
  - **P0 `exclude` 集合选对象崩溃**：`CH_OT_select_object` 先验 `view_layer.objects` 并拷贝选区遍历。
  - **P1 `hc_view_mode` 类型错误**：`EnumProperty` `get`/`set` 改为 `int` 索引与字符串 key 双向映射，并幂等挂载 Scene 属性。
  - **P1 过滤框与重命名**：大纲过滤框支持匹配对象名与分组名；`CH_OT_group_rename` 判重、先改名后改标并保持稳定 `hc_group_id` 不变；分组颜色统一走 `HS.group_color()`；自动平滑角度判 `is not None`。
  - **P1 网格着色与性能**：`mesh_tools.set_shade()` 编辑态临时切 `OBJECT` 并恢复，隐藏对象临时解除或直挂已有 `Smooth by Angle` 节点组，消除选区污染；纳入根集合未分组对象；全清多个匹配修改器；`shade_state()` 改短路遍历消除绘制卡顿。
  - **P1 `hair_sets` 与 `hair_init`**：修复点闭眼反向写 `hide_set(True)` 闭环与 `JUST_ADOPTED` 统一；`root_collection`/`profiles_collection` 严格校验标记绝不复用用户同名集合；清理失效指针防 ABA 复用并加 depsgraph 重入守卫；`create_initial_hair()` 先切 `OBJECT` 防跨类型多 EDIT、仅认 `GEOMETRY` 节点组并加异常回滚。

- **参考图与两段轮廓管型**（`reference.py` / `tube2.py`）
  - `reference.py`：路径先经 `bpy.path.abspath()` 支持 `//...` 相对路径；大小写兜底验 `os.path.isfile`；损坏/0×0 图拦截且 `front` 失败报错不留脏数据；横屏图按最长边换算身高缩放；`REF` 集合打 `hc_ref_root` 标记隔离并确保链入当前场景；补 `'UNDO'`、修面板矛盾提示、目录结果按 `(path, mtime)` 缓存、去 `_PROPS_READY` 实现真正幂等。
  - `tube2.py`：`_flush()` 改名源曲线保留子网格、外部轮廓双写 UID 关联；`_signature()` 完整采样全部控制点与 `P_SMOOTH`；烘焙复制 `matrix_world` 并安全取消选中；`edit_builtin` 失败清理临时对象与 `on_end`；默认半径缩放、空曲线清几何、缩点支持与 `unregister()` 注销 timer。

- **打包清理**（`tools/build.py`）
  - 排除 `*.blend1` 备份文件，不再将其打入发布 zip。

### 测试
- 新增 6 个专项回归测试套件，合计 376 条断言全部通过：
  `test_persistent_handlers.py` (22)、`test_marks_fixes.py` (45)、`test_frame_and_profiles_fixes.py` (61)、`test_object_snapshots_fixes.py` (78)、`test_sets_outliner_mesh_init_fixes.py` (94)、`test_ref_and_tube2_fixes.py` (76)。
- 全量回归（38 个套件）：除 3 个依赖本地外部 `.blend` fixture 套件外，35/35 全部通过；`smoke_test.py` 通过；全项目图标枚举与 AST 静态规则检查 0 异常。

## [0.67.3] - 2026-12-09

### 修复
- **点「初始化分组」时报错**（用户反馈）
  ```
  File reference.py, line 311, in draw
      sc[REF_DIR_KEY] = ''
  AttributeError: Writing to ID classes in this context is not allowed:
                  Scene, Scene data-block, error setting Scene.hc_ref_dir
  ```
  - 根因：Blender 的 `Panel.draw()` **禁止写 ID 数据块**（必须只读）。
    v0.66.3 为了修「身高输入框显示不出来」，在 `draw()` 里加了：
    ```python
    if sc.get(REF_DIR_KEY) is None:
        sc[REF_DIR_KEY] = ''      # ← 非法
    ```
    这段平时没人触发；但**任何面板重绘都会跑到它**，于是点「初始化分组」
    （会刷新所有面板）就炸了。
  - 修复：改用 **RNA 属性 + getter/setter**，`draw()` 完全只读：
    ```python
    setattr(Scene, 'hc_ref_height', FloatProperty(
        get=lambda self: 1.60 if self.get(KEY) is None else self.get(KEY),
        set=lambda self, v: self.__setitem__(KEY, float(v))))
    ```
    `sc.hc_ref_height` 走 RNA 时 getter 自动兜底，不需要在 draw 里补写。

### 排查
- AST 扫描了全部 15 个模块的 `draw()` 函数：**0 处**下标写入
  （修复前 reference.py 有 2 处）
- `depsgraph_update_post` / `load_post` handler 里有 6 处写入 —— 那些是合法的，
  Blender 只禁止在 `draw()` 里写

### 测试
- `test_reference.py` 增至 114 条，新增「draw 只读约束」6 条：
  RNA 属性可读、真实调 `draw()` 不抛异常、连续 5 次 draw 不崩
  （模拟被其它面板操作触发重绘）

## [0.67.2] - 2026-12-07

### 修复（第二轮 review 发现）
- **应用快照时轮廓定位依赖「源对象当前的修改器」**（严重）
  - 用 `MK.curve_profile(target)` 找原轮廓，但那个函数读的是修改器。
    两个场景会出错：
    - **A. 用户删掉了源对象的修改器** → 报「原对象没有轮廓，无法应用」，
      可快照里明明有完整的修改器和轮廓
    - **B. 用户把 C&T 换成了另一个轮廓 P2** → 应用快照时把 P2 的数据
      覆盖成了旧轮廓的内容（污染了新轮廓）
  - 修复：新增 `SNAP_ORIG_PROFILE_UID` 字段，创建快照时记录原轮廓的
    `hc_uid`。应用时按 uid 定位，找不到才回退到 `curve_profile()`。
    实测：删修改器后能正常应用并还原修改器；换轮廓后 P2 不再被污染。

- **`show_snapshot()` 接受轮廓副本**
  - 轮廓副本和快照共享 `SNAP_OF`，直接传进去会把轮廓显示出来、
    同时把真正的快照隐藏（API 层漏洞，UI 上点不到）
  - 修复：`is_profile_copy()` 的直接返回 False

- `_find_source` / `_find_by_uid` 逻辑重复，合并。

### 验证过的完整性（网格）
- 顶点组 + 权重：应用后 `spline1_1` 和权重 0.8 完整还原
- 细分修改器：`levels=2 / render_levels=3` 完整还原

### 测试
- `test_object_snapshots.py` 增至 67 条，新增「轮廓定位鲁棒性」10 条：
  快照记录原轮廓 uid、删修改器后能应用、换轮廓后不污染新轮廓、
  应用后 C&T 指回原轮廓、`show_snapshot` 拒绝轮廓副本

## [0.67.1] - 2026-12-07

### 修复（review v0.67.0 时发现）
- **应用快照后原对象的 C&T 指向了轮廓副本**（严重）
  - 现象：`apply_snapshot` 重建修改器时照搬了快照的设置，而快照的
    C&T 的 Profile Object 指向**轮廓副本**。结果原对象变成依赖快照集合，
    删快照就断。
  - 实测：应用前 `C&T → P`，应用后 `C&T → P__snap_v001`
  - 修复：新增 `_repoint_profile_refs()`，应用完把「指向快照轮廓副本」的
    几何节点对象输入改回原对象的轮廓。修后 `C&T → P` 保持不变。

- **`delete_snapshot` 清理空集合只在算子层做**
  - 从 Python 直接调 `delete_snapshot()` 会留下空的 `HC_snap_<uid>` 集合
  - 修复：函数内部自动调 `cleanup_empty_collection()`。
    注意要先存 uid —— 对象删掉后就取不到了。

- **死代码** `_remove_data_of()` 定义了但没被使用，删除。

### 文档
- 新增 `docs/object-snapshots.md`：完整设计文档（为什么重做、
  数据结构、三种对象的快照行为、操作流程、锁定机制、与其它功能的隔离、
  已知限制、与旧方案对比、11 条决策记录）

### 测试
- `test_object_snapshots.py` 增至 57 条，新增「应用后 C&T 不能指向
  轮廓副本」的回归断言

## [0.67.0] - 2026-12-07

### 重构：快照功能重做（基于真实对象）

旧方案把快照序列化到 Text 数据块里，问题：
- 看不见、摸不着，插件代码写错就可能丢数据
- 多个快照之间不好比较、不好签出

新方案：**快照就是真实对象**。

### 新增
- **对象快照**（新模块 `object_snapshots.py`，独立顶级面板「对象快照」）

  结构：
  ```
  HC 头发
  ├─ HC_hair_front / ...              现有分组
  ├─ HC 轮廓
  └─ HC 快照                          快照父集合
       └─ HC_snap_<uid>               每个源对象一个
            ├─ HC_snap_<uid>_v001     快照对象
            ├─ HC_snap_<uid>_v002
            └─ <轮廓名>__snap_v001    轮廓副本（仅发型曲线）
  ```

  三种对象的快照：
  | 类型 | 复制内容 | 轮廓 |
  |---|---|---|
  | 发型曲线 | data + 修改器 + 材质 + 自定义属性 | 复制轮廓，C&T 改指向副本 |
  | 烘焙网格 | data + 修改器 + 材质 + 顶点组 | 无 |
  | 轮廓曲线 | data + 修改器 + 材质 | 无 |

  操作：
  - **创建快照**：复制 → 放进 `HC_snap_<uid>` → 版本号单调递增 → 隐藏 + 不可选
  - **切换显示**：单选。点版本号只显示那一个，同时隐藏其它版本和原对象
  - **显示原对象**：隐藏所有快照，恢复原对象
  - **应用快照**：写回 data + 重建修改器；发型曲线用快照轮廓**覆盖原轮廓**
    （C&T 指针不动）。带确认框
  - **删除**：直接删（Ctrl+Z 可撤销），连带删轮廓副本

  快照对象完全锁定：`hide_viewport` + `hide_render` + `hide_select` +
  位置/旋转/缩放锁定。只能通过面板切换显示。

  完全排除在分组管理 / 视图模式 / 烘焙扫描之外。

### 关键技术验证
- **轮廓冻结有效**：复制轮廓 + 改 C&T 指向副本后，改原轮廓
  （放大 3 倍）源曲线宽度 0.02→0.06，快照保持 0.02
- **顶点组跟着 data 走**：`data.copy()` 自带顶点组，`ob.data = new_data`
  后顶点组和权重都在，不需要额外序列化
- **快照不存 `hc_uid`**：复制会继承源的 uid，必须删掉，否则两者冲突
- **`hide_viewport=True` 时求值跳过整个修改器栈** —— 测试里测快照几何
  要先临时打开

### 移除
- 删除旧 `snapshots.py`（1483 行）：Text 数据块存储、zlib+base64 序列化、
  float32 位表示、变动检测、单对象签出等全部移除
- `hair_outliner` 的「有变动」标记改为空集（不再有变动检测）

### 测试
- 新增 `tools/test_object_snapshots.py` 55 条：集合结构、快照对象属性、
  锁定状态、数据独立性、版本号递增（删中间版本不复用）、单选切换、
  轮廓副本冻结、应用回写、轮廓副本丢失检测、删除清理、视图模式隔离、
  边界（不能给快照拍快照）
- `test_panel_slim` 更新面板断言

## [0.66.5] - 2026-12-06

### 变更
- **身高参考条带宽度改成 4m**（从 0.1367 半宽 → 2.0 半宽）
  - 之前的 1cm 条带只有 27cm 宽，太窄，远看找不到位置
  - 现在横跨 4m，正好盖住参考图视野范围，一眼能看到头顶基准线

- **导入时参考图按身高自动缩放**（不再固定 scale = 1.0）
  - 公式：`scale = 身高 / display_size`，即「图片全高 = 指定身高」
  - 实测 verify：1.61 → scale 0.322（显示高度 1.61）；
    1.80 → scale 0.360（显示高度 1.80）
  - 三张图用同一个 scale，保证比例一致
  - 按用户要求**按图片全高算**，不做 alpha 内容边界分析
    （你的参考图内容只占 87.5% 高度，人物实际会比身高线略小，
    需要时手动微调即可）

### 说明
- 之前文档里写的「统一 scale = 1.0，不自动拟合」已作废，本次改为自动缩放
- 参考图位置仍是 ±2m，不受缩放影响（scale 只改大小不改位置）

## [0.66.4] - 2026-12-06

### 修复
- **撤销跨版本热重载的目录扫描兜底**（按用户反馈「没必要用比较脏的手段改代码」）
  - `_pkg_modules()` 恢复成只按 `MODULE_ORDER` 走，不再扫描包目录
  - 扫目录会让模块清单出现两套来源（常量 + 文件系统），长期是隐患
  - 跨版本热重载发现不了新增模块是设计上的必然，**直接重启 Blender**
  - 约定写进 `AGENTS.md`：新增模块必须同步加进 `reload.MODULE_ORDER`

## [0.66.3] - 2026-12-06

### 修复
- **身高输入框不显示**（用户反馈「没提供输入身高的地方」）
  - 根因 1：算子用 `fileselect_add(self)`，文件浏览器对话框**不渲染
    自定义 `draw()`** —— 身高属性根本没地方填。
    改成面板内直接输入（路径 + 身高存 Scene 属性）。
  - 根因 2：`setattr(Scene, key, prop)` 只挂 RNA 定义，**不给当前文件
    写值**，所以 `scene.get('hc_ref_height')` 首次是 `None`，
    `prop()` 画出的框是空的。
    修复：面板 `draw()` 里补默认值（`is None` 时写 1.60），
    另加 `_fill_scene_defaults()` 在数据就绪时批量补。
  - `register()` 阶段 `bpy.data.scenes` 是 `_RestrictData`，访问会崩 ——
    加了数据就绪守卫。

- **参考图改为「只从前面可见 + 只在正交显示」**（按用户要求）
  - `empty_image_side = 'FRONT'`（数据 > 侧 > 前）
  - `show_empty_image_orthographic = True`（数据 > 显示于 > 正交 ✓）
  - `show_empty_image_perspective = False`（数据 > 显示于 > 透视 ✗）
  - 三张图分别旋转 0°/90°/180° 朝向中心，`FRONT` 是各自局部正面，
    法线都指向 refcenter（已验算点积 +2.00）

### 已知限制（不做规避）
- 跨版本热重载**发现不了新增模块**：旧会话内存里的 `reload.py` 的
  `MODULE_ORDER` 不含新模块（如 `reference`），热重载后新模块依然
  不加载、面板不出现。这是设计上的必然，**请直接重启 Blender**。
  不采用「扫描包目录补全模块」之类的兜底 —— 那会让模块清单出现两套
  来源，长期是隐患。
- 约定：新增模块时必须同步加进 `reload.MODULE_ORDER`。

## [0.66.2] - 2026-12-06

### 修复
- **面板上没有身高输入框**（用户反馈）
  - 原因：算子里用的是 `context.window_manager.fileselect_add(self)`，
    它弹出的**文件浏览器对话框不渲染自定义 `draw()`**，
    所以身高属性根本没地方填。
  - 修复：改成在面板里直接输入，按钮只负责执行：
    ```
    参考图文件夹  [________________] [选择]
    身高参考
      身高 (m)   [1.60]
    [导入参考图]
    ```
    - 路径和身高存到 Scene 属性（`hc_ref_dir` / `hc_ref_height`），
      面板重绘、切文件、热重载都保留
    - 选目录用单独的 `ref_pick_dir` 算子（`fileselect_add` 只负责路径）
    - 面板实时检查三张图：缺 front 会红色告警；缺 side/back 只提示
    - 没选文件夹时「导入参考图」按钮置灰

- **参考图要「只从前面可见 + 只在正交显示」**（按用户要求）
  - `empty_image_side = 'FRONT'`（数据 > 侧 > 前）
  - `show_empty_image_orthographic = True`（数据 > 显示于 > 正交 ✓）
  - `show_empty_image_perspective = False`（数据 > 显示于 > 透视 ✗）
  - 三张图分别旋转 0°/90°/180° 朝向中心，`FRONT` 是各自局部正面，
    所以三张都面朝 refcenter（法线·指向原点 = +2.00，已验算）

### 测试
- `test_reference.py` 增至 102 条：三张图的 `empty_image_side` /
  正交/透视开关、Scene 输入属性存在、走 Scene 属性调算子、按输入身高
  生成平面、没选文件夹时拒绝执行

## [0.66.1] - 2026-12-06

### 变更
- **身高参考平面改成 1cm 高的顶部条带**（按用户要求）
  - 之前：从 `z=0` 一直拉到指定身高的整块平面，太抢视线、挡模型
  - 现在：只在**顶部**做一条 1cm 高的窄带，顶部正好落在指定身高
    ```
    1.61m 的条带： (±0.1367, 0, 1.60) → (±0.1367, 0, 1.61)
    1.80m 的条带： (±0.1367, 0, 1.79) → (±0.1367, 0, 1.80)
    ```
  - 仍是 4 顶点 / 1 个面，只标头顶位置，几乎不挡模型
  - 新增常量 `HEIGHT_BAND = 0.01`

### 测试
- `test_reference.py` 86 条：断言改为验证「条带底部 = h-0.01、顶部 = h、
  高度正好 1cm」，并额外验证 1.61 / 1.80 两种身高的实际顶点

## [0.66.0] - 2026-12-06

### 新增
- **参考图导入**（N 面板新增「参考图」子面板）

  结构完全对照用户工程 `SoraiSakiUnderWater.blend` 里的做法（逐项实测）：
  ```
  REF/三视图 集合
    refcenter   EMPTY / PLAIN_AXES，世界原点，不缩放不位移
    frontref    EMPTY / IMAGE，局部 (0, +2, 0)，rotX=90°
    backref     EMPTY / IMAGE，局部 (0, -2, 0)，rotX=90° + rotZ=180°
    sideref     EMPTY / IMAGE，局部 (-2, 0, 0)，rotX=90° + rotZ=90°
    1.64m       MESH 4 顶点平面：(±0.1367, 0, 0) → (±0.1367, 0, 1.64)
  ```
  - 三张图都父级到 `refcenter`，缩放/移动它就能整体调整
  - 图片中心对齐空物体原点（`empty_image_offset = (-0.5, -0.5)`）
  - 参考图和身高平面都 `hide_render = True`（不进渲染）

  按用户选择：
  - **选一个文件夹自动找** `front.png` / `side.png` / `back.png`
  - 三张图统一 `scale = 1.0`，不自动拟合身高
  - 重复导入**直接新建一套**（集合名带 `.001` 后缀，互不干扰）
  - 身高平面按用户输入命名：`1.64` → `「1.64m」`

### 按用户补充调整（同版本内）
- **`front.png` 必须有，`side.png` / `back.png` 可以没有**
  - 缺 front → 报错并说明「正视图是必须的」
  - 缺 side/back → **正常创建**，对应空物体照样建好（位置/朝向正确）
    但不挂图片，用户之后可以自己拖图进去
  - 导入完成的提示里会列出缺了哪些

### 测试
- 新增 `tools/test_reference.py` 85 条：
  找图逻辑、集合层级、5 个对象的类型/位置/旋转/scale、
  三张图到原点距离都是 2m（世界坐标）、身高平面 4 顶点坐标、
  重复导入生成独立集合、只有 front 时的降级行为、缺 front 报错、
  面板信息读取

## [0.65.3] - 2026-12-06

### 修复
- **曲线编辑模式下调整轮廓报错**
  ```
  RuntimeError: 错误: 视图层 'ViewLayer' 不包含对象 'BézierCircle'
  File profiles.py:237  context.view_layer.objects.active = prof
  ```
  - 用用户真实文件 `hibiki.blend` 复现，根因确认：
    **「HC 轮廓」集合被大纲里取消勾选（`exclude=True`）**。
    集合被排除后，里面的对象不属于 `view_layer.objects`，
    任何 `view_layer.objects.active = ob` 都会抛这个错。
  - 轮廓集合的设计是「集合可见、对象自身隐藏」，**不该被 exclude**。
    但用户完全可能手滑点掉那个复选框，代码必须能自愈。

  修复三处：
  1. 新增 `HS.unhide_profile_collection()`：找到轮廓集合的
     `layer_collection` 并解除 `exclude`（幂等）。
     注意 `LayerCollection` **没有 `parent` 属性**，不能往上爬 ——
     只处理找到的那一层。
  2. 新增 `PR.ensure_in_view_layer(ob)`：设 active 前确保对象可访问。
     先调 `unhide_profile_collection()`，再通用兜底解除它所在集合的排除。
     `CH_OT_edit_curve_profile` 在设 active 前调用它；
     万一仍失败就 `report(WARNING)` 后 `CANCELLED`，不再抛栈。
  3. `move_object_to_profiles()` 搬完自动调 `unhide_profile_collection()`；
     `on_load_post()` 也调一次 —— 打开文件就修好，不等用户点按钮。

### 测试
- 新增 `tools/test_profile_exclude.py` 18 条：故意把轮廓集合设为
  `exclude=True` → 验证此时设 active 确实抛错（复现用户现象）→
  `ensure_in_view_layer` 修复 → 能设 active（含曲线 EDIT 模式）→
  `unhide_profile_collection` 幂等 → `move_object_to_profiles` 自动修复
- 已注入缺陷（去掉修复逻辑）验证 6 条失败，精确复现

## [0.65.2] - 2026-12-06

### 修复
- **「分组着色」开关用户找不到**（用户反馈「我当时没有找到总开关」）
  - 原因：开关做成了工具条最右边一个**纯图标按钮**（`COLOR` 图标），
    夹在「新建分组 / 收进轮廓 / 烘焙」这三个图标按钮里，完全看不出
    是个开关。而且组行的色板用的也是 `COLOR` 图标，两者长得像，容易混淆。
  - 修复：
    - 移到「视图」区（和「全部隐藏 / 只看网格 / 只看曲线」同一组），
      带明确文字：`分组着色：开` / `分组着色：关`
    - 用勾选框图标（`CHECKBOX_HLT` / `CHECKBOX_DEHLT`）代替 `COLOR`，
      一眼能看出是开关
    - 开启时按钮高亮
  - `CH_OT_group_color` 补了 `bl_description`，说明「改完会自动开启
    分组着色并把实体模式切到物体」

### 测试
- `test_group_color.py` 增至 32 条，新增 UI 可见性 7 条：
  开关存在且只有一个、有文字（不是纯图标）、关闭时显示「关」+ 未勾选图标、
  开启时显示「开」+ 勾选图标 + 高亮

## [0.65.1] - 2026-12-06

### 修复
- **改分组颜色没效果**（用户反馈「热重载后切实体/物体着色，改分组颜色无效果」）
  - 原因：`set_group_color()` 里有个 `if color_tint_enabled(): apply_group_colors()`
    判断 —— 总开关没开时，改颜色只写进集合的自定义属性，**完全不刷到对象**。
    而 UI 上「改色板」和「点总开关」是两个独立入口，用户先改色就什么也看不到。
  - 修复：**改颜色自动开启着色**。`set_group_color()` 现在无条件把
    `hc_color_tint` 置 True、刷 `ob.color`、切 `shading.color_type='OBJECT'`。
    改色这个动作本身就表明用户想看到颜色，不该让他先点另一个按钮。

### 验证方法的一点教训
- 我原先用 `--background` + Workbench 离屏渲染验证「OBJECT 模式显示 ob.color」，
  结论不可靠：**headless 渲染固定用材质色/单色，不响应 `color_type='OBJECT'`**
  （实测 `MATERIAL`→(0.74,0.74,0.74)、`OBJECT`→(0.77,0.77,0.77)、
  `SINGLE` 才会用 `single_color`）。之前看到的「红绿蓝」其实是
  我给每个对象都设了同色材质造成的误判。
  OBJECT 模式的实际显示效果只能在真实 UI 里确认。

- 顺带确认：`space.shading` 与 `scene.display.shading` 是两套对象，
  但写 `space.shading` 会单向同步到 `scene.display.shading`；
  插件改的是 `space.shading`（UI 实际使用的那份）。

### 测试
- `test_group_color.py` 增至 25 条：新增「改色自动开启着色」
  （准备阶段只调 `set_group_color` 就能让对象上色 + 开关变 True）

## [0.65.0] - 2026-12-06

### 新增
- **分组着色：实体模式下按分组给曲线/网格上不同颜色**

  实测验证（离屏渲染）确认的技术路径：
  - 实体模式的颜色来源是全局 `shading.color_type`，默认 `MATERIAL`
  - 切到 `OBJECT` 后按每个对象的 `ob.color` 上色
  - **曲线、带倒角曲线、Curve to Tube 生成的管体、烘焙网格全部有效**
  - C&T 管体求值后没有 color attribute，但 `OBJECT` 模式按「绘制对象」
    取色，所以照样跟随源曲线的 `ob.color`

  实现（按用户选择）：
  - **组色板直接控制**：点组行的色板改颜色，开着着色时会立刻刷到对象上
  - **仅插件对象**：只改分组集合内的曲线/网格 + 根集合里带标记的
    （未分组的用默认色）；轮廓不参与；用户的其它对象一律不动
  - **关闭时只切模式**：把实体着色切回 `MATERIAL`，`ob.color` 的值保留，
    下次开启不用重刷
  - 工具条新增「分组着色」开关按钮（`COLOR` 图标，开启时高亮）

  新增 API：
  - `group_color(name)` / `set_group_color(name, rgb)`
  - `color_tint_enabled()` / `set_color_tint(on)`
  - `apply_group_colors()` — 把组色刷到对象 `ob.color`
  - `set_view_color_type(t)` — 切换所有 3D 视图的实体着色方式
  - `reset_group_colors()` — 还原开启前的原始颜色（调试用）

### 说明
- `ob.color` 只是视口显示色，不影响渲染和材质，可随时关掉
- 开启时会记住每个对象的原始 `ob.color`（`hc_orig_color`），便于还原

### 测试
- 新增 `tools/test_group_color.py` 24 条：默认关闭不改色、开启后按组上色、
  不同组颜色区分、开着时改色实时刷新、关闭后颜色值保留、
  重开恢复、未分组对象用默认色、轮廓不参与、用户对象不受影响、原色还原
- 另验证 `MATERIAL → OBJECT → MATERIAL` 的模式切换在真实 3D 视图里生效

## [0.64.0] - 2026-12-06

### 新增
- **初始化样条**（`curve_hair.create_initial_hair`，大纲工具条最左侧按钮）。
  一步创建可直接编辑的发型曲线，省掉「建曲线 → 加修改器 → 指定轮廓 →
  收纳」这四步手工操作。

  形状与参数取自用户工程 `hibiki.blend` 的实际用例（NurbsCurve 及其轮廓），
  逐项对齐：
  - **曲线**：CURVE / 3D / `resolution_u=12` / `render_resolution_u=0` /
    `use_path=True` / `twist_mode=MINIMUM`；一条 NURBS 样条 4 点、
    `order_u=4`、`use_endpoint_u=True`、不闭合
  - **曲线控制点**（与 hibiki 一致）：
    `(0, -0.156532, 1.544288)` → `(0, -0.229628, 1.507747)` →
    `(0, -0.221157, 1.437156)` → `(0, -0.179357, 1.394583)`
  - **轮廓**：4 点闭合 POLY，`dimensions=3D`，
    点 `(±0.019531, ±0.004730)` / `(±0.008042, -0.004730)`
  - **Curve to Tube**：Essentials 资产自动加载（文件里没有就现场加载，
    不需要用户预先装任何东西）。关键输入对齐：
    Profile Mode=Custom、Profile Input=Object、Profile Resolution=8、
    Shade Smooth、Resample、Resample Count=10、Caps、Caps Resolution=12、
    UV Map + 名称 'UVMap'、UV Parameter U=2/V=0、Consider Curve Radius

  按用户选择：
  - 曲线建到**根集合「HC 头发」**（不自动进分组，需要时手动收纳）
  - 轮廓**每次新建独立一份**进「HC 轮廓」（多条曲线改形状互不影响）
  - 命名 `hair_001` / `hair_002` …、`profile_001` / `profile_002` …
  - 创建后自动选中并进入编辑模式，可直接拖点

### 修复（实现过程中发现）
- **`Profile Mode` / `Profile Input` 是 `NodeSocketMenu`，存的是菜单索引整数**，
  不是字符串。写 `'Custom'` 会静默失效（读回 `None`）。
  实测菜单：`['Round','Custom']` → Custom=1；`['Object','Geometry']` → Object=0。
  hibiki.blend 里的实际值也正是 1 和 0。
- **视图模式现在也管根集合里未分组的插件对象**。之前 `apply_view_mode`
  只遍历分组集合，而初始化样条建在根集合 —— 「只看网格」时新曲线不会隐藏，
  语义不一致。`check_consistency()` 同步覆盖这些对象。

### 测试
- 新增 `tools/test_hair_init.py` 53 条：命名递增、集合归属、
  曲线/轮廓全部参数逐项比对 hibiki、C&T 全部关键输入、
  连续创建递增且轮廓独立、与烘焙流程兼容、与视图模式/自检兼容

## [0.63.0] - 2026-12-06

### 修复（系统性排查「重命名导致管理失效」）
排查了全项目所有用对象名做关联的地方，找到并修复了唯一一处**持久**关联：

- **`hc_baked_from` 存曲线名 → 改存持久 UID**（严重）
  - 网格靠这个标记记住「我是由哪条曲线烘出来的」。存名字意味着曲线一改名
    关联就断，实测两个后果：
    1. **收纳曲线时找不到它的烘焙网格**（`migrate: mesh=False`，
       网格留在外面的散落集合里）
    2. **再次烘焙不覆盖旧网格，而是新建一个**（`hair.orig_mesh` 和
       `hair.renamed_mesh` 并存，产生重复对象）
  - 修复：新增 `hc_uid`（对象上，改名不变、存盘保留）。
    `set_baked_source()` 双写 `hc_baked_from`(UID) + `hc_baked_from_name`(名字)。
    `baked_by()` 做匹配：UID 优先，名字兜底 —— 单向兼容旧文件。
  - 曲线改名后复用网格时同步改网格名（避免「曲线叫 a_renamed、
    网格还叫 a_mesh」的不一致）。

- **新增 `migrate_baked_from_names()`**：加载旧文件后把旧格式
  （`hc_baked_from` 存名字）升级成 UID，原名字挪到 `hc_baked_from_name`。
  挂在 `load_post` 上自动执行，幂等。

- `is_standalone_mesh` / `object_type` / 插件对象收集统一改为
  检查 `hc_baked_from` **和** `hc_baked_from_name` 任一存在。

### 排查结论（这些不是 bug，无需改）
| 位置 | 关联方式 | 改名影响 |
|---|---|---|
| `bevel_object` / C&T Profile Object | Blender 原生对象指针 | 无 |
| `curves_using_profile()` | 对象指针比较 | 无 |
| 操作符 `name` 参数（轮廓/分组选择） | UI 瞬时传参 | 下次重绘自动用新名 |
| 快照对象名 | 设计如此（用户要能看懂变动） | 视为"删旧+增新"，合理 |
| 分组 `hc_group_id` | 已经用 ID | 无 |
| `items.py` 旧三 tab 系统 | 名字索引 | 已无 UI 入口，且 sig 变化会重建索引 |
| `_known_object_ids` / `_last_hide_get` | v0.62.1 已改指针 | 无 |

### 测试
- 新增 `tools/test_rename_link.py` 26 条：烘焙写 UID、改名后
  `baked_by` 仍成立、改名后 `migrate` 能带走网格、改名后再烘焙
  覆盖不重复（含网格名同步）、两条曲线 UID 隔离互不干扰、
  旧格式升级 + 升级幂等 + 升级后改名仍匹配
- 已注入 v0.62.1 的实现验证会变红（11 条失败，精确复现两个 bug）
- `test_view_bake.py` 的来源断言改用 `baked_by`

## [0.62.1] - 2026-12-06

### 修复（review v0.62.0 新功能发现）
- **改个名字就会触发强制显示**（严重）
  - 原因：`_known_object_names` 用**对象名**做键。改名后旧名失效，
    对象被当成「新建的」→ `hide_viewport` 被强制改回 False、
    还打上 `JUST_ADOPTED` 标记。只看网格模式下给曲线改名，它会突然冒出来。
  - 修复：改用 `ob.as_pointer()` 做键（`_oid()`）。顺带解决
    「删除后同名重建被漏掉」的问题 —— 名字相同但指针不同，能正确识别。
  - `_last_hide_get`（H 捕获快照）也一并改为指针键，同样避免改名误判。

- **打开已有文件会把所有插件对象点亮**
  - 原因：`register()` 里的 `prime_known_objects()` 只在插件启用那一刻
    登记名单；`load_post` 换文件后名单没重建，场景里所有对象都不在名单里，
    被 `adopt_new_objects` 当成「新建的」全部强制显示，直接冲掉视图模式状态。
  - 修复：新增 `on_load_post()` 挂 `load_post`，打开/新建文件后重建名单
    并清空 `_last_hide_get`。

- **烘焙产生的网格没登记**：`c2t_bake_marked` 生成的网格会被下一次
  depsgraph 更新当成新对象（虽然结果碰巧无害，但会误打 `JUST_ADOPTED`）。
  烘焙尾部补 `HS._remember(src, target)` + `HS.prime_user_hide()`。

- **`register()` 阶段访问 `bpy.data` 崩溃**（回归，冒烟测试抓到）
  - 插件 `register()` 执行时 Blender 还在加载扩展，`bpy.data` 是
    `_RestrictData`，没有 `collections` / `objects` 属性。
    `prime_known_objects()` 直接访问导致 `AttributeError`，
    整个插件加载失败（`SMOKE FAIL: 启用扩展失败`）。
  - 修复：新增 `_data_ready()` 守卫；`prime_known_objects` /
    `adopt_new_objects` / `capture_user_hide` / `prime_user_hide`
    在数据未就绪时安全返回。

### 测试
- `test_adopt_new.py` 增至 35 条，新增 review 回归 8 条：
  改名不被当成新对象、删除后同名重建能被采纳、同名重建指针与旧对象不同、
  prime 后既有对象不会被当成新建、既有隐藏状态不被改动
- 已注入 v0.62.0 的实现（`_oid` 返回名字）验证会变红，4 条失败精确复现
- 冒烟测试拦截了 `_RestrictData` 崩溃

## [0.62.0] - 2026-12-06

### 新增
- **新建曲线对象自动纳管**。用户的两种常用操作产生的新曲线会自动
  进入管理并立刻可见：
  - 复制已有曲线对象（Shift+D / Ctrl+C+V）
  - 编辑模式下选一条 spline 按 P 分离

  实测（Blender 5.2）两种操作都会让新对象**继承**源对象的：
  所在集合（所以天然就在插件分组里）、`hc_type` / `hc_group_of`、
  修改器（含细分）。但也会继承 `hide_render=True` —— 结果就是
  「分离出来的曲线看不见」。

  新增 `adopt_new_objects()`（挂在 `depsgraph_update_post`）：
  - 检测新出现的插件对象（在插件集合里 + 带插件标记 + 不在已知名单）
  - 补全缺失的 `hc_type` / `hc_group_of`
  - **强制设为可见**（清 `hide_viewport` / `hide_render` / `hide_get` /
    `hc_obj_hidden`）
  - 打 `hc_just_adopted` 临时标记

- 为什么要「强制可见」而不是「按视图模式同步」：用户刚复制/分离出一条
  曲线就是想接着编辑它。如果当前是「只看网格」，按模式重算会立刻把它
  藏起来，用户会以为操作失败。显隐在下一次切视图模式 / 切组眼睛时
  按正常规则走（这两个操作会清掉临时标记）。

- `check_consistency()` 跳过带 `hc_just_adopted` 的对象 —— 它们在非匹配
  模式下可见是**预期行为**，不是状态错误。

- 新增 `prime_known_objects()`：插件自己创建/搬动对象后登记，
  避免被误判成「用户新建的」。`migrate_object` / `move_object_to_group`
  已接入 `_remember()`。

### 测试
- 新增 `tools/test_adopt_new.py` 27 条：
  复制曲线 → 继承分组/类型/细分、立即可见、带临时标记；
  分离 spline → 同上 + 只有 1 条 spline；
  切视图模式后临时标记清除并回归正常规则；
  用户对象不被误采纳；标记丢失时能补全；采纳幂等

## [0.61.0] - 2026-12-06

### 变更
- **细分也管曲线了**，0/1/2/3 档管谁由当前视图模式决定：
  - 只看网格 → 管受管**网格**的细分（含独立网格饰品）
  - 只看曲线 → 管受管**曲线**的细分
  - 全部隐藏 → 细分/着色整个区不显示

  实测曲线上的 SUBSURF 是有效的（带倒角曲线 432 顶点 → 1档 1704 →
  2档 6768 → 3档 26976，0 档回到 432 且修改器清空）。

- **曲线细分必须排在 Curve to Tube 之后**：`add_subdiv()` 统一追加到
  修改器栈末尾，否则细分的是原始曲线而不是生成的管体。

- **着色只在「只看网格」显示**：曲线没有面级平滑开关（只有样条
  `use_smooth`，语义是沿曲线的管体平滑，和网格的 per-face 平滑不是一回事），
  着色对曲线没有意义。`shade_available(mode)` 判定；
  `CH_OT_mesh_shade` 在非网格模式下直接 `CANCELLED`。

- 新增 `managed_curves()` / `subdiv_targets(mode)` / `shade_available(mode)`；
  `set_subdiv_uniform(levels, render_levels, mode)` 增加 mode 参数
- 面板标题随模式变化：`网格管理（N 个）` / `曲线管理（N 个）`
- 视图模式算子切换后调用 `_redraw_all()`，让细分/着色区立刻跟着换内容

### 测试
- `test_mesh_tools.py` 增至 66 条，新增「曲线细分 / 模式切换」21 条：
  按模式切换目标列表、着色可用性、曲线 0/1/2/3 档生效、
  曲线与网格细分互不影响、曲线细分在栈末尾、
  面板标题与按钮随模式变化、全隐藏时整个区不绘制

## [0.60.0] - 2026-12-06

### 变更
- **细分改成 0/1/2/3 四档**
  - `0` → 移除所有网格上的细分修改器（无细分可移除时不做任何事）
  - `1/2/3` → 设置对应层级；**缺细分的自动添加**，已有的更新层级
  - 去掉「添加细分」「移除细分」两个按钮 —— 0 档已经覆盖移除，
    >0 档覆盖添加，两个按钮是冗余的
  - 当前档位判定：所有网格层级一致且都有细分时点亮对应数字；
    全部无细分时点亮 0；混合状态则一个都不点亮
  - 新增 `set_subdiv_uniform(levels)`，返回
    `{'removed', 'created', 'updated'}`
  - 删除已无入口的 `CH_OT_mesh_subdiv_add` / `CH_OT_mesh_subdiv_remove`
    算子，以及 `add_subdiv_all` / `remove_subdiv_all` 两个死代码函数

- **面板顺序调整**：「轮廓 Shape」移到「发型集合」上面
  - `CH_PT_profile_tools`：`bl_order` 1 → **-2**
  - `CH_PT_sets`：`bl_order` -1 → **0**
  - 「版本快照」是 `CH_PT_sets` 的子面板（`bl_parent_id`），
    仍然跟着发型集合显示，不受影响

### 测试
- `test_mesh_tools.py` 45 条：细分段改为验证 0/1/2/3 四档
  （0 档移除、>0 档自动补齐缺失、混合状态点 2 档补 1 更新 1、
  各档位层级正确、按钮数量为 4）
- 面板绘制探针确认：4 个细分按钮文本为 0/1/2/3、
  无细分时 0 点亮、设为 2 档后只有 2 点亮、
  add/remove 按钮已消失、三个面板 order 正确

## [0.59.1] - 2026-12-06

### 修复
- **视图模式按钮点了没反应**（v0.59.0 引入，用户报「切换不起作用了」）
  - 原因：我删掉算子里的 `apply_view_mode()` 调用，改成「写 `scene[VIEW_MODE_KEY]`
    由属性 setter 去处理」。但**实测 Blender 5.2 的 ID 属性写入
    `scene['x'] = v` 不会触发 `bpy.props` 注册的 `set()`**（探针：setter 调用 0 次）。
  - 更糟的是我加的「值没变才执行」判断正好反了：`was != after` 成立时
    反而跳过 `apply_view_mode`，于是值更新了、显隐一个没动。
  - 修复：算子直接调 `HS.apply_view_mode(self.mode)`，不再依赖 setter。

### 测试（为什么之前没抓到）
- 之前所有测试都直接调 `apply_view_mode()`，**没有一条走过
  `bpy.ops.curve_hair.view_mode`** —— 算子路径完全没被覆盖。
- `test_view_bake.py` 增至 64 条，新增「真实算子路径」9 条：
  算子切 CURVE / HIDEALL / MESH 后显隐正确、模式被记录、
  重复点同一模式能复位个体开关、scene 存值与当前模式一致。
- 已注入 v0.59.0 的实现验证会变红，报错现象与线上一致
  （`mode=CURVE` 但 `curve_hide=True`）。

## [0.59.0] - 2026-12-06

### 变更
- **视图模式按钮改为【强制】语义**。点「只看网格 / 只看曲线 / 全部隐藏」
  就是把所有管理对象按类型一刀切，不再被个体开关拦住。

  具体做三件事：
  1. 清掉所有对象的**个体开关**：
     - `hc_obj_hidden`（大纲对象行眼睛）
     - `hide_get()`（用户按 H 的临时隐藏）
  2. **打开所有分组眼睛**（`hc_visible = True`）—— 组眼睛是另一把开关，
     不清掉它，隐藏组里的对象不会被强制显示
  3. 按 `mode_allows()` 逐个写显隐：
     - 只看网格 → 网格 + 独立网格（饰品）显示，曲线隐藏
     - 只看曲线 → 曲线 + 独立网格显示，烘焙网格隐藏
     - 全部隐藏 → 全都不显示

  这样点「只看网格」一定能得到「只剩网格」，不会出现
  「点了但某个对象还是看不见」。

- 新增 `mode_allows(ob, mode)`：纯类型判定（不看组/个体开关），
  是强制路径的判定依据
- 新增 `clear_individual_overrides(ob)`：清对象眼睛 + H 标记，
  并同步 `_last_hide_get` 快照（否则下一轮捕获会误判）

### 保持不变的（重要）
**组眼睛、收纳、resync 仍然尊重个体开关**，只有视图模式按钮是强制的：
- `set_group_visible()` → 走 `sync_object_visibility` / `desired_visible`，
  关掉再打开组眼睛，用户的 H 仍然生效
- `resync_all()` 同理
- 快照恢复走 `set_group_visible`，不受强制语义影响

### 修复
- 视图模式算子之前重复执行 `apply_view_mode` 一次（写 scene 属性已触发
  setter）—— 强制语义下代价更大，去掉重复；同时补了「值没变也要执行」
  的分支（用户手动改过显隐后点同一个按钮期望复位）

### 测试
- `test_view_bake.py` 增至 53 条：新增强制语义 15 条（三种模式下
  曲线/烘焙网格/独立网格的显隐、组眼睛被打开、个体开关被清、
  一致性自检为空、重复点击幂等、不碰非插件对象）
- `test_hair_sets.py` 143 条、`test_h_alt_h.py` 20 条，按新语义更新了
  「切组眼睛/resync 仍尊重 H」与「视图模式强制清 H」两组用例

## [0.58.1] - 2026-12-06

### 修复
- **面板绘制崩溃**：`AttributeError: 'NoneType' object has no attribute 'levels'`
  - 原因：`layout.operator(idname)` 在该 idname 对应的算子**未注册**时返回 `None`，
    而代码直接 `op.levels = lv` 赋值 → 整个面板绘制中断
  - 触发路径：热重载时新增模块 `mesh_tools` 在旧会话里从未 import 过，
    `_pkg_modules()` 只挑「已加载」的模块，于是它被整段跳过 ——
    新面板代码已经在调 `draw_mesh_tools`，但算子没注册上
  - 修复三处：
    1. 新增 `_op()` 安全包装：`operator()` 异常或返回 None 时统一兜底
    2. 所有 `op.xxx = ...` 赋值点加判空 —— 覆盖网格管理区、视图模式按钮、
       分组行（展开/眼睛/色板/收纳/删除）、对象行（选中/眼睛），
       任何算子缺失都只少画一个按钮，不再拖垮整个面板
    3. `reload._pkg_modules()` 改为按 `MODULE_ORDER` 返回**全部**模块，
       新增 `_ensure_loaded()` 把未加载的 import 进来 —— 热重载不再漏掉新模块

### 测试
- `test_mesh_tools.py` 增至 41 条，新增面板健壮性四条：
  算子全部缺失时 `draw_mesh_tools` / `draw_outliner` 都不抛异常、
  正常情况下按钮数量正确
- 已注入原 bug（撤掉判空）验证用例会变红，报错信息与线上一致

## [0.58.0] - 2026-12-06

### 新增
- **网格统一管理**（新模块 `mesh_tools.py`，大纲面板新增「网格管理」区）
  作用域是**插件管理的全部网格**（分组集合内的 MESH，含独立网格饰品），
  不依赖选中状态 —— 与「只看网格」「全部隐藏」一致。

  **细分修改器**
  - 层级按钮 1 / 2 / 3：把所有已有细分修改器设为该层级（无细分的跳过）
  - 「添加细分」：给缺细分的网格加上，已有的更新层级
  - 「移除细分」：带确认框，一键清掉所有管理网格的细分
  - 面板显示 `细分：N/总数`

  **着色**（三态）
  - 平滑：面全 `use_smooth=True`，移除自动平滑修改器
  - 平直：面全 `use_smooth=False`，移除自动平滑修改器
  - 自动：平滑 + 「按角度自动平滑」（角度可传），**Ignore Sharpness 保持
    False**，所以轮廓标记出的锐边继续生效
  - 面板显示哪个模式是当前状态（不一致时不点亮任何按钮）

### Blender 5.2 API 事实（本次实测记录）
- `mesh.use_auto_smooth` / `auto_smooth_angle` 已移除（4.1 起）
- 「按角度自动平滑」是一个几何节点修改器 `Smooth by Angle`：
  - 输入 identifier：`Input_0`(Mesh) / `Input_1`(Angle) / `Socket_1`(Ignore Sharpness)
  - **读值必须用字典下标**：`mod.properties.inputs['Input_1']['value']`
    —— `.value` 属性在此节点组上是 `AttributeError`（和 Curve to Tube 不同）
  - `object.shade_auto_smooth` 会一并把面设为平滑；重复调用不叠加修改器
  - `shade_smooth` / `shade_flat` 都会**移除**该修改器
- 图标 `SMOOTH` / `FLAT` 不是合法枚举名（`MOD_SMOOTH` / `MOD_LATTICE` 才是）

### 测试
- 新增 `tools/test_mesh_tools.py` 37 条：受管对象范围、细分的添加/移除/
  统一层级/跳过无细分、三种着色、角度写入、Ignore Sharpness 保持 False、
  锐边标记保留、重复自动平滑不叠加、切平滑/平直时移除修改器、
  细分与自动平滑共存、状态聚合
- 全量回归一致，冒烟 OK

## [0.57.1] - 2026-12-06

### 修复（review v0.57.0 新功能时发现，影响面比新功能更大）
- **「转为网格」在对象被插件隐藏时完全失效**（严重）
  - 现象：`hide_viewport=True` 时 `eval_to_mesh` 只能拿到原始曲线几何
    （实测 12 verts/11 polys → 4 verts/0 polys），算子报
    「求值结果只有线条、没有面」后中止。`hide_set()` 不影响求值，只有
    `hide_viewport` 会让 Blender 跳过整个修改器栈。
  - 而默认视图模式是「只看网格」，它正是用 `hide_viewport` 隐藏所有曲线
    —— 也就是说**默认状态下单条烘焙和批量烘焙全部失败**，这是 v0.57.0
    引入默认模式后暴露的既有问题。
  - 修复：烘焙前临时打开 `hide_viewport`，成功时不还原（烘焙的正常语义
    就是隐藏源曲线），失败时还原，避免留下错误状态。
- **烘焙会把源曲线永久标记成「用户不想显示」**
  - 原因：烘焙末尾用 `src.hide_set(True)` 隐藏源曲线，而
    `capture_user_hide` 把 `hide_get` 跃变当作「用户按了 H」，于是写入
    `hc_obj_hidden` —— 之后切到「只看曲线」想继续编辑，曲线还是隐藏的。
  - 修复：改用插件开关层 `hide_viewport`，不碰用户层。
  - 顺带把网格侧也统一走 `hide_viewport`，不再混用。
- **无倒角普通曲线进入烘焙目标**：烘出来只有线条没有面，必然报错中止。
  `_bake_targets` 增加 `_can_bake()` 筛选：只收有 Curve to Tube 修改器、
  或带倒角（`bevel_depth > 0` / `bevel_object`）的曲线。

### 测试
- `test_view_bake.py` 增至 37 条，新增 review 回归三条：
  隐藏状态下仍能烘出实体网格、烘焙不打「用户隐藏」标记、
  切回只看曲线后源曲线可显示、无倒角曲线被排除
- 已验证三条新用例能抓住原 bug（注入旧代码 → 变红）
- `test_bake_v28.py` 的原曲线隐藏断言改为检查 `hide_viewport`（21/21）

## [0.57.0] - 2026-12-06

### 变更
- **视图模式「全部」→「全部隐藏」**：一般不会让网格和曲线同时显示，
  第三档改为把插件管理的对象全部隐藏（HIDEALL），方便还原到干净场景
  - 默认模式改为 `MESH`（只看网格）
  - `DEFAULT_VIEW_MODE` 统一定义，不再到处写死字符串

### 新增
- **独立网格**（`is_standalone_mesh`）：收纳进来但没有源曲线的网格
  （后脑勺头发、发饰、饰品等）
  - 在「只看网格」和「只看曲线」两种模式下**都显示** —— 它们没有曲线形态
    可切换，切到只看曲线编辑发型时仍然要看得见
  - 判定：`ob.type == 'MESH'` 且无 `hc_baked_from` 标记
  - 底部统计显示独立网格数量
- **烘焙所有曲线**（`curve_hair.bake_all_curves`）：
  一键把插件管理分组内的所有发型曲线烘成网格，轮廓曲线不参与
  - 逐个复用现有「转为网格（按标记加边）」算子，**不另写烘焙逻辑** ——
    标记加边、顶点组、细分保留、覆盖旧网格等行为完全一致
  - 重复烘焙覆盖更新，不新增对象
  - 烘焙后按当前视图模式重新同步显隐（烘焙本身会隐藏源码曲线、点亮网格）
  - 大纲工具条新增按钮（`MOD_MESHDEFORM` 图标）

### 测试
- 新增 `tools/test_view_bake.py` 30 条：三种视图模式下的曲线/烘焙网格/
  独立网格显隐矩阵、一致性自检、批量烘焙（生成/覆盖/轮廓排除/来源标记）
- `test_hair_sets.py` 140 条、`test_h_alt_h.py` 18 条，全部适配新模式

## [0.56.1] - 2026-12-06

### 修复
- **分组折叠失效**：折叠箭头的图标能切换，但组内对象行始终展开
  - 原因：折叠状态写入时用**短名**（`hc_expand_前发`），
    `draw_outliner` 读取时却用集合**真名**（`hc_expand_HC_前发`），
    键永远对不上，`is_expanded()` 恒返回默认 `True`
  - 修复：读取端统一取短名（`g.get(GROUP_TAG) or short_name(g)`），
    与 `_draw_group_row`、`toggle_expanded`、重命名搬运、删除清理保持一致

### 测试
- `test_hair_sets.py` 增至 140 条，新增两组折叠用例：
  - 键一致性：短名键写入/读取、重命名时状态搬迁、删除时清理
  - **绘制级验证**：用记录型假 layout 直接跑 `draw_outliner`，
    断言展开时绘制对象行、折叠后不绘制但分组行仍在
- 已验证该绘制级用例能抓住原 bug（注入旧代码 → 变红，恢复 → 变绿）

## [0.56.0] - 2026-12-06

### 变更（按用户要求：以用户为准）
用户按 H 隐藏插件管理的对象时，这个意图应当被**并入插件开关**，
之后任何插件操作都不得把它变回来。

- 新增 `capture_user_hide()`（挂在 `depsgraph_update_post`）：
  观察用户层 `hide_get()` 的跃变，并入插件开关 `hc_obj_hidden`
  - `hide_get()` 变 True → `hc_obj_hidden = True`（用户不想看它）
  - `hide_get()` 变 False（Alt+H）→ 清掉 `hc_obj_hidden`
  - 首次见到对象时也按当前状态采纳，避免时序漏判、旧文件接不上
- `_set_visible()` 增加 `temp` 参数，明确区分两层：
  - 批量操作（组眼睛、视图模式、收纳同步）`temp=None` —— **不碰用户层**
  - 用户显式操作（大纲眼睛、Alt+H 捕获）`temp=want` —— 一并写 `hide_get`
- **去掉「插件显示时清掉 hide_get」的旧行为** —— 那会覆盖用户的 H，
  与「以用户为准」冲突
- `sync_object_visibility(explicit=False)` 默认为批量语义，不碰用户层；
  `set_object_hidden()` 走 `explicit=True`
- 插件自己改过 `hide_get` 时同步更新捕获快照，避免下一轮误判成用户操作

### 修复
- 捕获只对**插件管的**对象生效：分组集合内的对象 + 根集合里带插件标记
  的待收纳对象；用户的其它对象一律不碰
- H 捕获后同时同步插件开关层，否则 `desired_visible` 变了但视图层没变，
  一致性自检会报不一致

### 测试
- `tools/test_h_alt_h.py` 重写为 18 条（`--background` 可跑）：
  H 被捕获为开关、切遍视图模式/组眼睛/resync 都不冲掉 H、
  Alt+H 清开关、插件隐藏不被 Alt+H 复活、大纲眼睛与 H 同一开关、
  曲线同样适用、散落对象不被误捕获
- `test_hair_sets.py` 129 条

### 说明
H / Alt+H 的按键路径在 `--background` 下无法测（Blender 后台不加载 keymap），
因此实现不依赖拦截按键，而是观察状态变化 —— 这样既不用覆盖原生快捷键，
也能在后台测试。实测确认 `hide_viewport` 的读写不污染 `hide_get`。

## [0.55.1] - 2026-12-06

### 修复（H / Alt+H 交互）
实测 Blender 5.2 GUI 下两条算子的行为：
- `H` → `object.hide_view_set`，只写 `hide_get()`，不动 `hide_viewport`
- `Alt+H` → `object.hide_view_clear`，只清全场景 `hide_get()`，不动 `hide_viewport`

据此确立**所有权划分**：
- `hide_viewport` / `hide_render` 归插件所有（组眼睛、视图模式、收纳同步只写它）
- `hide_get()` 归用户所有（H / Alt+H 的地盘，插件隐藏时不写）

改动：
- `_set_visible(False)` 不再写 `hide_get=True` —— 之前把用户的「临时隐藏」
  标志位污染成「插件隐藏」，Alt+H 的语义失效，自检里全是噪声。
  只在 `_set_visible(True)` 时清 `hide_get`（否则用户按过 H 的对象点「显示」不出现）
- `check_consistency()` 改用 `plugin_visible()`（只比 `hide_viewport`/`hide_render`）——
  用户按 H 是合法操作，不该被算成插件状态错误
- 新增 `plugin_visible(ob)`：回答「插件设的开关是什么」，与 `is_hidden()`
  （回答「用户此刻看得见吗」）分工

### 修复（对象行眼睛语义）
- 对象行眼睛改为**持久开关**（存 `hc_obj_hidden`，参与 `desired_visible()`），
  不再是「一次性覆盖实际状态」。之前点一次眼睛，下次切组眼睛/视图模式就被冲掉，
  视图层和开关状态必然偏离
- 眼睛图标改为反映 `desired_visible()`：「只看网格」时组里曲线的眼睛是关的，
  和视口一致
- 用户按 H 临时隐藏时名字后追加 `(H)` 提示 —— 那是临时状态，不参与开关判定，
  Alt+H 可恢复
- `hc_obj_hidden` 随对象自定义属性进快照，恢复后开关状态保留

### 测试
- 新增 `tools/test_h_alt_h.py`（GUI 端到端 17 条，需真实 VIEW_3D 上下文）：
  H/Alt+H 不破坏插件开关、Alt+H 不能复活插件隐藏的对象、
  插件显示时能清掉残留临时隐藏、对象级开关跨视图模式保留
- `test_hair_sets.py` 扩到 126 条（一致性用例含 H 键语义、对象开关持久性）

## [0.55.0] - 2026-12-06

### 重构
- **显隐统一为单一真相**：新增 `desired_visible(ob)` —— 所有显隐写入都必须
  经它推导，不再各处各写一套判断
  - 规则：非轮廓 ∧ 所属分组可见 ∧ 视图模式允许该类型 ∧ 不在轮廓集合里
  - `sync_object_visibility()` 简化为「读 desired，写 _set_visible」
  - `apply_view_mode()` 改为对每个插件对象整场重算，不再按类型分别开关
    （类型标记变动时会残留上一轮隐藏状态）；删掉并行实现
    `set_visible_by_type` 的生产调用（保留为兼容工具）
  - `profiles_collection()` 不再偷偷隐藏对象（getter 有副作用很危险，
    改为显式 `hide_profiles()`）

### 修复
- 开分组眼睛会无视当前视图模式：只看网格时打开组眼睛，组里的曲线也被点亮。
  现在先落盘组状态，再按 `desired_visible` 逐个同步，两个开关不再互相覆盖。
  （快照恢复走同一条路径，也不会再把组显隐"污染"）
- 大纲对象行眼睛看不到 H 键临时隐藏：`hide_get()` 为 True 时图标仍画成
  「可见」，点一下变成再隐藏一次，点不动。现在统一用 `is_hidden()`
  判定（三种隐藏状态任一即算隐藏）
- `apply_view_mode` 轮廓兜底条件 `if not hide_get() or not hide_viewport`
  每次都对所有轮廓重复调用 `hide_set`，改为直接调 `hide_profiles()`

### 新增
- `is_hidden(ob)`：三种隐藏状态合一的有效可见性判定
- `check_consistency()`：自检插件管的每个对象实际显隐是否等于 `desired_visible()`，
  返回不一致清单（空 = 完全一致）。这是「视图层始终和开关状态一致」的可执行判据
- `resync_all()`：一键把手动搞乱/旧文件残留的显隐归位
- 测试新增 14 条一致性用例（含组眼睛×视图模式交叉、隐藏组不被点亮、
  轮廓恒隐、H 键隐性不一致检出、resync 修正）

## [0.54.0] - 2026-12-06

### 修复
- 新收纳进分组的曲线/网格没有跟随「分组显隐」和「只看网格 / 只看曲线」：
  收纳后对象保持原样可见，和当前分组/视图状态不一致
  - 新增 `sync_object_visibility()`：收纳时按【组眼睛 + 当前视图模式 +
    轮廓永远隐藏】三条规则立刻同步新对象
  - `migrate_object()`（曲线 / 网格 / 由曲线烘焙的网格三条分支）与
    `move_object_to_group()` 都会调用同步
  - `apply_view_mode()` 现在自己写 `scene['hc_view_mode']`，直接调用
    Python API 时 `current_view_mode()` 也能拿到正确模式（之前只有 UI
    按钮会写）
  - `_set_visible()` 隐藏方向也一并设置临时隐藏状态，两种隐藏状态保持
    一致，大纲图标不再出现「一个显示隐藏、一个显示可见」

## [0.23.1] - 2026-09-05

### 修复
- 发型面板只显示「网格」按钮、其余功能区消失：管型按钮使用了 5.2 不存在的
  图标名 `CURVE`（合法名 `CURVE_DATA`），绘制抛 TypeError 导致其后 UI 全部不渲染
- 冒烟测试新增**图标枚举校验**：静态扫描源码中所有 icon='X' 对照 5.2 合法枚举，
  此类问题以后在交付前即被拦截

## [0.23.0] - 2026-09-05

## [0.23.0] - 2026-09-05

### 新增（按用户确认的发型三种创建方式）
- 发型面板三个创建按钮：**网格**（原点→-Y 直发片）/ **管型**（NURBS 直线 +
  当前轮廓倒角，轮廓可随时经「轮廓」下拉更换，作用于全部选中管型）/
  **几何节点**（NURBS 直线 + 内置节点组修改器）
- **几何节点预设内置**：从本机 Stylized Hair Pro 抽取 `.SHP_main` 依赖闭包
  （84 节点组，压缩后 1.8MB）随插件分发（MIT 许可，附署名文件），
  不依赖 SHP 是否安装
- **转为网格**：管型/几何节点发型一键应用修改器变为纯网格发型
  （类型按数据运行时判定：MESH=网格、CURVE+倒角=管型、CURVE+GN=几何节点，
  无存储标记）
- **发型聚焦面板**（管型专属）：固定相机俯视 + 局部视图 + 曲线编辑模式，
  独立指针键，**可与轮廓聚焦面板同时打开**

## [0.22.0] - 2026-09-05

## [0.22.0] - 2026-09-05

### 新增（按用户确认的三面板架构）
- **顶部类型切换按钮**（UVPackMaster 风格）：轮廓曲线 / 发型 / 发型曲线
  三按钮切换下方面板内容
- **发型面板（M 类）**：管理头发网格对象（标记 `hc_hair`，根集合 HC_发型）；
  ＋新建默认直发片（原点→-Y 细分平面）；列表/选择/分组与轮廓面板同构
- **发型曲线面板（C 类）**：管理形状曲线（标记 `hc_haircurve`，根集合 HC_发型曲线）；
  ＋新建默认 NURBS 直线（原点→-Y，**活动样条线端点选项开启**，符合需求文档）；
  附「应用轮廓倒角」把轮廓面板当前轮廓设为选中曲线的倒角
- **通用机制重构（items.py）**：列表/整行选择（面板=场景选择）/分组
  （下拉+＋新增/指定/从分组移除/删除含确认与复选框记忆）/增删复制
  全部按类型参数化，三类对象共用同一套操作符与交互；轮廓面板行为不变
- 选择规则维持 v0.21.0：面板高亮 = 场景选择（与大纲一致）

## [0.21.0] - 2026-09-05

## [0.21.0] - 2026-09-05

### 变更（按用户澄清：面板选择状态 ≡ 大纲选择状态，与隐藏无关）
- 选择状态统一为**一条规则：面板高亮 = 场景选择**（即大纲的选择状态），
  对所有物体一视同仁，隐藏与否不参与判定
- 依据（GUI+后台双重探针实测）：Blender **无法保持隐藏物体的选择状态**——
  隐藏即弃选、对隐藏物体 select_set 无法生效；因此隐藏物体在大纲中同样
  不处于选中态，面板与之完全一致（隐藏行不再高亮＝它确实没被选中）
- 删除全部选择存储标记（hc_selected）与隐藏后备逻辑——此前数版高亮残留
  均源于用标记对抗上述物理限制；面板行点击直接驱动场景选择

## [0.20.2] - 2026-09-05

## [0.20.2] - 2026-09-05

### 修复
- 面板选择不跟随 3D 视图弃选（面板点曲线1 → 3D 选曲线2，两条都高亮）：
  判定函数误写为「标记或场景选择」，标记在 3D 弃选后残留高亮。修正为
  「可见物体**只看场景选择**，隐藏物体才看标记」——3D/大纲的选择与弃选
  现在都会即时反映到面板高亮

## [0.20.1] - 2026-09-05

## [0.20.1] - 2026-09-05

### 变更（按用户反馈：弃用定时器策略）
- 移除选择镜像定时器与 msgbus 尝试（选择变化两者均不可靠触发，已探针确认），
  改为**零轮询的事件无关设计**：
  - **可见轮廓：面板选中态 = 场景选择**（选择/取消双向同步，随视口重绘即时反映）
  - **隐藏轮廓：选中态 = 存储标记**（Blender 无法保持隐藏物体的选择状态）
  - 两类物体由统一判定函数合成；面板点击行会同时写标记并尽力同步场景选择

## [0.20.0] - 2026-09-05

## [0.20.0] - 2026-09-05

### 修复
- **隐藏物体在面板中不显示选中高亮**：实测确认隐藏物体（本地隐藏/全局隐藏/
  先选后隐藏）的场景选择状态一律无法保持（`select_get()` 恒 False），
  v0.19.0 的"高亮=场景选择"方案对隐藏物体天然失效。
  改为**存储式选择标记**（`hc_selected`）作为面板选择集：
  - 可见轮廓的选择标记经 msgbus 镜像场景选择（3D 视图选择↔面板高亮双向同步，
    行为与 v0.19.0 一致）
  - 隐藏轮廓的标记冻结保持（在面板中可正常选中/弃选/批量操作）
  - 面板点击行：写标记 + 可见物体尽力同步场景选择与活动物体

## [0.19.0] - 2026-09-05

## [0.19.0] - 2026-09-05

### 变更（按用户反馈：选择集与场景选择统一 + 批量分组操作）
- **选择集 = 场景中选中的轮廓**：列表高亮实时镜像 3D 视图/大纲的选择状态——
  在 3D 视图选轮廓，面板行立即高亮；面板行选择也直接驱动场景选择
  （hc_selected 自定义属性弃用）
- 3D 视图中活动物体为轮廓时，面板编辑目标自动跟随
- **指定分组 / 从分组移除改为批量操作**：作用于全部选中轮廓（不再是仅当前一条），
  完成后提示移动数量
- 新建轮廓后自动成为场景选中 + 活动物体

## [0.18.0] - 2026-09-05

## [0.18.0] - 2026-09-05

### 变更（按用户确认的整行按钮方案）
- 列表行改为**整行选择按钮**（复选框移除）：保留原生列表的滚动/搜索/排序外壳，
  行内容为插件操作符按钮——可读取点击修饰键
- 大纲式选择交互：**点击=单选**（清除其他选择，并把场景活动物体切换到该曲线）、
  **Ctrl+点击=从选择集中增/删**、**Shift+点击=从上次点击处范围选择**；
  选中行以按钮按下态高亮；选择集=聚焦轮廓面板的显示集
- 显示序列（分组过滤+排序）由 UIList 与选择操作符共用，保证 Shift 范围与所见一致；
  编辑目标（列表索引）随点击同步

## [0.17.0] - 2026-09-05

## [0.17.0] - 2026-09-05

### 变更（按用户反馈调整分组 UI/行为）
- 「＋新增分组」从下拉菜单移出，改为下拉右侧独立的 **＋ 按钮**
- 「指定分组」**始终可用**：点击弹出**已有分组列表**，选择即把当前轮廓移入
  该分组（不再依赖下拉当前项，无分组时菜单内提示）
- 「移除」改名**「从分组移除」**；移动分组不删除任何对象——**取消空分组自动清理**
- 删除「选中物体」按钮及对应操作符
- 新增**「删除分组」**：确认对话框 + 复选框「删除分组内所有物体」
  （默认关闭；勾选则连同组内轮廓一起删除；选择会被记忆，存于场景属性）

## [0.16.0] - 2026-09-05

## [0.16.0] - 2026-09-05

### 变更（按用户反馈细化分组）
- **分组 = HC_轮廓曲线 下的真实子集合**：轮廓的分组归属由其所在子集合决定，
  「指定分组」即把轮廓物体移动到对应子集合（「未分组」则移回根集合）
- 分组下拉改为自定义菜单：**全部 / 未分组 / 各分组**（当前项打勾）+
  **「＋ 新增分组」**（输入名称创建子集合并切换为当前分组）
- 「指定分组」在下拉选好目标分组后执行移动（不再手输分组名）
- 分组变空后**自动删除**对应子集合（删除轮廓/移出分组时）
- 「＋新建轮廓」直接进入当前分组；「复制」副本留在源分组
- 列表过滤与行内「分组」标记均由集合归属派生（hc_group 属性弃用）

## [0.15.0] - 2026-09-05

## [0.15.0] - 2026-09-05

### 新增（按用户反馈：参考 UVPackMaster 的分组交互，基于 v0.11.1 重做）
- 轮廓分组：面板顶部**「分组」下拉**切换（全部/未分组/各分组，自动收集），
  列表随下拉过滤，行内显示所属分组
- 三个操作按钮：**指定分组**（当前轮廓归入所选分组）、**从分组中移除**、
  **选中物体**（在场景中选中该分组全部轮廓）
- 分组数据存于轮廓对象的 `hc_group` 自定义属性（无插件依赖）

## [0.11.1 回退版] - 2026-09-03

## [0.11.1 回退版] - 2026-09-03

### 变更
- 按用户要求**整体回退到 v0.11.1**：分割相机面板（局部视图隔离、视角锁定）、
  形态键风格列表（＋/－/▼下拉、Shift/Ctrl 多选）、关闭恢复现场修复
- 随回退移除 v0.12.0–v0.14.1 的全部内容：POLY 默认轮廓、分组（过滤下拉/
  子集合树）、轮廓库独立场景、原生大纲复用
- 代码仍在 Git 历史中（v0.12.0–v0.14.1 标签），可随时按需摘取单个功能

## [0.14.1] - 2026-09-03

## [0.14.1] - 2026-09-03

### 修复
- 「＋新建轮廓 / 复制」后无任何可见反馈：轮廓创建在轮廓库场景中，
  主视图不可见。现在创建后**自动打开/刷新轮廓面板**（后台模式自动跳过）

## [0.14.0] - 2026-09-03

## [0.14.0] - 2026-09-03

### 变更（按用户反馈：复用原生大纲窗口）
- 轮廓库改为**独立场景「HC_轮廓库」**：轮廓集合、分组子集合、固定相机都在该场景中，
  与主场景完全隔离；主场景经跨场景引用使用轮廓（倒角已实测生效）
- 「打开轮廓面板」= 右栏上下两块：**上：相机俯视图（HC_轮廓库场景）**、
  **下：原生大纲（同场景）**——分组的拖拽归类、折叠展开、重命名、多选、删除
  全部复用大纲原生能力，自定义树/勾选/定时器全部移除
- 「当前轮廓」= 轮廓库场景中选中的轮廓（在大纲或相机视图中点选即切换，
  与主场景选择互不干扰）
- N 面板精简为：＋新建轮廓、＋新建分组、－删除当前轮廓、▼特殊操作、
  当前轮廓信息、聚焦/关闭按钮
- 移除旧过滤下拉、镜像列表、局部视图、区域旋转锁等全部历史方案代码

## [0.13.1] - 2026-09-03

## [0.13.1] - 2026-09-03

### 修复
- 树形面板排版：根层级轮廓行误缩进一级且缩进单位过宽（6 空格），
  导致列表内容整体偏右、与分组行不齐。改为根层级顶格、仅分组内内容
  缩进一级（4 空格）

## [0.13.0] - 2026-09-03

## [0.13.0] - 2026-09-03

### 变更（按用户反馈：分组 = 子集合 + 树形面板）
- 分组改为 **HC_轮廓曲线 集合下的真实子集合**（大纲可见、结构原生）
- 面板改为**集合树形结构**：分组行（折叠/展开、点击选中为操作目标、空分组带删除×）
  + 轮廓行（勾选图标 + 编辑目标高亮 + 引用计数）
- 顶部按钮：＋新建轮廓、＋新建分组、－删除当前轮廓、▼特殊操作
  （复制/勾选全部/清空勾选/闭合切换/应用倒角/创建测试路径）
- 「＋新建轮廓」进入选中分组（未选分组进根层级）；「复制」留在原分组
- 移除旧的过滤下拉与镜像列表（v0.12.0 方案被本方案取代）

## [0.12.0] - 2026-09-03

## [0.12.0] - 2026-09-03

### 新增
- 轮廓支持**分组**：面板顶部「分组」下拉过滤列表（全部/未分组/各分组），
  当前轮廓的分组在「分组」字段直接输入即可建组
- 新建轮廓默认 **POLY 4 点闭合**（可原生拖点/降级细分）

## [0.11.1] - 2026-09-03

# Changelog

本插件的全部重要变更都会记录在此文件。版本号遵循语义化版本（SemVer），
单一事实源为 `src/curve_hair/blender_manifest.toml` 的 `version` 字段。

## [Unreleased]

### 计划中
- C 类形状曲线：参考面绘制、自动管帧、分组管理
- M/C 绑定核心链路（实例 + Curve 修改器 + GN 内长度适配）

## [0.11.1] - 2026-09-03

### 修复
- 关闭轮廓面板后主视图叠加层变化：恢复现场时地面网格被错误地写成关闭，
  现还原为开启
- 关闭轮廓面板后主视图 View Locks 旋转被锁：区域合并可能保留面板侧空间，
  其旋转锁未清除。恢复现场时增加 `lock_rotation = False`

## [0.11.0] - 2026-09-03

### 新增
- 列表勾选支持**修饰键多选**（template_list 无原生 Shift 多选，5.2 参数已核实，
  采用事件级实现）：点击勾选图标=切换单条；**Shift+点击=从上次点击处范围勾选**；
  Ctrl+点击=切换单条。面板打开时勾选即时同步局部视图

## [0.10.1] - 2026-09-03

### 修复
- 面板只显示列表和 ＋/－、其余功能全部消失：下拉菜单按钮使用了 5.2 不存在的
  图标名 `DOWNARROW_THIN`（合法名为 `DOWNARROW_HLT`），绘制抛 TypeError 导致
  其后所有 UI 不渲染。已修正图标名

## [0.10.0] - 2026-09-03

### 变更（按用户反馈：改用形态键/顶点组风格面板）
- 轮廓管理改回**标准 template_list 列表 UI**：列表 + 右侧「＋ / － / ▼下拉」竖排按钮
  - ＋ 新建、－ 删除；下拉菜单：复制轮廓、勾选全部/清空勾选、闭合/开放、
    应用倒角到选中曲线、创建测试路径
- 列表行内每条轮廓带勾选图标（是否显示在轮廓编辑面板），行选中即编辑目标
- 数据镜像改存 Scene 的 CollectionProperty，由 depsgraph 事件同步
  （draw 内零写入），过期时通过一次性定时器补同步
- 移除「活动轮廓」指针属性：列表激活项即编辑目标（单一事实源）

## [0.9.2] - 2026-09-03

### 修复
- 相机视角首帧歪斜的真正根因：「相机跟随视图」开启时，**首帧绘制会把该区域
  的残留旧视角同步进相机**（摆正发生在绘制之前，被延迟同步覆盖）。
  修复：绑定相机后把区域视图状态（view_rotation/view_location）强制同步为
  相机状态，残留视角无处可来
- 相机对象保留旋转锁；位移不锁（面板平移需要驱动相机位移，
  锁位移会导致平移失效）——位移始终为俯视平面内平移，不会产生倾斜

## [0.9.1] - 2026-09-03

### 修复
- 相机"出生自带旋转"：根因是绑定顺序——先切相机透视、后摆位姿，而「相机跟随
  视图」开启时切入相机的瞬间会把该区域遗留的旧视角同步进相机。改为
  **先绑相机、再摆位姿**（俯视旋转 + 原点取景），位姿不再被污染
- 相机创建时即施加**对象级旋转锁**（`lock_rotation = (True,True,True)`），
  面板视角勾选 View Locks 锁定旋转；移除姿态守卫定时器

## [0.9.0] - 2026-09-03

### 新增
- 轮廓列表支持**多选**：行首 ●/○ 表示是否勾选进入面板视图，点击行=设为编辑
  目标并切换勾选；「全选/清空」快捷按钮
- 「聚焦轮廓面板」只显示**勾选的轮廓**（相机取景自动包住全部勾选轮廓）；
  当前编辑目标即使未勾选也会保底显示
- 勾选变化由 depsgraph 事件自动同步到面板视图（无需手动点聚焦）
- 新建/复制的轮廓自动勾选

## [0.8.2] - 2026-09-03

### 修复
- 相机取景基准错误：此前相机对准轮廓包围盒中心，与主视图（原点居中）视觉不一致。
  现在相机固定在**世界原点正上方**俯视（与 numpad7 顶视同基准），正交视野从
  原点出发包住轮廓；面板开启世界 X/Y 轴线显示便于对照（关闭时同步还原）

## [0.8.1] - 2026-09-03

### 变更
- 面板打开/聚焦时勾选相机视角的「View Locks > 锁定旋转」
  （`RegionView3D.lock_rotation = True`，5.2 中区域数据类型已由 Region3D 更名
  为 RegionView3D），关闭面板时取消勾选并还原透视

## [0.8.0] - 2026-09-02

### 变更（按用户反馈：固定相机方案替代定时器）
- 轮廓面板绑定**固定正交相机**（「HC_轮廓相机」，俯视、随轮廓自动取景）：
  相机视角由 Blender 原生禁止旋转，平移/缩放可用；开启「相机跟随视图」后
  平移/缩放直接驱动相机——**移除了视角约束定时器**
- 局部视图成员同步从定时器轮询改为 **depsgraph 更新事件**驱动（物体增删时同步，
  面板内只显示轮廓集合物体）
- 相机不参与渲染/主视图显示，关闭面板时解除相机透视并还原显示设置

## [0.7.3] - 2026-09-02

### 变更
- 视角约束收窄为**仅角度**：解除视点位置锁定，轮廓面板支持自由平移与缩放；
  仅当视角被旋转时由定时器弹回顶视正交
- 说明：Blender 视口旋转不产生任何 RNA 更新/事件（无官方"锁定视角"开关，
  插件按键映射也无法可靠抢占内建导航），定时器轮询是目前最稳的约束方式

## [0.7.2] - 2026-09-02

### 修复
- 重复点「聚焦轮廓面板」后面板显示所有物体：`view3d.localview()` 是切换语义，
  面板已在局部视图时再调用会把它切回关闭（对唯一成员再切换=退出隔离）。
  现在仅在局部视图未激活时进入，激活时跳过
- 自动化自测：测试会话自动打开面板（含复用路径二次调用）+ 主场景放一个方块，
  配合临时调试日志确认局部视图全程在线、隔离生效

## [0.7.1] - 2026-09-02

### 修复
- 打开面板报 `no attribute 'use_local_collection'`：5.2 的属性为
  `use_local_collections`（复数，且无配套的单集合赋值 API，此路不通）。
  隔离改回局部视图，但成员管理用 5.2 新 API
  `Object.local_view_set/get(space, state)` 直接同步——面板内只保留轮廓
  集合的物体（新建网格/测试路径约 0.25s 内自动移出），无需选择状态杂技

## [0.7.0] - 2026-09-02

### 变更（按用户反馈：按集合隔离视图）
- 轮廓面板隔离方案从「局部视图 + 驱逐定时器」改为 **原生局部集合（Local Collections）**：
  `space.use_local_collection = True` + `space.local_collection = HC_轮廓曲线`，
  面板视口**只显示轮廓集合内的物体**——新建网格、测试路径等天然不可见，
  不再需要物体驱逐逻辑
- 守护定时器简化为：顶视正交锁定（只留缩放）+ 集合过滤状态自愈
- 关闭面板恢复现场时同步关闭局部集合过滤；移除局部视图相关逻辑

## [0.6.3] - 2026-09-02

### 修复
- 新建物体会窜进轮廓面板：Blender 在局部视图激活时创建物体（创建测试路径、
  新建网格等）会把它一并加入局部视图。守护定时器新增驱逐逻辑——检测到
  非当前轮廓的物体在面板局部视图内时自动移出（保存/恢复主视图选择状态，
  仅物体模式下执行，约 0.25s 内清理）

## [0.6.2] - 2026-09-02

### 修复
- 关闭轮廓面板后叠加层/显示状态异常：关闭时场景仍停留在轮廓的编辑模式
  （主视口出现编辑模式叠加层），且区域合并后存活侧可能是被精简过显示的面板
  （地面网格/坐标轴关闭、侧栏收起）。现在关闭前先恢复现场：退编辑模式、
  清选择、退局部视图、还原叠加层与侧栏默认值，再执行合并

## [0.6.1] - 2026-09-02

### 修复
- 面板视图被定时器拧成前视图（轮廓呈一条线）：顶视旋转量写错——
  「从正上方往下看」对应单位四元数（相机轴与世界轴对齐），X+90° 是前视图。
  定时器此前每 0.25s 把正确的顶视覆盖为前视图

## [0.6.0] - 2026-09-02

### 新增（轮廓编辑面板行为强化，按用户反馈）
- **视角锁定**：面板打开期间由定时器（0.25s）维持顶视正交 + 视点固定，
  旋转/平移会被自动复位，仅缩放距离自由
- **局部视图自愈**：定时器检测到面板丢失局部视图（撤销等操作会破坏隔离，
  导致其他物体混入面板）时，自动用当前选中的轮廓重建隔离；
  「聚焦轮廓面板」也会彻底重建（清除误入的物体）
- 定时器随面板关闭、面板消失或插件注销自动停止

## [0.5.4] - 2026-09-02

### 修复
- 撤销（Ctrl+Z）后再点「聚焦轮廓面板」报 `cannot be selected because it is not
  in View Layer`：撤销会把轮廓对象从视图层移除（数据块仍在），而当前轮廓指针
  仍指向它。现在聚焦/打开前先校验，必要时自动把轮廓重新挂回「HC_轮廓曲线」
  集合；无法恢复时给出提示而非异常

## [0.5.3] - 2026-09-02

### 修复
- 点「复制」后整个面板消失：面板 draw() 里的列表镜像同步会写 Scene ID 属性，
  而 Blender 禁止在绘制上下文写 ID 数据（`Writing to ID classes in this context
  is not allowed`），轮廓集合一变化（复制/删除）绘制即抛异常、面板停止渲染。
  改为 draw() 严格只读：列表改为逐行按钮（点击选中、当前项高亮、带引用计数），
  新增 `curve_hair.profile_select` 操作符承担选中写入

## [0.5.2] - 2026-09-02

### 修复
- 关闭面板报 `keyword "cursor" unrecognized`：5.2 的 `screen.area_join` 属性已改为
  `source_xy` / `target_xy`（窗口坐标），改为显式指定「轮廓面板被吞、主视图存活」；
  合并前先退出面板的局部视图，保证两侧任意存活状态正常

## [0.5.1] - 2026-09-02

### 修复
- 打开/聚焦/关闭轮廓面板时报 `Screen has no attribute tag_redraw`：
  该方法只存在于 Area，三处全部改用 `area.tag_redraw()`（功能本身正常，仅结尾报错）
- N 面板每次重绘刷 `Property not found: BlendDataObjects` 警告：
  template_list 不能直接挂 `bpy.data.objects`，改为 CollectionProperty 名称镜像
  （`scene.hc_profiles`，签名比对按需重建），UIList 由此简化

## [0.5.0] - 2026-09-02

### 变更（方案再转向，采纳用户反馈）
- 轮廓编辑面板改为**在当前窗口内分割**：用 `screen.area_split` 从当前 3D 视图分出
  右侧约 32% 的面板（主视图保留 68%），不再弹出独立 OS 窗口
  （前两版的自绘 HUD 与独立窗口方案均按反馈废弃）
- **唯一标识复用**：面板指针存于 WindowManager；重复点击不开新分割，
  而是同一面板内切换到当前选中轮廓并重新聚焦（重建局部视图 + 顶视聚焦）
- 面板新增**关闭按钮**（X）：用 `screen.area_join` 合并回主视图
  （失败时提示可手动拖拽合并）；面板打开时按钮文字变为「聚焦轮廓面板」
- 修复：窗口初始化的 temp_override 误把 `edit_object` 混入对象级操作
  （`object.select_all poll failed`），改为分段 override（并入 0.4.1 未发布修复）

## [0.4.0] - 2026-09-02

### 变更
- 轮廓编辑窗口改为**小窗口**（约 440×480，置于屏幕右上角，不干扰主流程）：
  Blender 的 Window 尺寸 API 只读，Windows 下通过 ctypes Win32 `SetWindowPos` 缩放；
  其他平台优雅降级为普通窗口
- **唯一标识复用**：窗口指针存于 WindowManager 自定义属性；重复点击不再开新窗口，
  而是同一窗口内切换到当前选中的轮廓并重新聚焦（退出旧局部视图→重建隔离→顶视聚焦）
- 面板新增**关闭按钮**（X）；窗口打开时按钮文字变为「聚焦轮廓窗口」
- 编辑内容初始化加了逐步容错（修复 v0.3.0 中 curve.select_all 上下文不正确导致的报错）

## [0.3.0] - 2026-09-02

### 变更（方案转向）
- 轮廓编辑改为**原生窗口方案**：新按钮「打开轮廓编辑窗口」——新建 Blender 窗口，
  顶视图正交正对轮廓 XY 平面、局部视图隔离只显示该轮廓、直接进入曲线编辑模式并全选控制点
- 移除自绘 HUD 编辑器（profile_editor.py）：反馈手柄行为与 Blender 不一致
  （移动控制点手柄不跟随）、无法设置手柄类型、显示与实际轮廓不一致，且原生编辑器体验更好
- 原生编辑模式下手柄类型用 V 键菜单、对齐/镜像等全部为 Blender 原生能力，不再自研

## [0.2.0] - 2026-09-02

### 新增
- 编辑器支持贝塞尔手柄：手柄以细线+小圆点显示，可直接拖拽编辑；拖动手柄会把该点两侧手柄转为自由（FREE）类型；命中优先级为 手柄 > 控制点

### 修复
- **编辑器关闭不掉/残留屏幕**：modal 内还残留一处 `Curve.update()` 调用（5.2 无此方法），在「闭合/开放」按钮触发时抛异常杀死 modal 处理器，导致 GPU 绘制句柄泄漏、HUD 永久残留。已移除该调用，并且：
  - modal 与绘制全部加异常兜底：任何错误都安全回收绘制句柄再退出，绘制异常只打印一次不刷屏
  - 编辑对象被删除（引用失效）时自动安全退出
  - 插件注销时若编辑器仍开启，回收绘制句柄

## [0.1.1] - 2026-09-02

### 修复
- 打开轮廓编辑器即报 `AttributeError: no attribute '_spline'`：invoke 时未初始化 `_spline`，现已正确绑定活动轮廓的第一条样条线（移除多余的 `_get_spline`）

## [0.1.0] - 2026-09-02

### 新增
- 轮廓曲线管理：N 面板列表（新建/复制/删除/重命名），显示每条轮廓被引用次数
  - 轮廓曲线为 2D 贝塞尔曲线对象（XY 平面），带 `hc_profile` 自定义属性标记，收入「HC_轮廓曲线」集合
- 「应用到选中曲线的倒角」：一键把轮廓设为选中曲线对象的倒角轮廓（Object Bevel）
- 「创建测试路径」：一键生成 S 形测试路径并应用当前轮廓，方便验证编辑效果
- 2D 轮廓编辑器（视口内浮动 HUD 面板，modal + GPU 绘制）：
  - 左键拖控制点移动（贝塞尔 AUTO 手柄自动跟随）
  - 双击线段插入点、DEL 删除选中点（保底 2 点）
  - 滚轮缩放（以光标为中心）、中键平移、拖标题栏移动面板
  - 闭合/开放切换、X 轴镜像预览、适配视图、Esc/右键/「完成」退出
  - 编辑直接写回曲线数据，引用该轮廓的倒角实时更新；每次操作推入撤销栈

### 已知限制
- 编辑器暂不支持手动编辑贝塞尔手柄（AUTO 手柄自动计算）
- 双击插入点在贝塞尔线上以 AUTO 手柄方式插入
- 未做 Shift 多选、框选；每次仅编辑样条线列表中的第一条
- 无轮廓预设保存（后续版本）
