# Curve Hair Tools（曲线头发工具）

Blender 5.2 LTS 的动漫头发混合建模插件，扩展 id `curve_hair`。
源码 `src/curve_hair/`，打包产物 `dist/curve_hair-<version>.zip`，
装机目录 `%APPDATA%\Blender Foundation\Blender\5.2\extensions\user_default\curve_hair\`。

---

## 1. 项目需求

给动漫角色做头发，核心是**用曲线控制头发走向、用轮廓控制截面形状**，
并且这套工作流要能长期维护（集合管理、版本快照、参考图对位）。

### 硬性要求

| 需求 | 具体约束 |
|---|---|
| **插件产物必须禁用插件后仍可用** | 所有数据存在对象自定义属性和 Collection 上，不依赖插件运行。曲线、网格、材质都要能在纯 Blender 里继续编辑 |
| **不破坏用户已有数据** | 插件只认自己打标记的 Collection（`HC_` 前缀 + `hc_group` 标记）。绝不复用、改名、移动用户自己的集合 |
| **不覆盖 Blender 原生功能** | 往原生菜单加项时只追加，不替换（如 `Object > Convert > Mesh`） |
| **UI 参照成熟插件** | 界面形态学 HairMesh / UVPackMaster，不做粗糙自制 UI（自绘 HUD、自绘树形列表都被否过） |
| **少用定时器** | 不用 `bpy.app.timers` 做轮询，用 handler / 事件驱动 |

### 核心工作流

```
参考图对位（三视图 + 身高）
    ↓
轮廓曲线（截面形状，帧编辑器里拖点）
    ↓
发型曲线（NURBS 骨架，Curve to Tube 生成管体）
    ↓
轮廓点标记锐边/缝合边 → 转为网格（烘焙时自动加边）
    ↓
集合分组管理 + 显隐切换 + 版本快照
```

### 国内用户环境的特殊需求

- 界面全中文，术语贴近用户习惯（「收纳」「只看网格」「全部隐藏」）
- 不依赖联网、不依赖外部付费资产（用 Blender 自带 Essentials 里的 `Curve to Tube`）

---

## 2. 项目历史

从 0.1.0 到 0.66.4，共 157 次提交。下面按主题分组，不是流水账。

### 起步：三面板架构（0.1 – 0.23）

- 三类对象：轮廓曲线（C 类）/ 发型网格（M 类）/ 发型曲线
- 通用列表 + 选择 + 分组机制（`items.py`）
- 发型三种创建方式：网格 / 管型（倒角）/ 几何节点
- 内置从 Stylized Hair Pro 抽取的节点组预设（MIT 许可）
- **0.23.1**：图标名 `CURVE` 不存在导致面板空白 → 加入图标枚举静态校验

### 轮廓帧编辑器（0.24 – 0.26）

- 从 HairMesh 移植 `profile_editor` 思路：**不分割视口**，直接在 3D 视口画编辑帧
  （分割出的新面板收不到 modal 鼠标事件）
- 两段轮廓管型（`tube2.py`）：纯 Python 扫掠，可实时预览、可烘焙

### 标记加边 + 转网格（0.27 – 0.42）

这一阶段最曲折，坑最多：

- **0.27**：`转为网格（按标记加边）` 挂到原生 `Object > Convert` 下；改为
  **生成新网格对象**而非原地转换（命名 `<curve>_mesh`）
- **0.28**：缝合边顶点颜色覆盖锐边 → 拆成独立标记；自动平滑着色
- **0.29 – 0.33**：镜像修改器下的边标记全部错位。
  最终用距离矩阵几何证明映射是 **FORWARD**（`col i ↔ p i`），
  之前用的对称 3 点轮廓无法区分方向，导致误判成反向
- **0.34 – 0.39**：帧编辑器功能补齐（Shift+D 复制新 spline、右键加点、X 删小 spline、
  G/S 变换、热重载、实例化轮廓、多 spline 索引法求解）
- **0.41 – 0.42**：顶点组（`spline1_1` 命名）+ 细分保留为修改器不烘焙

### 集合管理（0.43 – 0.63）

- **Collection 就是分组**，不另存模型（用户在 Outliner 直接能看到、能拖拽）
- 单分组、不嵌套、轮廓统一一个集合永不显示
- 0.48 精简掉旧的三 tab 面板（只留轮廓 Shape 三个功能）
- **0.54 – 0.56**：显隐体系重构 → `desired_visible()` 单一真相
- **0.56**：用户按 H 的结果并入 `hc_obj_hidden`（以用户为准）
- **0.59**：视图模式改为强制语义（按类型一刀切 + 清个体开关）
- **0.63**：系统性修复「改名导致关联失效」→ `hc_uid`

### 版本快照（0.44 – 0.47）

- 快照存在 Text 数据块，git 风格：顺序编号 + 必填 commit message
- **float32 位表示**存储（`struct.pack('f')`），bit 级精确，比十进制文本小 59%
- **不存节点组**，只存修改器参数（617 节点的 C&T 节点组 = 237KB，
  只存参数 = 18.9KB）
- 变动检测与快照采集共用同一序列化函数，零误报

### 网格统一管理（0.58 – 0.61）

- 细分 0/1/2/3 四档（0 = 移除修改器）
- 着⾊三态：平滑 / 平直 / 按角度自动平滑
- **0.61**：细分支持曲线，作用对象随视图模式切换（只看网格 → 管网格）

### 最近（0.62 – 0.66）

- **0.62**：新建曲线对象自动纳管（复制 / 分离 spline）
- **0.64**：初始化样条（一键创建 NURBS + 轮廓 + C&T）
- **0.65**：分组着色（实体模式按分组上色）
- **0.66**：参考图导入（三视图 + 身高参考条带）

---

## 3. 当前功能模块

15 个 Python 模块，全部在 `src/curve_hair/`，共约 11000 行。

### 核心几何

| 模块 | 行数 | 职责 |
|---|---|---|
| `marks.py` | 1849 | 轮廓点标记 → 转网格时自动加锐边/缝合边。索引法（spline-major + ring-major）+ 距离矩阵求解轮廓点↔列映射 |
| `profile_frame.py` | 1397 | 轮廓帧编辑器，在当前 3D 视口就地 modal 运行 |
| `tube2.py` | 943 | 两段轮廓管型，纯 Python 扫掠 + 子网格实时预览 |
| `profiles.py` | 547 | 轮廓专属功能（帧编辑器入口、闭合切换、倒角应用、实例化） |

### 集合与显隐

| 模块 | 行数 | 职责 |
|---|---|---|
| `hair_sets.py` | 1478 | 分组集合、显隐单一真相 `desired_visible()`、迁移、H 捕获、新对象纳管、分组着色 |
| `hair_outliner.py` | 772 | 大纲界面（N 面板 + O 键弹窗），组行/对象行、视图模式、细分着色区 |
| `mesh_tools.py` | 448 | 细分修改器 + 着色统一管理（作用对象随视图模式切换） |

### 创建与参考

| 模块 | 行数 | 职责 |
|---|---|---|
| `hair_init.py` | 314 | 「初始化样条」：NURBS + 独立轮廓 + C&T 修改器一键创建 |
| `reference.py` | 417 | 参考图导入：REF/三视图集合、refcenter 父级、三张图、身高条带 |

### 版本控制

| 模块 | 行数 | 职责 |
|---|---|---|
| `object_snapshots.py` | ~1390 | 基于真实对象的版本快照：复制对象及轮廓副本进 `HC 快照/HC_snap_<uid>`、单选预览对比、完整还原（几何/顶点组/标记/修改器/变换） |

### 基础设施

| 模块 | 行数 | 职责 |
|---|---|---|
| `__init__.py` | 60 | 模块注册顺序 |
| `reload.py` | 202 | 热重载（见第 4 节约束） |
| `items.py` | 608 | 旧三 tab 系统的通用管理。**已无 UI 入口**，算子仍注册但没人调用 |
| `hair.py` | 455 | 发型（M 类）专属功能。**已无 UI 入口**，算子仍注册但没人调用 |
| `panel.py` | 77 | 「轮廓 Shape」面板（编辑 / 实例化 / 热重载） |

### N 面板结构（v0.70.0 起升级为角色通用工具）

```
角色工具（侧边栏分类）
├─ 轮廓 Shape          bl_order = -2   （编辑 / 实例化 / 热重载）
├─ 角色集合            bl_order = 0    （视图模式 / 工具条 / 头发细分着色 / 多层集合树 + 五角星累加 Solo + 选中指示 + HC_Root）
├─ 参考图              bl_order = 1    （文件夹 / 身高 / 导入）
└─ 对象快照            bl_order = 2    （统一单选列表 / 焦点自动归位 / 网格外部依赖前置拦截）
```

> **需求演进记录（v0.70.0）**：
> - 从「单层头发分组」扩展为「角色多层集合树」（`HC 角色` + `HC_Root` 空物体父级 + `body`/`head`/`cloth`/`item`/`骨骼`/`hair` 子树），大纲支持任意嵌套与累加五角星 Solo；
> - `mesh_tools`（细分/着色）与批量烘焙严格限定在 `hair` 集合子树内；
> - 网格快照显式拦截外部父级（仅允许无父级或 `HC_Root`）及外部修改器依赖，`ARMATURE` 暂不支持快照。

### 已知技术债

- `items.py`（608 行）和 `hair.py`（455 行）是 0.48 精简面板前的遗留，
  算子仍注册但没有任何 UI 调用点。可以在确认没有用户脚本依赖后删除。
- `mesh_tools.py` 里 `set_subdiv_levels()` 只处理已有细分（跳过没有的），
  和 `set_subdiv_uniform()` 功能重叠，后者是实际在用的。

### 测试

41 个套件，约 1900+ 条断言，全部 `--background --factory-startup` 可跑。
其中 3 个套件需要用户真实工程文件（`hair.back` / `D:/tmp/curve.blend` fixture），本机缺文件时失败属预期。

---

## 4. 开发约束

### 4.1 热重载（每次加功能都要考虑）

热重载只是开发期的便利手段，**不是产品功能**。跨版本热重载发现不了新增模块，
那种情况直接重启 Blender。

#### 必须做的三件事

**1. 新增模块必须同步加进 `reload.MODULE_ORDER`**

```python
# src/curve_hair/reload.py
MODULE_ORDER = (
    'items', 'profiles', ..., 'hair_init', 'reference', 'object_snapshots',
)
```

漏了会怎样：旧会话热重载时不 import、不注册 → 新面板代码调用了没注册的算子 →
`layout.operator()` 返回 `None` → 面板绘制抛 `AttributeError`，整个面板空白。

> **不要用「扫描包目录补全模块」之类的兜底。**
> 那会让模块清单出现两套来源（常量 + 文件系统），长期是隐患。

**2. `bpy.types.Scene` 上的属性要幂等挂载**

```python
if not hasattr(bpy.types.Scene, 'hc_xxx'):
    setattr(bpy.types.Scene, 'hc_xxx', bpy.props.FloatProperty(...))
```

热重载会重复执行 `register()`，重复 `setattr` 会覆盖 RNA 定义并丢掉已有值。
`PropertyGroup` 被 `CollectionProperty` 引用的情况更严重 ——
`unregister_class` 会让 Blender 直接崩（EXCEPTION_ACCESS_VIOLATION），
必须像 `HC_ItemMirror` 一样在热重载 `unregister(wheel_reload=True)` 中跳过。

**3. `register()` 阶段 `bpy.data` 不可用**

Blender 加载扩展时 `bpy.data` 是 `_RestrictData`，没有 `.objects` /
`.collections` / `.scenes`。任何在 `register()` 里访问场景数据的代码
都会抛 `AttributeError` 并让整个插件加载失败：

```
AttributeError: '_RestrictData' object has no attribute 'collections'
SMOKE FAIL: 启用扩展失败
```

```python
def _data_ready():
    try:
        _ = bpy.data.collections
        return True
    except Exception:
        return False
```

- 数据相关初始化放进 `load_post` handler（**必须加 `@bpy.app.handlers.persistent`**，否则 `File > Open/New` 会清除 handler），或做成「访问时惰性补」
- `Panel.draw()` **严格只读，禁止写 ID 数据块**（如 `sc[k] = default` 会抛 `AttributeError: Writing to ID classes in this context is not allowed`）。需要默认值兜底时，用 `bpy.props` 的 RNA `get`/`set` 在 getter 中返回默认值。

#### 热重载不能覆盖的情况

- `PropertyGroup` 类（已被 Scene 引用）
- `register()` 里的数据初始化（数据未就绪）
- 模块级常量的一次性副作用（`importlib.reload` 会重置但不更新外部引用）

### 4.2 对象关联：不要用名字做键

改名会让基于名字的关联全部断掉。持久关联必须用稳定 ID。

| 位置 | 错误做法 | 后果 | 正确做法 |
|---|---|---|---|
| `hc_baked_from` | 存曲线名 | 改名后收纳找不到网格、再烘焙产生重复网格 | 存 `hc_uid` + 名字双写兜底 |
| `_known_object_ids` | 存对象名 | 改名被当成新对象，强制显示并打标记 | `ob.as_pointer()` |
| `_last_hide_get` | 存对象名 | 改名误判 H 状态 | `ob.as_pointer()` |
| 分组 | — | 已用 `hc_group_id` | ✓ |

**安全的名字用法**：UI 操作符传参、快照的对象名（用户要能看懂哪些对象变了）、
一次性查找后立刻用完。

`as_pointer()` 改名稳定，但**存盘重开后会变**。跨文件关联必须用自定义属性存 UID。

### 4.3 Blender 5.2 API 坑清单

#### 几何节点修改器输入

```python
# Curve to Tube：用 .value 属性
mod.properties.inputs['Socket_3'].value = obj
# Smooth by Angle：必须用字典下标
mod.properties.inputs['Input_1']['value'] = 0.5236
```

**同一个 `GeometryNodesInterfaceInputs` 类型，不同节点组返回结构不同。**
判断方式：`list(mod.properties.inputs['Socket_N'].keys())` 看有没有 `'value'`。

已实测的 identifier 前缀：
- `Curve to Tube` → `Socket_0` / `Socket_4` / `Socket_26` ...
- `Smooth by Angle` → `Input_0` / `Input_1` / `Socket_1`

**`NodeSocketMenu` 存的是菜单索引整数，不是字符串**：

```python
mod.properties.inputs['Socket_4']['value'] = 'Custom'   # 错：静默失效，读回 None
mod.properties.inputs['Socket_4']['value'] = 1          # 对：['Round','Custom'] → 1
```

#### 隐藏状态有三层，各归各的

| 属性 | 谁写 | 说明 |
|---|---|---|
| `hide_viewport` | 插件 | 大纲「禁用」图标。**为 True 时求值跳过整个修改器栈** |
| `hide_set()` / `hide_get()` | 用户 | H 键 / Alt+H。插件隐藏时不要碰 |
| `hide_render` | 插件 | 渲染可见性 |

`hide_viewport=True` 时 `eval_to_mesh` 只拿到原始几何（实测 12 verts → 4 verts），
烘焙前必须临时打开。

#### 其它

- `mesh.use_auto_smooth` / `auto_smooth_angle` 已在 4.1 移除；
  自动平滑 = 几何节点修改器 `Smooth by Angle`
  （`shade_smooth` / `shade_flat` 都会移除它）
- `layout.operator()` 在算子未注册时返回 **`None`**，直接赋属性会崩面板。
  统一用 `_op()` 包装并判空
- `LayerCollection` **没有 `parent` 属性**，不能往上遍历
- 集合 `exclude=True` 后，里面的对象不属于 `view_layer.objects`，设 active 会抛错
- 图标要用合法枚举名：`SMOOTH`/`FLAT` 不存在（用 `MOD_SMOOTH`/`MOD_LATTICE`）
- `bpy_struct.__new__(PanelClass)` 会失败，测试面板绘制要用假 self 对象
- `--background` 的 Workbench 渲染**不响应 `color_type='OBJECT'`**
  （固定用材质色/单色），`ob.color` 的实体模式效果只能真实 UI 验证

### 4.4 ID 属性写入不触发属性 setter

```python
context.scene['my_key'] = value     # 只写数据，不触发 bpy.props 的 set()
context.scene.my_key = value        # 走 RNA，会触发 set()
```

依赖 setter 做副作用的代码，必须**显式调用**副作用函数，不能只写 key。

### 4.5 测试约定

- 全部测试必须 `--background --factory-startup` 跑（不开 GUI 窗口）
- 修 bug 时**先写能复现的测试**，再验证注入旧代码会变红
- UI 问题要单独断言可读性（按钮有文字、图标合法、不只靠颜色区分）
- 每轮改动跑全量：`for f in tools/test_*.py; do ... done`

### 4.6 交付流程

1. 改代码
2. 跑相关测试 + 全量回归 + `tools/smoke_test.py`
3. 更新 `CHANGELOG.md`（写清根因，不只写现象）
4. 升 `blender_manifest.toml` 的 version
5. `python tools/build.py`
6. 复制到装机目录
7. git commit

---

## 5. 用户偏好

- 决策拿不准先问（AskUserQuestion），别自己拍脑袋
- UI 参照成熟插件，讨厌粗糙自制 UI
- 少用定时器
- 不要拉 GUI 窗口测试（用 `--background`）
- 测试会话纯净启动（`--factory-startup`），不预建演示对象
- 改需求优先级时（比如「以用户为准」→「视图模式强制」）要显式记录变化
