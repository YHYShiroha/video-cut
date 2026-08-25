# video-cut —— B 站大视频无损处理项目（设计文档 + 实施状态）

> 本文件为项目**设计文档**（`plan.md`）。代码已实现并通过 35 项测试与真实 23GB 视频验证；使用文档见 `README.md`。

## 背景与目标

用户有一个约 23GB 的 4K 视频（B 站网页端单文件上传上限约 16GB），需在**保证画质/音质不变动（无损）**的前提下：

1. **split 分P分割**：按时间点切为 N+1 段（每段 <16GB），用于 B 站多P投稿。
2. **remove 时间段剪切**：删除一个或多个指定时间段（片头/片尾/烂片断），输出拼接后的单个视频。
3. **可组合管线**：先 remove 再 split 等任意串联。
4. **正式项目**而非脚本：conda 管理环境、模块化解耦、**可插拔扩展**（操作注册表 + 操作管线，新增功能不改核心代码）。

**核心技术**：全部基于 ffmpeg **流复制（`-c copy`）** + **关键帧（I帧）对齐**，视频/音频逐字节保真、零重编码；Python 负责编排、校验、可扩展性。

---

## 1. 技术原理（无损前提）

### 1.1 `-c copy` = 逐字节无损
- 不编码不解码，直接搬运原始媒体包 → 画质音质逐字节不变；纯磁盘 I/O。

### 1.2 必须对齐关键帧（I帧）
- 每个 GOP 首帧（I帧）才可独立解码；非关键帧硬切 → 黑帧/花屏。
- **实际切割点 = 用户指定时间 → 吸附到最近关键帧**，偏差 ≤ 1 个 GOP，方向可配。
- **精度处理**：`-ss` 输入定位会落到"不超过该时间的最近关键帧"。切点本身是关键帧时，加 **1ms 偏移 + 6 位小数**确保精确命中，否则微小浮点误差会落到前一关键帧造成分段重叠（实现中修复的坑）。

### 1.3 各操作实现
| 操作 | 实现 |
|---|---|
| `split` | 切点对齐关键帧 → 逐段 `-c copy` 输出 N+1 个 MP4 |
| `remove` | 范围两端对齐关键帧 → 保留区间逐段 `-c copy` 抽出 → **concat 无损拼接** → 1 个 MP4 |
| 组合 | 管线按序执行，上一步输出 = 下一步输入（中间产物移入 `output/.work/`，最终目录只留交付物） |

### 1.4 核心命令
- 探测：`ffprobe -v error -show_format -show_streams -of json <in>`
- 关键帧表：`ffprobe -v error -select_streams v:0 -skip_frame nokey -show_frames -show_entries frame=pts_time,pkt_pos -of json <in>`
  （⚠ 必须加 `-show_frames`，否则 `frames` 数组为空；字段名是 `pts_time` 而非 `pkt_pts_time`）
- 切一段 [A,B)：`ffmpeg -y -ss {A+ε} -i <in> -map 0 -c copy -avoid_negative_ts make_zero [-t {B-A}] <out>`
- 拼接：`ffmpeg -y -f concat -safe 0 -i <list.txt> -c copy <out.mp4>`
- 进度：ffmpeg 加 `-progress pipe:1`，实时解析 `out_time_us` 驱动 tqdm 进度条。

---

## 2. 快速关键帧解析（`media/mp4index.py`）★

**问题**：ffprobe 全量扫描 23GB 视频约需 **4 分钟**（读全文件），期间无反馈 → 用户误以为卡死。

**解法**：MP4 的 stss（sync sample 表）+ stts/stsc/stco/stsz 都在 **moov** 里，直接读 moov（几 MB）即可算出每个关键帧的 PTS 与字节偏移，**无需触碰 mdat 媒体数据**。

- **23GB 文件：4 分钟 → 0.4 秒**（约 500 倍加速）。
- 与 ffprobe 全量扫描结果**逐字节对照验证一致**（pts、pkt_pos 完全相等）。
- 任何解析异常（非 MP4 / 文件损坏）返回 `None`，`list_keyframes` 自动**回退 ffprobe 全量扫描**，保证健壮。

---

## 3. 项目架构（分层、解耦、可插拔）

```
┌─────────────────────────────────────────────────────────┐
│  cli.py           命令行入口（argparse + 退出码）         │
├─────────────────────────────────────────────────────────┤
│  config.py        YAML → pydantic 配置模型（判别联合）   │
├─────────────────────────────────────────────────────────┤
│  pipeline.py      操作管线编排（按序执行、中间产物管理）  │
├─────────────────────────────────────────────────────────┤
│  ops/             操作实现（注册表模式 = 扩展点）        │
│   base.py         Operation ABC + register               │
│   split.py        SplitOp       remove.py  RemoveOp      │
├─────────────────────────────────────────────────────────┤
│  media/           媒体后端抽象（另一个扩展点）           │
│   base.py         MediaBackend ABC                       │
│   ffmpeg.py       FFmpegBackend（探测/切/拼/哈希/进度）  │
│   mp4index.py     MP4 moov 快速关键帧解析 ★             │
├─────────────────────────────────────────────────────────┤
│  models.py  领域模型   utils.py  工具+进度条             │
│  verify.py  校验     errors.py 异常+退出码              │
└─────────────────────────────────────────────────────────┘
```

**分层原则**：上层只依赖抽象接口与模型；所有 ffmpeg/ffprobe 子进程调用收敛在 `media/` 层（可 mock、可换后端）；新增功能 = 新增一个操作类并注册，**不碰核心**。

---

## 4. 目录结构（最终）

```
video-cut/
├── plan.md / README.md
├── environment.yml                # conda 环境（全部 conda-forge，无 pip 段）
├── pyproject.toml                 # 包元数据 + videocut 命令入口
├── config/
│   ├── video_config.example.yml   # 示例配置
│   └── video_config.yml           # 用户个人配置（已 gitignore）
├── src/videocut/
│   ├── __init__.py / __main__.py
│   ├── cli.py                     # 命令行入口
│   ├── config.py                  # 配置模型与校验
│   ├── errors.py                  # 领域异常 + 退出码
│   ├── models.py                  # 领域模型
│   ├── pipeline.py                # 管线编排
│   ├── utils.py                   # 时间/吸附/进度条
│   ├── verify.py                  # 输出校验 + B站音频提醒
│   ├── media/
│   │   ├── base.py                # MediaBackend ABC
│   │   ├── ffmpeg.py              # FFmpegBackend
│   │   └── mp4index.py            # MP4 moov 快速关键帧解析
│   └── ops/
│       ├── base.py                # Operation ABC + register
│       ├── split.py / remove.py
└── tests/                         # 35 项测试（pytest）
    ├── conftest.py                # 合成样片 fixture
    ├── test_config.py / test_verify.py
    ├── test_ops_split.py / test_ops_remove.py
    ├── test_pipeline.py / test_mp4index.py
```

---

## 5. conda 环境管理（最终）

`environment.yml`（**全部依赖走 conda-forge，不使用 pip 段**，避免依赖本机 pip 镜像）：

```yaml
name: videocut
channels:
  - conda-forge
dependencies:
  - python=3.11
  - ffmpeg                      # 含 ffprobe
  - pydantic>=2
  - pyyaml
  - tqdm
  - pytest
  - ruff
```

安装：
```bash
conda env create -f environment.yml
conda activate videocut
pip install -e . --no-build-isolation   # 复用 conda 内 setuptools，绕开 pip 镜像
videocut -c config/video_config.yml
```

> ⚠ 本机 pip 全局镜像（清华 tuna）不可达时，`pip install -e .` 会因构建隔离下载 `setuptools>=68` 失败。`--no-build-isolation` 直接复用 conda 环境已带的 setuptools（84.0.0），无需网络。备选：`pip install -e . --index-url https://pypi.org/simple/`。

---

## 6. 核心架构设计

### 6.1 操作注册表（可插拔 = 扩展核心）
`ops/base.py`：`Operation(ABC)` + `@register("name")` 装饰器 + `build_operation(params, ctx)` 按 `op` 字段实例化。新增操作 = 新写子类 + 注册 + 加入判别联合，核心零改动。

### 6.2 管线模型（pipeline-of-operations）
配置里 `pipeline` 是**有序操作列表**，取代单一 `mode`。执行时上一步 `outputs` 作为下一步 `inputs`；**非末尾操作的产物自动移入 `output/.work/`**，最终目录只保留最后一个操作的输出（`--keep-temp` 保留中间文件）。
**时间基准语义**：每个操作的 `ranges`/`cut_points` 相对**该操作自己的输入**（非原始文件）。

### 6.3 媒体后端抽象
`media/base.py` 定义 `MediaBackend`；`FFmpegBackend` 封装全部 subprocess 调用。`list_keyframes` 先走 `mp4index` 快速路径（MP4 毫秒级），失败回退 ffprobe。`cut`/`concat` 通过 `-progress pipe:1` 实时回报进度。工厂 `get_backend(cfg, verbose)` 按 `ffmpeg.backend` 实例化。

### 6.4 配置系统（pydantic）
`yaml.safe_load` → `VideoConfig.model_validate`（**判别联合** on `op` 字段）。启动即校验：路径存在、时间格式、切点递增且在 `(0,时长)` 内、`remove` 需 `end>start`、`split` 的 `cut_points`/`parts` 二选一。校验失败统一抛 `ConfigError`。

### 6.5 领域模型（`models.py`）
`MediaInfo` / `StreamInfo` / `Keyframe`（pts_time, pkt_pos）/ `Segment`（start, end|None），与 ffmpeg 细节解耦。

### 6.6 错误与退出码（`errors.py`）
| 异常 | 退出码 |
|---|---|
| `ConfigError`（配置/参数） | 1 |
| `MediaBackendError`（ffmpeg/ffprobe 失败） | 2 |
| `VerifyError`（输出校验失败） | 3 |
| 成功 / 中断 | 0 / 130 |

### 6.7 进度与日志（★ 用户体验）
- **tqdm 进度条**：每个 ffmpeg 切割/拼接实时显示（解析 `out_time_us`，`ascii=True` 兼容 GBK 控制台）。
- **状态提示**：关键帧分析、源文件信息等关键步骤即时文字反馈。
- **verbose**（`logging.verbose` 或 `--verbose`）：打印每条 ffmpeg/ffprobe 命令行与 stderr 尾部。
- **GBK 兜底**：Windows 控制台默认 GBK，所有输出符号用 ASCII（`>>`、`[!]`），stdout/stderr 加 `errors="replace"`，杜绝 `UnicodeEncodeError` 崩溃。
- **子进程超时**：ffprobe 默认 1h、probe 60s，防止无限挂起。

---

## 7. 配置文件设计（`config/video_config.example.yml`）

```yaml
input:
  path: "D:/videos/my_4k.mp4"            # 必填

output:
  dir: "./output"                        # 不存在自动创建
  overwrite: true
  prefix: "part"
  name_pattern_split: "{prefix}_{index:02d}.mp4"   # part_01.mp4（补零保证分P顺序）
  name_pattern_remove: "{stem}_edited.mp4"

pipeline:
  - op: remove                           # ① 剪掉两段烂片断
    ranges:
      - { start: "0:05:00", end: "0:06:30" }
      - { start: "0:30:00", end: "0:31:20" }
    keyframe_snap_start: "before"        # 起点：before=多删 | after=少删
    keyframe_snap_end:   "after"         # 终点：after=多删  | before=少删

  - op: split                            # ② 再分成 <16GB 的分P
    cut_points: ["0:35:00", "1:10:00"]   # N 个 → N+1 段；与 parts 二选一
    # parts: 3
    keyframe_snap: "nearest"             # nearest | before | after
    size_limit_gb: 15.5                  # 每段上限校验，超限告警

streams:
  map: []                                # 留空=复制全部流
  video_codec: "copy"                    # 固定 copy（零重编码）
  audio_codec: "copy"

ffmpeg:
  backend: "ffmpeg"
  path: "ffmpeg"
  ffprobe_path: "ffprobe"
  extra_args: ["-nostdin"]

logging:
  verbose: false
```

字段速查与时间格式（`HH:MM:SS.mmm` 或纯秒）见 `README.md`。

---

## 8. CLI 接口

```
videocut -c <config.yml> [--dry-run] [--verbose] [--keep-temp]
```
| 参数 | 说明 |
|---|---|
| `-c, --config` | 必填，YAML 配置路径 |
| `-n, --dry-run` | 只校验配置 + 探测 + 打印各操作计划，不执行 |
| `--verbose` | 覆盖 `logging.verbose` |
| `--keep-temp` | 保留 `output/.work/` 中间文件 |

---

## 9. 校验与验证

- 操作后自动校验：各段时长之和 ≈ 源、编码/分辨率/音频编码与源一致、每段 <16GB（≤`size_limit_gb`）；失败抛 `VerifyError`（退出码 3）。
- **B 站音频兼容提醒**（`warn_audio_for_bilibili`）：源音频非 AAC 时主动提示（B 站要求 AAC）。
- 可选逐字节证明：`ffmpeg -i <f> -map 0:v -c copy -f hash -hash md5 -`。

**真实验证结果（23.4GB / 1h44m / 4K H.264 / PCM 音频）**：
```
part_01.mp4  12.33 GB  (0 → 52:00)       ✓ <16GB，编码/分辨率/音频一致
part_02.mp4  11.13 GB  (52:00 → 结尾)    ✓ <16GB，一致
分段时长总和 103.86min ≈ 源 103.86min（差 0.03s）  ✓ 无损
```

---

## 10. 测试策略（pytest，35 项全过 + ruff 干净）

- `conftest.py`：ffmpeg 合成样片（8s、`-force_key_frames` 精确关键帧）。
- 单元：`parse_time`、配置校验（错误配置断言 `ConfigError`）。
- 集成：split / remove / [remove,split] 三种管线真跑，断言流属性、时长、命名、中间产物清理。
- `test_mp4index.py`：快速关键帧解析与 ffprobe 全量扫描**逐项一致**；非 MP4 返回 `None`。
- 覆盖实现中修复的回归点：分段时长总和、关键帧吸附精度、`_prepare_output_dir` 覆盖保护。

---

## 11. 扩展指南

**新增一个操作**（以未来"压缩 compress"为例）：
1. 新建 `ops/compress.py`，`@register("compress")` 的 `CompressOp(Operation)`（实现 `run`/`plan`）。
2. `ops/__init__.py` import 该模块（自动注册）。
3. `config.py` 判别联合中加入 `CompressParams`。
4. 完成——配置里直接写 `- op: compress`，核心零改动。

**新增媒体后端**：实现 `MediaBackend` → 注册 → `ffmpeg.backend` 切换。
**新增输出命名**：扩展 `name_pattern_*` 占位符解析。

---

## 12. 边缘情况与处理

| 情况 | 处理 |
|---|---|
| 切点附近无关键帧 | ±1 GOP 误差；方向可配 `before`/`after` |
| remove 区间重叠/乱序 | 自动排序 + 合并；覆盖整片 → 报错；保留段 <1帧 丢弃 |
| 非 MP4 源（MKV 等） | 正式运行先 `-c copy` 无损重封装为 MP4（修复 MKV `-ss` 定位不精确 + 复用快速关键帧解析）；兼容编码→正常；不兼容→报错不自动转换 |
| 多音轨/字幕流 | 默认全复制；可用 `streams.map` 指定 |
| VFR 可变帧率 | 流复制原样保留 |
| remove 边界音频 | 视频帧级精确；音频拼接点可能有毫秒级极轻微瑕疵 |
| open-GOP 偶发 1 帧闪烁 | 概率极低；切点微调 ±0.5s |
| 某段仍 >16GB | 告警并建议增加/调整切点 |
| 源音频非 AAC（PCM 等） | 主动提醒；B 站要求 AAC，需先转音频（视频保持无损） |

---

## 13. B 站投稿注意事项

- **分P上传**：创作中心 → 投稿 → 多P模式 → 按序上传 part_01、part_02… → 各分P独立 <16GB。
- **4K规格**：H.264/H.265 + **AAC** + MP4 + 整数帧率 + 码率约 ≤19Mbps + Level 4.1。
- **重要预期管理**：本工具保证**本地文件逐字节无损**；但 B 站会对超限码率二压，且**源音频若为 PCM 需先转 AAC** 才能投稿。

---

## 14. 实施与修复记录

实施步骤（骨架 → 后端 → 配置 → 操作 → 管线 → CLI → 测试 → README → 真实验证）**全部完成**。

实现中发现并修复的 4 个关键问题：

1. **ffprobe 关键帧为空**：`-show_entries frame=...` 必须配 `-show_frames`，且字段名是 `pts_time`（`pkt_pts_time` 无效被静默丢弃）。
2. **`-ss` 精度导致分段重叠**：`_fmt_time` 3 位小数会把切点 3.0264 变成 3.026，快速定位落到前一关键帧，part2 与 part1 重叠 ~1s → 改为 6 位小数 + 1ms 偏移。
3. **Windows 控制台 GBK 崩溃**：`▶`/`⚠` 不在 GBK 编码，`print` 直接 `UnicodeEncodeError` → 符号改 ASCII + `errors="replace"` 兜底。
4. **pip 镜像不可达**：清华 tuna 镜像无法下载构建依赖 → `environment.yml` 全部走 conda-forge（无 pip 段），安装用 `--no-build-isolation`。
5. **MKV `-ss` 定位不精确**：Matroska 解复用器 fast-seek 落到 cluster 起始关键帧（可能比目标早一个 GOP）导致分段重叠 → 非 MP4 源正式运行时先 `-c copy` 无损重封装为 MP4；快速关键帧解析再按视频流 `start_time` 修正 edit-list 初始偏移，保证与 ffprobe 容器 PTS 一致。

另：ffprobe 全量扫 23GB 约 4 分钟且零反馈（表现为"卡死"）→ 新增 `mp4index.py` 快速解析（0.4 秒）+ tqdm 进度条 + 状态提示。

---

## 15. 交付物清单（全部完成）

- ✅ `plan.md`（本设计文档）
- ✅ `README.md`（使用文档：安装、快速开始三例、配置参考、CLI、扩展指南、FAQ）
- ✅ 完整源码 `src/videocut/**` + 测试 `tests/**`
- ✅ `environment.yml`、`pyproject.toml`、`config/video_config.example.yml`
- ✅ conda 环境 `videocut` 创建成功；35 项测试 + ruff 全过；真实 23GB 视频分割验证通过
