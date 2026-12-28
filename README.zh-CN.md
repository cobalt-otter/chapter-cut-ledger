# chapter-cut-ledger · 剪辑后章节核对

[English](README.md) · [现有工具对照](PRIOR-ART.md) · [MITNC-1.0 许可证](LICENSE)

成片总长对得上，章节仍可能错位。提供原章节起点、按源时间排列的保留区间和成片时长，就能查到每一章去向。再提供成片的 ffprobe 清单，还能逐项核对实际起止时间和标题。

## 快速上手

在仓库根目录运行，需要 Python 3.9 或更新版本。无需安装第三方包，运行时离线，只读文本输入。每个选项只传一次。每次为 `--out` 选择一个尚不存在的目录，父目录需已存在。以下数据全部为合成样例。

```sh
python3 -m chapter_cut_ledger --chapters examples/chapters.csv --keep examples/keep.csv --probe examples/matched.json --out review-ok
python3 -m chapter_cut_ledger --chapters examples/chapters.csv --keep examples/keep.csv --probe examples/shifted.json --out review-late
```

第一条返回 **0**。第二条故意演示错位，返回 **1**。两份清单总长都是 9 秒，第二份把第 2 章结束和第 3 章开始从 3,500 毫秒移到了 3,625 毫秒。打开 `review-late/ledger.json` 可查看两项差异。两个目录中的 `chapters.ffmeta` 应完全相同。

只有实测总时长时，改用下列命令。此时只核对时长并推算章节，`chapters_match` 为 `null`，表示未检查成片里的章节。

```sh
python3 -m chapter_cut_ledger --chapters examples/chapters.csv --keep examples/keep.csv --duration-ms 9000 --out review-length
```

已安装软件包时，可用 `chapter-cut-ledger` 代替 `python3 -m chapter_cut_ledger`。运行 `chapter-cut-ledger --help` 可以查看三秒钟的完整 CSV 示例，无需仓库样例。

## 输入与单位

- [原章节 CSV](examples/chapters.csv) 的表头为 `start_ms,title`。第一章从 0 开始，起点按非递减顺序排列。下一章起点即本章终点，末章延续至最后一段保留内容结束。同一起点取最后一行，起点不同的同名章节各自保留。
- [保留区间 CSV](examples/keep.csv) 的表头为 `start_ms,end_ms`。填写源时间轴上**要保留的内容**，至少一段，左闭右开，长度为正，按顺序排列。可以首尾相接，禁止交叠。请先把删除列表换算成保留区间。
- 两份 CSV 均采用 UTF-8，允许 BOM。含逗号或双引号的标题需要用双引号包裹，内部双引号写两次。例如 `0,"Demo, ""A"""` 表示起点为 0、标题为 `Demo, "A"`。标题首尾空格有意义。拒绝空白标题、换行、ASCII 控制字符和末尾反斜杠，避免 [FFmpeg 读取时吞掉下一行](PRIOR-ART.md)。内部的反斜杠、等号、分号和井号会自动转义。
- CSV 时间和命令行时间均为**整数毫秒**，只用 ASCII 数字，不加空格、符号或小数。时间、时间基分子分母和换算后的毫秒值上限为 2⁶³ − 1。总时长必须为正。
- `--duration-ms` 与 [`--probe`](examples/matched.json) 二选一。后者读取 UTF-8 或带 BOM 的 UTF-16 JSON，`format.duration` 为十进制秒数字符串，`chapters` 为数组，空数组表示成片没有章节。每项需要整数刻度 `0 <= start < end` 和正有理数 `time_base`。若无 `tags.title`，报告会标出标题差异。
- 每个时间点按原始刻度乘时间基换算，精确计算后只舍入一次，取最近毫秒，正好半毫秒向上取整。8.9995 秒得到 9,000 毫秒。忽略重复的 `start_time` 和 `end_time` 字符串。
- `--tolerance-ms` 默认为 0，仅用于总长，允许差值的绝对值恰好等于容差。即使设为 125，样例中的内部错位仍会报出。

若已安装 [ffprobe](https://ffmpeg.org/ffprobe.html)，可另行从本地成片提取清单。以下 POSIX shell 示例会拒绝覆盖已有的普通文件。提供给工具的 JSON 中可能含文件名等信息，请注意分享范围。

```sh
(set -C && ffprobe -v error -show_format -show_chapters -of json export.mkv > probe.json)
```

核对 **M4A 中的 AAC 音频**时，请把流信息一起导出。例如音频在 2.75 秒结束，章节轨仍可能让容器总长显示为 3 秒。

```sh
(set -C && ffprobe -v error -show_format -show_chapters -show_streams -of json export.m4a > probe.json)
```

当清单带有 M4A 品牌标记、列出全部流，且只有一条从零开始、时间刻度有效的 AAC 音轨和可选的数据轨时，报告会增加 `checks.aac_reaches_final_chapter`。如果音轨在预期末章起点或更早结束，该项为 `false`，即使总长在容差内也会返回 1 且不生成章节文件。`duration.last_aac_ms` 表示音轨覆盖的最后一个毫秒区间的起点。超过末章起点一个采样点也算覆盖。此检查仅核对时间范围。探测报告缺少必要信息时，仍只核对容器总长和章节表。

## 怎样复核一处并列

每个起点映射到它之前累计保留的毫秒数。数据行从 1 编号，不计表头。示例中第 3、4、5 行都映射到 3,500 毫秒。

| 原始行 | 原因 | 处理 |
| --- | --- | --- |
| 3 · Ad break | [4000, 5200) 已整段剪掉 | `dropped / fully_cut` |
| 4 · Early draft | 与第 5 行同起点，自己没有时长 | `dropped / duplicate_start` |
| 5 · Demo | 起点被剪掉，但 [6000, 7500) 和 [8000, 9000) 仍在 | `carried`，合为成片 [3500, 6000) |

第 5 行是该组唯一有保留内容的行。第 7、8 行都映射到成片终点 9,000 毫秒，后面没有可保留的内容。原起点仍在保留区间内的章节标为 `kept`。

`ledger.json` 保存输入原始字节的 SHA-256、核对参数和规则。报告含章节标题，不写入输入路径和运行时间。

| 字段 | 复核内容 |
| --- | --- |
| `keeps`、`rows`、`pieces` | 每段和每章在源时间轴与计划成片中的位置，以及组成各章的实际片段。 |
| `groups` | 落在相同位置的原始行号与唯一保留行。没有内容时 `winner_id` 为 `null`。 |
| `duration`、`checks`、`expected` | 时长差为实测减计划。容差内且末章仍有正时长时，仅把预期末章终点调整为实测总长。原始计划仍保留在 `rows`。 |
| `observed`、`comparisons` | 按成片顺序逐项比较标题和起止毫秒数。只要两侧该序号位置都存在，就报告实测减预期的起止偏差（含标题不一致时）；仅 `missing`（缺失）或 `extra`（多余）位置为 `null`。中途插入一章可能导致后续多项不同，工具不会猜测标题对应关系。 |

## 退出码与结果

| 退出码 | 判定 | 文件 |
| --- | --- | --- |
| 0 | 所请求的检查均通过 | `ledger.json` 和 `chapters.ffmeta` |
| 1 | 时长可用，成片章节有差异 | 两份文件都保留，章节文件供人工确认后修正。 |
| 1 | 总长超差、末章会消失或已确认 AAC 音轨未延伸到末章 | 仅保留核对记录，仍按计划时间轴对比。 |
| 2 | 参数、输入、路径冲突或读写有误 | 查看标准错误，解决问题后重试。 |
| 130 | 按下了 Ctrl-C | 先检查是否已写完，重试时使用新的目录名。 |

报告会先在输出父目录内暂存，写完后再将整组文件移到指定位置。强制终止可能留下隐藏的 `.chapter-cut-ledger-*` 临时目录，请忽略其中的未完成文件。遇到 CSV 引号错误时，按提示检查该行。时长超差时，先确认 `--keep` 填的是保留段和整数毫秒。

FFmetadata 使用 `TIMEBASE=1/1000` 和排他终点。工具不会改写媒体或字幕。只支持单一素材、常速、按原顺序硬切，且成片从零开始。无法验证源文件末尾是否早于最后保留点，也无法从时长或元数据推断画面、声音和实际切点是否一致。不支持重排、转场、插入片段、变速、嵌套章节或直接解析 EDL。

运行 `python3 -B -m unittest discover -v` 可复核测试。缺少对应的 FFmpeg 工具时会跳过外部回读测试。实测版本和未测平台见[验收说明](VERIFICATION.md)。

## 脚本读取 `--json` 与输入上限

需要机器读取结果时加 `--json`：工具照常写入全新的 `--out` 目录（`ledger.json`，以及时长检查通过时的 `chapters.ffmeta`），并在写盘成功后仅向标准输出打印一份 JSON。该 JSON 解析后与磁盘上的 `ledger.json` 对象完全一致。退出码含义不变：全部通过为 0，时长或章节不符为 1，参数、输入或读写错误为 2（退出 2 时标准输出为空）。`--json` 同样只能传一次。
