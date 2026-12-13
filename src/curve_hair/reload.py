"""热重载支持：不重启 Blender 就加载新代码。

背景与坑（本项目实测）：
- 插件里的面板/算子类可以安全地「注销 → 重新定义 → 注册」。
- 但 PropertyGroup（本项目的 HC_ItemMirror）被 bpy.types.Scene 的
  CollectionProperty 引用着，一旦 unregister_class 就会让 Blender
  直接崩（EXCEPTION_ACCESS_VIOLATION）。所以热重载必须把它【跳过去】：
  既不注销、也不重新注册，Scene 上的属性保持原样。
  它的接口在热重载之间没有变化（只有一个空 PropertyGroup），跳过是安全的。
- 菜单追加项（marks.py 往原生「转换为」菜单里加的项）要在重载前摘掉，
  否则会重复叠加。
- 某个模块 unregister() 抛错时会留下旧 handler，reload 重新注册后变成
  双触发；_sweep_stale_handlers() 按模块前缀兜底清掉本包的残留。

用法：
  Blender Python 控制台执行
      import bl_ext.user_default.curve_hair as m; m.hot_reload()
  或在 3D 视图里按 F3 搜索「热重载插件」。
"""

import importlib
import sys

import bpy

PKG = __name__.rsplit('.', 1)[0] if '.' in __name__ else __name__

# 重新导入顺序（依赖在前）
MODULE_ORDER = (
    'items', 'profiles', 'profile_frame', 'tube2', 'marks', 'hair', 'panel',
    'hair_sets', 'hair_outliner', 'mesh_tools', 'hair_init', 'curve_tilt',
    'reference', 'object_snapshots',
)


def _pkg_modules():
    """本包下【应当】参与热重载的子模块（按 MODULE_ORDER）。

    v0.58.1：不再只挑"已加载"的模块 —— 新增模块（如 mesh_tools）在旧
    会话里从未被 import 过时会被整段跳过，结果新面板代码调用了没注册的
    算子（实测：layout.operator() 返回 None → 面板绘制崩）。
    现在按清单返回全部，缺失的会在 _reload_modules 里 import 进来。

    注意：这里只按 MODULE_ORDER 走。新增模块时必须同时把它加进
    MODULE_ORDER —— 否则旧会话热重载发现不了（那种情况请直接重启
    Blender，不要用扫目录之类的兜底手段，避免清单出现两套来源）。
    """
    return [f'{PKG}.{name}' for name in MODULE_ORDER]


def _ensure_loaded(full):
    """确保模块已 import；未加载则 import。返回模块或 None。"""
    mod = sys.modules.get(full)
    if mod is not None:
        return mod
    try:
        importlib.import_module(full)
        return sys.modules.get(full)
    except Exception:
        return None


def _unregister_all():
    """按反序注销各子模块，热重载时跳过被 Scene 引用的 PropertyGroup。"""
    log = []
    for full in reversed(_pkg_modules()):
        mod = sys.modules.get(full)
        if mod is None:
            continue        # 未加载 = 没有需要注销的东西
        fn = getattr(mod, 'unregister', None)
        if fn is None:
            continue
        short = full.rsplit('.', 1)[-1]
        try:
            # items.unregister 支持 wheel_reload=True：保留 HC_ItemMirror
            # 与 Scene 上的 CollectionProperty（否则 Blender 会崩）
            import inspect
            try:
                params = inspect.signature(fn).parameters
            except (TypeError, ValueError):
                params = {}
            if 'wheel_reload' in params:
                fn(wheel_reload=True)
            else:
                fn()
            log.append(f'  unregister {short} ok')
        except Exception as e:
            log.append(f'  unregister {short} FAILED: {e!r}')
    return log


_HANDLER_LISTS = ('depsgraph_update_post', 'load_post')


def _is_pkg_handler(fn):
    """判断 handler 是否属于本包（含子模块）。"""
    mod = getattr(fn, '__module__', '') or ''
    return mod == PKG or mod.startswith(PKG + '.')


def _sweep_stale_handlers():
    """兜底摘掉本包残留的 handler。

    热重载时若某个模块的 unregister() 抛错（或旧会话里的 handler 是
    另一份函数对象），importlib.reload() 后重新 register() 会把新 handler
    挂上去，而旧的那份仍留在 bpy.app.handlers 里 —— 每次 depsgraph 更新
    都会触发两次。这里按模块前缀统一扫掉，只动本包的，不碰第三方。
    返回被移除的 '列表名:函数名' 描述，便于日志排查。
    """
    removed = []
    for attr in _HANDLER_LISTS:
        coll = getattr(bpy.app.handlers, attr, None)
        if coll is None:
            continue
        stale = [fn for fn in coll if _is_pkg_handler(fn)]
        for fn in stale:
            while fn in coll:
                coll.remove(fn)
            removed.append(f'{attr}:{getattr(fn, "__name__", "?")}')
    return removed


def _reload_modules():
    """重新 import 各子模块（按依赖顺序）。"""
    log = []
    for full in _pkg_modules():
        mod = _ensure_loaded(full)
        if mod is None:
            log.append(f'  reload {full.rsplit(".",1)[-1]} MISSING')
            continue
        try:
            importlib.reload(mod)
            log.append(f'  reload {full.rsplit(".",1)[-1]} ok')
        except Exception as e:
            log.append(f'  reload {full.rsplit(".",1)[-1]} FAILED: {e!r}')
    return log


def _reregister_all():
    """按正序重新注册，跳过不安全的类。"""
    log = []
    for full in _pkg_modules():
        mod = _ensure_loaded(full)
        if mod is None:
            log.append(f'  register {full.rsplit(".",1)[-1]} MISSING')
            continue
        fn = getattr(mod, 'register', None)
        if fn is None:
            continue
        try:
            fn()
            log.append(f'  register {full.rsplit(".",1)[-1]} ok')
        except Exception as e:
            log.append(f'  register {full.rsplit(".",1)[-1]} FAILED: {e!r}')
    return log


class CH_OT_hot_reload(bpy.types.Operator):
    """重新加载插件代码（无需重启 Blender）"""
    bl_idname = "curve_hair.hot_reload"
    bl_label = "热重载插件"
    bl_description = ("重新加载 curve_hair 的全部模块并重新注册面板与算子。"
                      "改完代码后直接按这个，不用重启 Blender")
    bl_options = {'REGISTER'}

    def execute(self, context):
        ok, log = hot_reload(verbose=True)
        msg = '\n'.join(log)
        print('[curve_hair] 热重载\n' + msg)
        if ok:
            self.report({'INFO'}, "插件已热重载：面板/算子已是新代码")
        else:
            self.report({'ERROR'}, "热重载有问题，详见控制台")
        return {'FINISHED'}


def hot_reload(verbose=False):
    """执行一次热重载，返回 (是否全部成功, 日志行列表)。"""
    log = ['--- unregister ---']
    log += _unregister_all()

    # unregister() 抛错时会留下旧 handler；reload 后重新注册就变成双触发。
    # 这里按模块前缀兜底清一遍（只清本包的）。
    swept = _sweep_stale_handlers()
    if swept:
        log.append('  sweep stale handlers: ' + ', '.join(swept))

    # 丢掉可能残留的菜单追加项（marks 的 unregister 应已处理，这里兜底）
    try:
        mm = sys.modules.get(f'{PKG}.marks')
        old_hooks = getattr(mm, '_MENU_HOOKS', ()) if mm else ()
        for idname, fn in old_hooks:
            menu = getattr(bpy.types, idname, None)
            if menu is None or not hasattr(menu, 'remove'):
                continue
            try:
                if fn in list(menu._dyn_ui_initialize()):
                    menu.remove(fn)
            except Exception:
                pass
    except Exception:
        pass

    log.append('--- reload ---')
    log += _reload_modules()

    log.append('--- register ---')
    log += _reregister_all()

    ok = not any('FAILED' in line for line in log)
    if verbose:
        # 让旧的 UI 缓存失效
        try:
            for win in bpy.context.window_manager.windows:
                for area in win.screen.areas:
                    area.tag_redraw()
        except Exception:
            pass
    return ok, log


classes = (CH_OT_hot_reload,)


def register():
    for c in classes:
        try:
            bpy.utils.register_class(c)
        except Exception:
            pass


def unregister():
    for c in reversed(classes):
        try:
            bpy.utils.unregister_class(c)
        except Exception:
            pass
