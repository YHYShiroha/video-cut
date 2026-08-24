# video-cut —— B 站大视频无损处理项目（分P分割 + 时间段剪切 + 可扩展架构）

> 本文件为项目方案文档（`plan.md`）。代码实现完成后，另附使用文档 `README.md`。

## 背景与目标

用户有约 20GB 的 4K 视频，B 站网页端单文件上传上限约 16GB，无法直接投稿。本项目提供一套可扩展的 Python 工具，在**保证画质/音质不变动（无损）**的前提下：

1. **split 分P分割**：按时间点切为 N+1 段（每段 <16GB），用于 B 站多P投稿。
2. **remove 时间段剪切**：删除一个或多个指定时间段（片头/片尾/烂片断），输出拼接后的单个视频。
3. **可组合管线**：先 remove 再 split 等任意串联。
4. **架构要求**：这是一个**正式项目**而非脚本——conda 管理环境、模块化解耦、**可插拔扩展**（未来会加很多功能），用操作注册表 + 操作管线实现，新增功能不改核心代码。

**核心技术**：全部基于 ffmpeg **流复制（`-c copy`）** + **关键帧（I帧）对齐**，视频/音频逐字节保真、零重编码；Python 负责编排、校验、可扩展性。

---

## 1. 技术原理（无损前提）

### 1.1 `-c copy` = 逐字节无损
- 不编码不解码，直接搬运原始媒体包 → 画质音质逐字节不变（强于"无损重编码"）；纯磁盘 I/O，20GB 仅几分钟。

### 1.2 必须对齐关键帧（I帧）
- 视频为分层压缩，每个 GOP 首帧（I帧）才可独立解码；非关键帧硬切 → 输出开头黑帧/花屏。
- 因此**实际切割点 = 用户指定时间 → 吸附到最近关键帧**，偏差 ≤ 1 个 GOP（通常 1~2s），吸附方向可配置。

### 1.3 各操作实现
| 操作 | 实现 |
|---|---|
| `split` | 切点对齐关键帧 → 逐段 `-c copy` 输出 N+1 个 MP4 |
| `remove` | 范围两端对齐关键帧 → 保留区间逐段 `-c copy` 抽出 → **concat 无损拼接** → 1 个 MP4 |
| 组合 | 管线按序执行，上一步输出 = 下一步输入 |

### 1.4 核心命令
- 探测：`ffprobe -v error -show_format -show_streams -of json <in>`
- 关键帧表：`ffprobe -v error -select_streams v:0 -skip_frame nokey -show_entries frame=pkt_pts_time,pkt_pos -of json <in>`
- 切一段 [A,B)：`ffmpeg -y -ss {A} -i <in> -map 0 -c copy -avoid_negative_ts make_zero [-t {B-A}] <out>`（`-ss` 放 `-i` 前做输入定位，`-t` 用时长避免 `-to` 语义歧义；末段省略 `-t`）
- 拼接：`ffmpeg -y -f concat -safe 0 -i <list.txt> -c copy <out.mp4>`

---

## 2. 项目架构（分层、解耦、可插拔）

```
┌─────────────────────────────────────────────────────────┐
│  cli.py           命令行入口（argparse）                   │
├─────────────────────────────────────────────────────────┤
│  config.py        加载/校验 YAML → pydantic 配置模型      │
├─────────────────────────────────────────────────────────┤
│  pipeline.py      操作管线编排（按序执行、传输入输出）      │
├─────────────────────────────────────────────────────────┤
│  ops/             操作实现（注册表模式 = 扩展点）          │
│   base.py         Operation 抽象基类 + register 注册器    │
│   split.py        SplitOp        remove.py  RemoveOp     │
├─────────────────────────────────────────────────────────┤
│  media/           媒体后端抽象（另一个扩展点）            │
│   base.py         MediaBackend ABC                        │
│   ffmpeg.py       FFmpegBackend（探测/切/拼/哈希）        │
├─────────────────────────────────────────────────────────┤
│  models.py        领域模型  verify.py 校验  errors.py 异常 │
└─────────────────────────────────────────────────────────┘
```

**分层原则**：上层（cli/config/pipeline）只依赖抽象接口与模型，不直接调 ffmpeg；所有 ffmpeg/ffprobe 子进程调用收敛在 `media/` 层（可 mock、可换后端）；新增功能=新增一个操作类并注册，**不碰核心**。

---

## 3. 目录结构

```
video-cut/
├── plan.md                        # 本方案文档（本阶段交付）
├── README.md                      # 使用文档（代码完成后交付）
├── environment.yml                # conda 环境定义（含 ffmpeg）
├── pyproject.toml                 # 包元数据 + 工具配置 + 控制台入口
├── config/
│   └── video_config.example.yml   # 示例配置
├── src/
│   └── videocut/
│       ├── __init__.py
│       ├── __main__.py            # python -m videocut
│       ├── cli.py                 # 入口与参数解析
│       ├── config.py              # 配置加载/校验
│       ├── models.py              # MediaInfo/StreamInfo/Keyframe/Segment
│       ├── errors.py              # ConfigError/MediaBackendError/VerifyError
│       ├── pipeline.py            # 管线编排
│       ├── verify.py              # 输出校验
│       ├── media/
│       │   ├── __init__.py        # 后端工厂（按配置选实现）
│       │   ├── base.py            # MediaBackend ABC
│       │   └── ffmpeg.py          # FFmpegBackend
│       └── ops/
│           ├── __init__.py        # 导入并注册所有内置操作
│           ├── base.py            # Operation ABC + register
│           ├── split.py
│           └── remove.py
└── tests/
    ├── conftest.py                # 生成合成小样片 fixture
    ├── test_config.py
    ├── test_ops_split.py
    ├── test_ops_remove.py
    ├── test_pipeline.py
    └── test_verify.py
```

---

## 4. conda 环境管理

`environment.yml`（conda-forge 直接提供 ffmpeg/ffprobe，天然解决二进制依赖）：

```yaml
name: videocut
channels:
  - conda-forge
dependencies:
  - python=3.11
  - ffmpeg                      # 含 ffprobe
  - pip
  - pip:
      - pydantic>=2             # 配置模型（类型校验 + 可扩展联合类型）
      - pyyaml                  # YAML 加载
      - tqdm                    # 进度条
      - pytest                  # 测试
      - ruff                    # 静态检查
```

使用流程：

```bash
conda env create -f environment.yml
conda activate videocut
pip install -e .                # 安装本项目（生成 videocut 命令）
videocut -c config/video_config.yml
```

说明：`pyproject.toml` 定义包元数据与 `videocut = "videocut.cli:main"` 控制台入口；若用户已有系统 ffmpeg，也可在配置 `ffmpeg.path` 指向它（后端可配置）。

---

## 5. 核心架构设计

### 5.1 操作注册表（可插拔 = 扩展核心）

```python
# ops/base.py
class Operation(ABC):
    name: str                              # 唯一标识，对应配置里 "op: <name>"
    def validate(self, cfg) -> None: ...   # 操作级配置校验
    def run(self, ctx: PipelineContext) -> list[Path]: ...  # 返回输出文件
    def plan(self, ctx) -> str: ...        # dry-run 时打印该操作的计划

_REGISTRY: dict[str, type[Operation]] = {}
def register(name: str): ...               # 类装饰器，自动登记
def build_operation(name: str, cfg) -> Operation: ...
```

新增功能 = 写一个 `Operation` 子类 + `@register`，`ops/__init__.py` 里 import 即自动注册，**核心管线零改动**。

### 5.2 管线模型（pipeline-of-operations）

配置里 `pipeline` 是**有序操作列表**，取代单一 `mode`，天然支持任意组合与未来扩展：

```yaml
pipeline:
  - op: remove
    ranges: [ ... ]
  - op: split
    cut_points: [ ... ]
```

- 执行：`pipeline.run(cfg)` 依次实例化操作，上一步 `outputs` 作为下一步 `inputs`，中间产物放 `output/.work/`（完成清理，`--keep-temp` 保留）。
- **时间基准语义**：每个操作的 `ranges`/`cut_points` 是相对**该操作自己的输入**（而非原始文件）。例：`[remove, split]` 中 split 的切点相对 remove 之后的时长。文档中明确说明，避免误解。

### 5.3 媒体后端抽象（第二个扩展点）

```python
# media/base.py
class MediaBackend(ABC):
    def probe(self, path) -> MediaInfo: ...
    def list_keyframes(self, path) -> list[Keyframe]: ...
    def cut(self, src, a, b, dst) -> Path: ...
    def concat(self, files, dst) -> Path: ...
    def hash_stream(self, path, stream, algo) -> str: ...
```

`FFmpegBackend` 封装全部 subprocess 调用（唯一接触 ffmpeg 的地方，可 mock、可测试）；工厂 `get_backend(cfg)` 按 `ffmpeg.backend` 取值实例化，未来可加 PyAV 等实现。

### 5.4 配置系统（pydantic，类型化 + 可扩展）

- `config.py` 用 `yaml.safe_load` 加载后交给 pydantic 模型校验。
- 每个操作对应一个参数子模型，pipeline 用**判别联合**（`Discriminated Union` on `op` 字段）校验——新增操作只需把新子模型加入联合。
- 启动即校验：路径存在、时间格式、切点递增且在 `(0,时长)` 内、`remove` 需 `end>start` 且非空、`split` 的 `cut_points`/`parts` 二选一、`ranges` 排序合并等。

### 5.5 领域模型（`models.py`，dataclasses，与 ffmpeg 细节解耦）

- `MediaInfo`（path/format/duration/size/streams）
- `StreamInfo`（index/type/codec/width/height/fps/bitrate/sample_rate/channels）
- `Keyframe`（pts_time/pkt_pos）、`Segment`（start/end|None）

### 5.6 错误与退出码（`errors.py`）

| 异常 | 退出码 |
|---|---|
| `ConfigError`（配置/参数） | 1 |
| `MediaBackendError`（ffmpeg 失败） | 2 |
| `VerifyError`（输出校验失败） | 3 |
| 成功 | 0 |

---

## 6. 配置文件设计（`config/video_config.example.yml`）

```yaml
input:
  path: "D:/videos/my_4k.mp4"            # 必填

output:
  dir: "./output"                        # 不存在自动创建
  overwrite: true
  prefix: "part"
  name_pattern_split: "{prefix}_{index:02d}.mp4"   # part_01.mp4（补零保证分P顺序）
  name_pattern_remove: "{stem}_edited.mp4"

# 操作管线（按序执行；每个操作的参数相对其自身输入）
pipeline:
  - op: remove                           # ① 剪掉两段烂片断
    ranges:
      - { start: "0:05:00", end: "0:06:30" }
      - { start: "0:30:00", end: "0:31:20" }
    keyframe_snap_start: "before"        # 起点：before=多删 | after=少删（默认宁可多删保边界干净）
    keyframe_snap_end: "after"           # 终点：after=多删  | before=少删

  - op: split                            # ② 再分成 <16GB 的分P
    cut_points: ["0:35:00", "1:10:00"]   # 相对上一步输出；N 个 → N+1 段
    # parts: 3                           # 或用均分（与 cut_points 二选一）
    keyframe_snap: "nearest"             # nearest | before | after
    size_limit_gb: 15.5                  # 每段上限校验，超限告警

streams:
  map: []                                # 留空=复制全部流；如 ["0:v:0","0:a:0"]
  video_codec: "copy"                    # 固定 copy（零重编码）
  audio_codec: "copy"

ffmpeg:
  backend: "ffmpeg"                      # 后端名（未来可 "pyav"）
  path: "ffmpeg"                         # 可填绝对路径
  ffprobe_path: "ffprobe"
  extra_args: ["-nostdin"]

logging:
  verbose: false
```

字段速查：`input.path`；`output.{dir,overwrite,prefix,name_pattern_split,name_pattern_remove}`；`pipeline[].{op,ranges|cut_points|parts,keyframe_snap*,size_limit_gb}`；`streams.{map,video_codec,audio_codec}`；`ffmpeg.{backend,path,ffprobe_path,extra_args}`；`logging.verbose`。时间统一 `HH:MM:SS.mmm` 或纯秒。

---

## 7. CLI 接口

```
videocut -c <config.yml> [--dry-run] [--verbose] [--keep-temp]
```

| 参数 | 说明 |
|---|---|
| `-c, --config` | 必填，YAML 配置路径 |
| `-n, --dry-run` | 只校验配置 + 探测 + 打印各操作计划，不执行 ffmpeg |
| `--verbose` | 覆盖 `logging.verbose` |
| `--keep-temp` | 保留 `output/.work/` 中间文件（调试） |
| `-h, --help` | 帮助 |

---

## 8. 校验与验证（确保"画质音质不变动"）

1. **操作前** `probe()`：记录总时长、流数、各流编码/分辨率/帧率/码率、大小。
2. **split 后** 逐段 `probe()`：各段时长之和≈原时长（±0.1s）；编码/分辨率/帧率/音频编码与源**一致**；每段 <16GB（≤`size_limit_gb`）。
3. **remove 后**：`ffprobe -count_frames` 统计源与各保留段帧数，**保留帧数 = 源帧数 − 移除帧数**（关键帧边界下精确）；时长之和校验。
4. **逐字节证明（split 模式，可选）**：源与各段 `ffmpeg -i <f> -map 0:v -c copy -f hash -hash md5 -`，各段视频流 MD5 拼合 = 源（remove 因容器时间戳重写改用帧数法）。
5. **目检**：边界前后各抽 1~2 帧，确认无黑帧/花屏/音画错位。

---

## 9. 测试策略（pytest）

- `tests/conftest.py`：用 ffmpeg 合成彩色测试样片（如 8s、带 `-force_key_frames` 精确关键帧），隔离真实素材。
- 单元测试：`parse_time`、`snap`、配置校验（错误配置断言抛 `ConfigError`）。
- 集成测试：对合成样片真跑 split/remove，断言输出流属性、时长、帧数（走真实 FFmpegBackend）。
- 管线测试：`[remove, split]` 串联，断言最终段数与时长。
- 媒体后端可注入 FakeBackend，保证逻辑测试不依赖本机 ffmpeg。

---

## 10. 扩展指南（写入 README）

**新增一个操作**（以未来"压缩 compress"为例）：

1. `src/videocut/ops/compress.py` 内定义 `CompressParams(BaseModel)` 与 `CompressOp(Operation)`，`@register("compress")`。
2. `ops/__init__.py` import 该模块（自动注册）。
3. `config.py` 的管线判别联合中加入 `CompressParams`。
4. 完成——配置里直接写 `- op: compress`，管线/CLI/校验零改动。

**新增一个媒体后端**：实现 `MediaBackend` 接口 → 工厂 `get_backend` 注册名 → 配置 `ffmpeg.backend` 切换。

**新增一种输出格式 / 命名规则**：扩展 `name_pattern_*` 占位符解析。

---

## 11. 边缘情况与处理

| 情况 | 处理 |
|---|---|
| 切点附近无关键帧 | 文档明示 ±1 GOP 误差；方向可配 `before`/`after` |
| remove 区间重叠/乱序 | 自动排序 + 合并；区间覆盖整片 → 报错"无可保留内容"；保留段 <1帧 自动丢弃 |
| 非 MP4 源 | 兼容编码→无损 remux；不兼容（VP9/TrueHD 等）→ 报错不自动转换 |
| 多音轨/字幕流 | 默认 `-map 0` 全复制；可用 `streams.map` 指定 |
| VFR 可变帧率 | 流复制原样保留；B站4K整数帧率要求的二压属源文件问题 |
| remove 边界音频 | 视频帧级精确；音频拼接点可能有毫秒级极轻微瑕疵（无损方案固有代价） |
| open-GOP 偶发 1 帧闪烁 | 概率极低；切点微调 ±0.5s 重新吸附 |
| 某段仍 >16GB | 告警并建议增加/调整切点 |
| 切点=总时长/非法时间/非递增 | 配置校验直接报错 |

---

## 12. B 站投稿注意事项（写入文档）

- **分P上传**：创作中心 → 投稿 → 多P模式 → 按序上传 part_01、part_02… → 各分P独立 <16GB 即可。
- **4K规格**：H.264/H.265 + AAC + MP4 + 整数帧率 + 码率约 ≤19Mbps + Level 4.1。
- **重要预期管理**：20GB 4K 源码率大概率远超平台上限（如45分钟约59Mbps），**即使不分割上传也会被 B 站二压**。本工具保证**本地文件逐字节无损**；若追求 B 站端最高画质需另做贴合平台规格的压制（有损、CRF16–18 观感近无损）——可选后续功能，可通过扩展机制新增 `compress` 操作实现。

---

## 13. 交付物清单

**本阶段（已完成）**：
- 当前目录 `F:\Develop\video-cut` 的 **`plan.md`**（本方案文档）。

**后续实施（另行确认后）**：
- 第 3 节目录结构全部文件：`src/videocut/**`、`tests/**`、`environment.yml`、`pyproject.toml`、`config/video_config.example.yml`。
- **`README.md`**：项目简介、conda 安装、快速开始（split/remove/组合三例）、配置参考、CLI、扩展指南、FAQ。

---

## 14. 实施步骤（后续）

1. `conda env create -f environment.yml`；`ffmpeg -version` 验证。
2. 搭建骨架：`pyproject.toml`、包结构、错误模型、`cli.py` 空壳。
3. `media/` 后端层 + `models.py`（含单测）。
4. `config.py` 配置模型与校验（含单测）。
5. `ops/remove` 与 `ops/split` + `pipeline.py` 编排。
6. 合成样片跑三种管线（split / remove / [remove,split]）全量校验。
7. 写 `README.md`；用户用真实配置试跑；处理 20GB 原片并分P上传。
