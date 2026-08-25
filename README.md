# video-cut

B 站大视频**无损**处理工具：**分P分割** + **时间段剪切**，基于 ffmpeg 流复制（`-c copy`）与关键帧对齐，**视频/音频逐字节不变、零重编码**。

> 面向场景：20GB 的 4K 视频超过 B 站单文件 16GB 上限 → 剪掉烂片断 → 切成多个 <16GB 的分P → 多P投稿。

---

## 功能特性

| 操作 | 说明 |
|---|---|
| `split` | 按时间点（或均分）切成 N+1 段，每段 <16GB，供 B 站分P投稿 |
| `remove` | 删除一个或多个指定时间段（片头/片尾/烂片断），输出拼接后的单个视频 |
| 组合 | `pipeline` 有序串联任意操作（如先 remove 再 split），上一步输出作为下一步输入 |

**运行体验**：
- **进度条**：每个 ffmpeg 切割/拼接操作实时显示进度（tqdm，以秒计）。
- **状态提示**：关键帧分析、源文件信息等关键步骤有文字反馈，不会"卡住无响应"。
- **快速关键帧解析**：MP4 只读 moov 索引（毫秒级），不再整读大文件；非 MP4 自动回退 ffprobe。
- **非 MP4 源自动重封装**：MKV/MOV 等先 `-c copy` 无损转成 MP4 再处理（顺带修复 MKV 的 `-ss` 定位不精确问题）。
- `--verbose` 打印每条 ffmpeg/ffprobe 命令行。

**可扩展架构**：操作注册表 + 媒体后端抽象。新增功能只需新写一个 `Operation` 子类并注册，**核心零改动**。详见 [扩展指南](#扩展指南)。

---

## 环境要求

- [conda](https://docs.conda.io/)（环境管理；conda-forge 直接提供 ffmpeg/ffprobe，无需单独安装）
- Python ≥ 3.10

## 安装

```bash
# 1. 创建并激活 conda 环境（含 ffmpeg、pydantic 等全部依赖）
conda env create -f environment.yml
conda activate videocut

# 2. 安装本项目（生成 `videocut` 命令）
#   --no-build-isolation：复用 conda 环境内已有的 setuptools，
#   不向 pip 源请求下载构建依赖（推荐，避免 pip 镜像问题）
pip install -e . --no-build-isolation
```

> **pip 源故障怎么办**：本机 pip 全局镜像不可达时，`pip install -e .` 会报 `Could not find a version that satisfies setuptools>=68`（构建隔离下载失败）。用 `--no-build-isolation` 即可（conda 环境已自带 setuptools）；若仍需走 pip 源，可临时指定官方源：`pip install -e . --index-url https://pypi.org/simple/`。
> 本仓库 `environment.yml` 已把全部运行依赖放进 conda-forge（不走 pip），因此只有"安装本项目"这一步会接触 pip。

## 快速开始

1. 复制示例配置并修改：
   ```bash
   cp config/video_config.example.yml config/video_config.yml
   ```
2. 编辑 `video_config.yml`（填入源视频路径、切点/区间）。
3. 先 dry-run 预览切割计划（不执行）：
   ```bash
   videocut -c config/video_config.yml -n
   ```
4. 正式执行：
   ```bash
   videocut -c config/video_config.yml
   ```

### 示例 1：仅分P分割

```yaml
pipeline:
  - op: split
    cut_points: ["0:35:00", "1:10:00"]   # N 个切点 → N+1 段
    keyframe_snap: "nearest"
    size_limit_gb: 15.5                   # 每段超限告警（可选）
```

### 示例 2：仅剪切烂片断

```yaml
pipeline:
  - op: remove
    ranges:
      - { start: "0:05:00", end: "0:06:30" }
      - { start: "0:30:00", end: "0:31:20" }
```

### 示例 3：先剪切再分P（组合）

```yaml
pipeline:
  - op: remove
    ranges: [{ start: "0:05:00", end: "0:06:30" }]
  - op: split
    parts: 2                             # 均分；或改回 cut_points
```

> **时间基准**：`remove` 的 `ranges` 相对源视频；后续 `split` 的切点相对 **remove 之后的输出**（不是原始文件）。

---

## 配置文件参考

| 字段 | 类型 | 说明 |
|---|---|---|
| `input.path` | path | 必填，源视频路径 |
| `output.dir` | path | 输出目录（默认 `./output`，自动创建） |
| `output.overwrite` | bool | 同名文件是否覆盖（默认 `true`） |
| `output.prefix` | string | 分P前缀（默认 `part`） |
| `output.name_pattern_split` | string | 占位符 `{prefix}` `{index}` `{start}` `{end}`；`{index:02d}` 补零保证分P顺序 |
| `output.name_pattern_remove` | string | 占位符 `{stem}`（源文件名主干） |
| `pipeline` | list | 操作列表（有序执行） |
| `pipeline[].op` | enum | `split` / `remove` |
| `remove.ranges[].start/end` | time | 时间字符串 `"HH:MM:SS.mmm"` 或秒数 |
| `remove.keyframe_snap_start` | enum | `before`(多删) / `after`(少删)，默认 `before` |
| `remove.keyframe_snap_end` | enum | `after`(多删) / `before`(少删)，默认 `after` |
| `split.cut_points` | list[time] | 手动切点，须递增且在 `(0, 时长)` 内 |
| `split.parts` | int | 均分模式（与 `cut_points` 二选一，≥2） |
| `split.keyframe_snap` | enum | `nearest` / `before` / `after`，默认 `nearest` |
| `split.size_limit_gb` | float | 每段上限校验，超限告警（可选） |
| `streams.map` | list | 留空=复制全部流；或 `["0:v:0","0:a:0"]` 仅选指定流 |
| `streams.video_codec` / `audio_codec` | string | 固定 `copy`（v1 仅支持无损） |
| `ffmpeg.backend` | string | 媒体后端名（默认 `ffmpeg`） |
| `ffmpeg.path` / `ffprobe_path` | string | 可执行文件路径（默认 `ffmpeg`/`ffprobe`） |
| `ffmpeg.extra_args` | list | 附加参数（默认 `["-nostdin"]`） |
| `logging.verbose` | bool | 详细日志 |

## 命令行

```
videocut -c <config.yml> [--dry-run] [--verbose] [--keep-temp]
```

| 参数 | 说明 |
|---|---|
| `-c, --config` | 必填，YAML 配置路径 |
| `-n, --dry-run` | 只解析配置 + 探测 + 打印各操作计划，不执行 ffmpeg |
| `--verbose` | 覆盖 `logging.verbose` |
| `--keep-temp` | 保留 `output/.work/` 中间文件（调试） |

**退出码**：`0` 成功；`1` 配置/参数错误；`2` ffmpeg 执行失败；`3` 输出校验失败。

---

## 无损原理（为什么画质音质不变）

- **流复制 `-c copy`**：不编码不解码，直接搬运原始媒体包 → 画质音质**逐字节不变**（强于"无损重编码"），且速度极快（纯磁盘 I/O）。
- **关键帧对齐**：视频是分层压缩，每个 GOP 首帧（I帧）才可独立解码。工具自动把切点**吸附到最近的关键帧**（偏差 ≤ 1 个 GOP，通常 1~2 秒，方向可配 `before`/`after`），避免非关键帧硬切导致黑帧/花屏。
- **remove 的拼接**：保留区间逐段 `-c copy` 抽出，再用 ffmpeg concat 解复用器无损拼接。

---

## 项目结构

```
video-cut/
├── environment.yml        # conda 环境（conda-forge：python + ffmpeg + 依赖）
├── pyproject.toml         # 包元数据 + videocut 命令入口
├── config/
│   ├── video_config.example.yml
│   └── video_config.yml   # 你的个人配置（已 gitignore）
├── src/videocut/
│   ├── cli.py             # 命令行入口
│   ├── config.py          # pydantic 配置模型与校验（判别联合）
│   ├── pipeline.py        # 操作管线编排
│   ├── utils.py           # 时间/关键帧吸附/进度条
│   ├── verify.py          # 输出校验 + B站音频提醒
│   ├── media/
│   │   ├── base.py        # 媒体后端抽象（扩展点）
│   │   ├── ffmpeg.py      # FFmpegBackend（探测/切/拼/进度）
│   │   └── mp4index.py    # MP4 moov 快速关键帧解析（毫秒级）
│   └── ops/               # 操作实现（注册表，扩展点）
│       ├── base.py        # Operation ABC + register
│       ├── split.py / remove.py
└── tests/                 # pytest（合成样片集成测试）
```

---

## 扩展指南

### 新增一个操作（示例：未来加"压缩 compress"）

1. 新建 `src/videocut/ops/compress.py`：
   ```python
   from videocut.ops.base import Operation, register

   @register("compress")
   class CompressOp(Operation):
       def run(self, inputs):
           ...   # 实现压缩逻辑
           return [输出文件]

       def plan(self, inputs):
           return f"compress: {inputs[0].name}"
   ```
2. 在 `ops/__init__.py` 里 `import` 该模块（自动注册）。
3. 在 `config.py` 的 `OpConfig` 判别联合中加入它的参数模型。
4. 完成 —— 配置里直接写 `- op: compress`，管线/CLI/校验零改动。

### 新增一个媒体后端

实现 `MediaBackend` 接口（`media/base.py`）→ 在 `media/__init__.py` 注册 → 配置 `ffmpeg.backend` 切换。

### 新增输出命名规则

扩展 `output.name_pattern_*` 的占位符解析（`pipeline.py` / 各 op 的 `_output_path`）。

---

## 常见问题（FAQ）

**Q：切割点不在我想的位置？**
无损切割必须对齐关键帧，实际切点会吸附到最近 I帧（偏差 ≤ 1 个 GOP）。需要"少删一点"可把 `keyframe_snap` 从 `before` 调成 `after`（反之亦然）。

**Q：remove 拼接点音频有轻微杂音？**
视频帧级精确；音频在拼接点可能有毫秒级极轻微瑕疵——这是流复制无损方案的固有代价。追求完美音频需重编码（不在 v1 范围）。

**Q：B 站会不会还是二压我的 4K？**
大概率会。B 站"真4K"要求码率约 ≤19Mbps、整数帧率、H.264/H.265 + AAC + MP4。20GB 的 4K 源码率远超此上限，**不分割上传也会被二压**。本工具保证**本地文件逐字节无损**；若追求 B 站端最高画质，可后续用扩展机制新增 `compress` 操作压制到平台规格（CRF16–18，观感近无损）。

**Q：源文件不是 MP4（如 MKV）？**
完全支持。工具会先**无损重封装（`-c copy`）为 MP4** 再处理——同时修复了 MKV 等容器 `-ss` 定位不精确的问题，并让后续步骤走已验证的 MP4 精确路径（含快速关键帧解析）。前提是源里编码 MP4 能容纳（H.264/H.265 视频 + AAC/PCM 音频）；编码不兼容 MP4 时（VP9/AV1 视频、DTS/TrueHD/FLAC 音频、ASS 字幕等）会报错提示，不会偷偷做有损转换。

**Q：源音频不是 AAC（如 PCM/WAV）？**
无损切割会原样保留音频编码。**B 站投稿要求 AAC**，非 AAC（尤其无损 PCM）上传可能被拒或异常。工具会在运行时主动提示；如需上传，建议仅把音频转成 AAC（高码率 320k 感知近无损），视频保持无损——可后续用扩展机制新增 `compress` 操作实现。这也是你的源文件（`pcm_s16le`）需要处理的问题。

**Q：视频是可变帧率（VFR）？**
流复制原样保留 VFR；若 B 站要求整数帧率导致的二压属源文件问题，分割不背锅。

**Q：某段仍超过 16GB？**
说明该段码率过高/切点太少。增加切点、或调整切点位置即可；`size_limit_gb` 会在超限时告警。

**Q：Windows 控制台乱码 / 崩溃？**
工具已把所有输出符号改为 ASCII、并对 stdout 加了 `errors="replace"` 兜底，中文在 GBK 控制台可正常显示，不会因 `▶` 等字符崩溃。

---

## 验证方法（如何确认"真的无损"）

1. 分割前 `ffprobe` 记录总时长、流数、编码、分辨率、码率。
2. 分割后逐段 `ffprobe`：各段时长之和 ≈ 原时长；编码/分辨率/音频编码与源**一致**；每段 <16GB。
3. 可选逐字节证明（split 模式）：对源与各段分别跑
   `ffmpeg -i <f> -map 0:v -c copy -f hash -hash md5 -`
   各段视频流 MD5 拼合结果应等于源。
4. 目检：切点前后各抽 1~2 帧，确认无黑帧、花屏、音画错位。

---

## B 站投稿说明

分P上传：创作中心 → 投稿 → **多P模式** → 按序上传 `part_01.mp4`、`part_02.mp4`… → 编辑各分P标题 → 发布。每个分P是独立文件，只要各自 <16GB 即可。

完整设计文档见 [plan.md](./plan.md)。
