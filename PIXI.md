# Pixi 环境

## 使用

```bash
cd /home/pyw/code/yw2030/Open-3D-Surround-View
pixi install --locked
pixi run setup
pixi shell
```

Python 3.10、NumPy 1.26、OpenCV 4.11，保留上游要求的 PyOpenGL 3.1.7、GLFW 2.7.0 和 PyGLM 2.7.1。OpenCV 限制在 4.12 之前，以满足项目的 NumPy <2 要求。

Blender 使用 Dockerfile 指定的官方 3.6.5 Linux x64 包，安装脚本核对官方 SHA256。Xvfb 使用与本机匹配的 Ubuntu 22.04 amd64 包，并核对系统 APT 元数据中的 SHA256。两者均解压到 `.pixi/tools/`，不修改系统安装。

`pixi.lock` 固定 Python/Conda 依赖；两个安装脚本固定外部工具的 URL 与 SHA256。`.pixi/` 已加入忽略规则。重新创建环境后，需运行 `pixi run setup` 恢复外部工具。

本机已有所需的 X11、Mesa、xkbcomp 等系统库；Xvfb 安装脚本针对 Ubuntu 22.04 amd64，不应视为其他系统的通用安装器。

## 运行任务

```bash
# 自带样例：会把样例标定参数写入 data/calibration，请勿用于覆盖自己的标定数据
pixi run demo

# 在 demo 或实际标定/拼接流程完成后，导出资源并渲染 OpenGL 预览
pixi run render-opengl

# 查看完整流水线参数；任务自动使用虚拟显示
pixi run pipeline --help

# Blender（真实 bpy 运行时）
pixi run blender --version
pixi run headless blender -b scenes/svm_v1.blend -P pipeline/synthetic_capture/capture_extrinsic.py
```

`fake-bpy-module-3.6` 仅用于编辑器补全；Blender 脚本通过真实 Blender 运行，不能用普通 Python 替代。

无显示器任务自动启动临时 Xvfb，命令退出后清理。当前渲染器为 **Mesa llvmpipe 软件渲染**，并非 NVIDIA 硬件 OpenGL。已有图形桌面环境时，可用 `pixi run python pipeline/gpu_render/render_bowl_opengl.py` 直接使用现有显示服务。

## 已验证

- `pixi run check`：依赖导入和 OpenCV 鱼眼投影。
- `pixi run check-gl`：OpenGL 3.3 上下文和帧缓冲读回；本机实际提供 OpenGL 4.5。
- `pixi run check-blender`：Blender 3.6.5 成功读取 `scenes/svm_v1.blend`。
- `pixi run demo`：成功生成 `demo/demo_bev.png` 和 `demo/demo_bowl.png`。
- `pixi run render-opengl`：完成 1000 帧渲染，生成 `data/gpu_assets/debug/gpu_preview.png`。
- `pixi run python -m pip check`：依赖一致性检查通过。

未执行全量棋盘格合成采集、重新标定或电影动画导出。

若当前代理不可用，可仅对下载命令临时取消代理：

```bash
env -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u http_proxy -u https_proxy -u all_proxy pixi install --locked
env -u HTTP_PROXY -u HTTPS_PROXY -u ALL_PROXY -u http_proxy -u https_proxy -u all_proxy pixi run setup
```

## 实车四路鱼眼生成 BEV

`real-bev` 接收单个 case、一个 case 分类目录或整个样例根目录。每个 case 的 `picture/cam_{9,10,11,12}/` 存放带微秒时间戳的 JPG 或 PNG，四路依次为前、左、后、右。`conf/cam_*.yaml` 提供各路的鱼眼内参、畸变、车身到相机的外参与有效区域。该入口按样例的四参数 OpenCV fisheye 模型投影到 `Z=0`。

从仓库根目录运行，`--output-dir` 指向本次运行的新目录。

```bash
samples=/home/pyw/data2/pyw/yw2030/challenge_cases_sub
pixi run real-bev "$samples" --output-dir "$samples/bev_run_$(date +%Y%m%d_%H%M%S)"
```

程序优先使用 `manifest.json` 中 `moments` 列出的时刻和各路文件，缺少对应记录时按时间戳配对。默认允许的最大时差为 5000 微秒。单帧试跑可把输入目录指定为对应 case，并传入 `--timestamp 1771491980833332`。

默认车身坐标范围为 `X=-5…8 m`、`Y=-5…5 m`，以 100 像素/米输出 1000 × 1300 的 PNG。可用 `--x-range`、`--y-range` 和 `--pixels-per-meter` 调整。映射表默认缓存在 `data/bev_2d/real_luts/`，标定和范围相同时可以复用。

每个 case 的 `bev_manifest.json` 记录实际用到的源图、四路时间戳、时差、地面范围和覆盖率。`run_manifest.json` 汇总各 case 的成图数量和跳过记录。
