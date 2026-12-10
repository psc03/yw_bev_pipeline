# 实车四路鱼眼 BEV 使用说明

`real-bev` 将同一时刻的四张鱼眼图像按各自的相机标定投到车身坐标系的地面 `Z=0`，输出一张 2D 俯视图。入口代码见 [generate_real_bev.py](../pipeline/bev_2d/generate_real_bev.py)。

## 输入

命令的第一个参数可以是单个 case、分类目录，或包含 `分类/case` 的数据根目录。一个 case 的结构如下。

```text
case/
├── picture/
│   ├── cam_9/                 # 前
│   ├── cam_10/                # 左
│   ├── cam_11/                # 后
│   └── cam_12/                # 右
├── conf/
│   ├── cam_9.yaml
│   ├── cam_10.yaml
│   ├── cam_11.yaml
│   └── cam_12.yaml
└── manifest.json              # 可选
```

图片支持 JPG、JPEG 和 PNG，文件名的主体是微秒时间戳，例如 `1771491980833332.jpg`。各路 YAML 提供鱼眼内参、四个畸变系数、车身到相机的外参和有效区域，图片尺寸须与各自的 `resolution` 一致。

程序优先按 `manifest.json` 的 `moments` 选时刻和指定的源图。没有清单时以 `cam_11` 的时间戳为基准，给其余各路配最近的一帧。每组内的时差，以及各路相对于基准时刻的偏差，默认最多 **5000 微秒**，可通过 `--max-skew-us` 调整。

## 在 A100 上运行

下面使用已配好的 Pixi 环境。新环境可以先在仓库根目录执行 `pixi install --locked`。每次运行给 `--output-dir` 指定一个新目录。

```bash
cd /home/pyw/code/yw2030/Open-3D-Surround-View
bev_pixi=/home/pyw/.local/bin/pixi
bev_data=/home/pyw/data2/pyw/yw2030/challenge_cases_sub

# 批量生成整个数据目录
"$bev_pixi" run --as-is real-bev "$bev_data" \
  --output-dir "$bev_data/bev_run_$(date +%Y%m%d_%H%M%S)"

# 只生成 003 的一个时刻
"$bev_pixi" run --as-is real-bev "$bev_data/191cases/003_fuxiang1230" \
  --timestamp 1771491980833332 \
  --output-dir "$bev_data/bev_single_$(date +%Y%m%d_%H%M%S)"

# 生成纵向 25 米、横向 20 米的宽版
"$bev_pixi" run --as-is real-bev "$bev_data" \
  --x-range -11 14 --y-range -10 10 --pixels-per-meter 100 \
  --output-dir "$bev_data/bev_wide_$(date +%Y%m%d_%H%M%S)"
```

默认范围为 `X=-5…8 m`、`Y=-5…5 m`，分辨率为 **100 像素/米**，输出 **1000 × 1300 像素**（宽 × 高）。车头朝图上，车左在图左。宽版输出 **2000 × 2500 像素**。映射表默认保存在仓库的 `data/bev_2d/real_luts/`，同一组标定与范围可复用，也可以用 `--cache-dir` 指定位置。

## 读结果

- 输出根目录的 `run_manifest.json` 记录各 case 的成图帧数和整组跳过的 case。
- 各 case 目录下的 `<时间戳>.png` 是成图。`bev_manifest.json` 记录范围、覆盖率、每帧用到的四张原图、实际时间戳、时差和跳过的帧。批量运行保留分类和 case 的相对路径，例如 `191cases/003_fuxiang1230/`。
- 出现输出目录已存在的提示时，换一个新目录。四路配不齐时，核对相机目录名、文件名时间戳和同步容差。出现图片读取或尺寸错误时，核对原图和 YAML 中的分辨率。

完整参数可用 `pixi run --as-is real-bev --help` 查看。

## 生成六方向轨迹图

`real-bev-trajectories` 在一张已生成的 BEV 上绘制六个方向的红色引导线。输入 PNG 须和对应的 `bev_manifest.json` 放在同一目录，命令会从清单读取 BEV 范围、像素比例和帧时间戳。

以下示例沿用上面的 `bev_pixi` 和 `bev_data`，使用 `003_fuxiang1230` 的一帧已有 BEV。

```bash
"$bev_pixi" run --as-is real-bev-trajectories \
  "$bev_data/bev_run_20261203/191cases/003_fuxiang1230/1771491980833332.png" \
  --output-dir "$bev_data/bev_trajectories_$(date +%Y%m%d_%H%M%S)"
```

输出目录包含六张原分辨率 PNG、六方向对照图 `overview.png` 和记录参数的 `manifest.json`。前进线跟踪车头两角，倒车线跟踪车尾两角。左右以车身坐标系为准，倒车左转时车尾朝 BEV 左侧移动。

默认值沿用 `003_fuxiang1230` 样例的模拟参数。

- `--distance 3.75` 控制后轴行驶距离，单位为米。
- `--radius 5.0` 控制后轴转弯半径，单位为米。
- `--width 1.84` 控制车身近似宽度，单位为米。
- `--front-x 4.10`、`--rear-x -1.22` 和 `--rear-axle-x 0.0` 分别设置车头、车尾和后轴中心的纵向坐标。车前方为 X 正方向。

曲线按固定半径模拟，超出 BEV 的线段会在图像边界裁切。完整参数可用 `pixi run --as-is real-bev-trajectories --help` 查看。
