# 开发约定（AGENTS.md）

本项目是 Blender 5.2 插件 `curve_hair`（曲线头发建模工具）。
以下是必须遵守的工程约定，全部来自实际踩坑。

---

## 热重载（P0 必须考虑）

每次加新功能都要自问：**热重载后能正常用吗？**

### 必须做的三件事

**1. 新增模块必须同步加进 `reload.MODULE_ORDER`**

```python
# src/curve_hair/reload.py
MODULE_ORDER = (
    'items', 'profiles', ..., 'hair_init', 'reference', 'snapshots',
)
```

漏了会怎样：旧会话（Blender 运行时改了代码）热重载时，模块清单里没有它 →
不 import、不注册 → 新面板代码调用了没注册的算子 →
`layout.operator()` 返回 `None` → 面板绘制抛
`AttributeError: 'NoneType' object has no attribute 'xxx'`，整个面板空白。

> **不要用「扫描包目录补全模块」之类的兜底。**
> 那会让模块清单出现两套来源（常量 + 文件系统），长期是隐患。
> 跨版本热重载发现不了新模块是设计上的必然 —— 直接重启 Blender。

**2. `bpy.types.Scene` 上的属性要幂等挂载**

```python
# 正确：先检查再挂
if not hasattr(bpy.types.Scene, 'hc_xxx'):
    setattr(bpy.types.Scene, 'hc_xxx', bpy.props.FloatProperty(...))
```

热重载会重复执行 `register()`。重复 `setattr` 会覆盖 RNA 定义并丢掉已有值。
`PropertyGroup` 被 `CollectionProperty` 引用的情况更严重 ——
`unregister_class` 会让 Blender 直接崩（EXCEPTION_ACCESS_VIOLATION），
必须像 `HC_ItemMirror` 一样跳过（见 `reload._UNSAFE_CLASSES`）。

**3. `register()` 阶段 `bpy.data` 不可用**

Blender 加载扩展时 `bpy.data` 是 `_RestrictData`，没有 `.objects` /
`.collections` / `.scenes` 属性。任何在 `register()` 里访问场景数据的代码
都会抛 `AttributeError` 并让整个插件加载失败：

```
AttributeError: '_RestrictData' object has no attribute 'collections'
Exception in module register()
SMOKE FAIL: 启用扩展失败
```

处理方式：

```python
def _data_ready():
    try:
        _ = bpy.data.collections
        return True
    except Exception:
        return False
```

- 数据相关初始化放进 `load_post` handler，或做成「访问时惰性补」。
- 给 `bpy.data` 属性补默认值时尤其注意：`setattr(Scene, key, prop)`
  只挂 RNA 定义，**不会给当前文件写值**，`scene.get(key)` 首次是 `None`。
  需要在 `draw()` 里兜底（`if sc.get(k) is None: sc[k] = default`）。

### 热重载不能覆盖的情况

- `PropertyGroup` 类（已被 Scene 引用）
- 在 `register()` 里做的数据初始化（数据未就绪）
- 模块级常量的一次性副作用（`importlib.reload` 会重置但外部引用不会更新）

### 已验证的性质

- 面板 / 算子类可以安全「注销 → 重新定义 → 注册」
- `marks` 往原生菜单追加的项要在重载前摘掉，否则重复叠加
- 热重载后 `sys.modules` 里的模块名不变，`getattr(bpy.ops.curve_hair, x)`
  会反映新注册状态

---

## 对象关联：不要用名字做键

改名会让基于名字的关联全部断掉。所有「A 记住 B」的持久关联必须用稳定 ID。

**已踩过的坑**：

| 位置 | 错误做法 | 后果 | 正确做法 |
|---|---|---|---|
| `hc_baked_from` | 存曲线名 | 曲线改名后：收纳找不到网格、再烘焙产生重复网格 | 存 `hc_uid`（对象属性）+ 名字双写兜底 |
| `_known_object_ids` | 存对象名 | 改名被当成新对象，强制显示并打标记 | `ob.as_pointer()` |
| `_last_hide_get` | 存对象名 | 改名误判 H 状态 | `ob.as_pointer()` |
| 分组 | — | 已用 `hc_group_id` | ✓ |

**安全的名字用法**（这些没问题）：
- UI 操作符传参（点了就执行，下次重绘自动用新名）
- 快照的对象名（用户要能看懂「哪些对象变了」，改名视为删旧+增新，合理）
- 一次性查找（`bpy.data.objects.get(name)` 后立刻用完）

**注意**：`as_pointer()` 改名稳定，但**存盘重开后会变**（内存地址）。
需要跨文件的持久关联必须用自定义属性存 UID。

---

## Blender 5.2 API 坑清单

实测过的、容易踩的行为差异。

### 几何节点修改器输入

```python
# Curve to Tube 等：用 .value 属性
mod.properties.inputs['Socket_3'].value = obj

# Smooth by Angle：必须用字典下标
mod.properties.inputs['Input_1']['value'] = 0.5236
```

**同一个 `GeometryNodesInterfaceInputs` 类型，不同节点组返回结构不同**。
判断方式：`list(mod.properties.inputs['Socket_N'].keys())` 看有没有 `'value'`。

已实测的 identifier 前缀差异：
- `Curve to Tube` → `Socket_0` / `Socket_4` / `Socket_26` ...
- `Smooth by Angle` → `Input_0` / `Input_1` / `Socket_1`

所以不能假设「都是 Socket_N」。升级 Blender 后官方资产可能改编号，
用显示名做兜底查找（见 `marks._find_socket_key`）。

**`NodeSocketMenu` 类型存的是菜单索引整数，不是字符串**：

```python
# 错：静默失效，读回 None
mod.properties.inputs['Socket_4']['value'] = 'Custom'
# 对：查菜单项顺序取索引
mod.properties.inputs['Socket_4']['value'] = 1   # ['Round','Custom'] → Custom=1
```

### 隐藏状态有三层，各归各的

| 属性 | 谁写 | 说明 |
|---|---|---|
| `hide_viewport` | 插件 | 大纲「禁用」图标。**为 True 时求值会跳过整个修改器栈** |
| `hide_set()` / `hide_get()` | 用户 | H 键 / Alt+H。插件隐藏时**不要碰** |
| `hide_render` | 插件 | 渲染可见性 |

**关键**：`hide_viewport=True` 时 `eval_to_mesh` 只拿到原始几何，
修改器完全不生效（实测 12 verts → 4 verts）。烘焙前必须临时打开。

### 其它

- `mesh.use_auto_smooth` / `auto_smooth_angle` 已在 4.1 移除；
  自动平滑 = 几何节点修改器 `Smooth by Angle`
  （`shade_smooth` / `shade_flat` 都会移除它）
- `layout.operator()` 在算子未注册时返回 **`None`**，直接赋属性会崩面板。
  统一用 `_op()` 包装并判空
- `LayerCollection` **没有 `parent` 属性**，不能往上遍历
- 集合被 `exclude=True` 后，里面的对象不属于 `view_layer.objects`，
  设 active 会抛「视图层不包含对象」
- 图标要用合法枚举名：`SMOOTH`/`FLAT` 不存在（用 `MOD_SMOOTH`/`MOD_LATTICE`）；
  写代码前先查 `UILayout.bl_rna.functions['operator'].parameters['icon'].enum_items`
- `bpy_struct.__new__(PanelClass)` 会失败（`expected a single argument`），
  测试面板绘制要用假 self 对象

---

## 测试约定

- 全部测试必须能 `--background --factory-startup` 跑（不开 GUI 窗口）
- 每轮改动跑全量：`for f in tools/test_*.py; do ...`
- 三个套件需要用户真实工程文件（`hair.back` fixture），本机缺文件时
  会失败，属预期
- 修 bug 时要**先写能复现的测试**，再验证注入旧代码会变红
- UI 相关问题要单独断言「可读性」（按钮有文字、图标合法、不只靠颜色区分）

---

## 交付流程

1. 改代码
2. 跑相关测试 + 全量回归 + `tools/smoke_test.py`
3. 更新 `CHANGELOG.md`（写清根因，不只写现象）
4. 升 `blender_manifest.toml` 的 version
5. `python tools/build.py`
6. 复制到 `%APPDATA%\Blender Foundation\Blender\5.2\extensions\user_default\curve_hair\`
7. git commit

---

## 用户偏好

- 决策拿不准先问（AskUserQuestion），别自己拍脑袋
- UI 参照成熟插件，讨厌粗糙自制 UI
- 少用定时器（`bpy.app.timers`）
- 插件产物必须禁用插件后仍可用
- 不要拉 GUI 窗口测试（用 `--background`）
- 测试会话纯净启动（`--factory-startup`），不预建演示对象
