# Where this check fits

Reviewed on 2026-12-12 using public documentation, source and issue reports. The comparison covers the linked workflows only. Other tools and private scripts may exist. The linked projects were not benchmarked or installed for this review.

## The handoff

A recording has already been edited by someone else. The reviewer receives the original chapter starts, several retained ranges in the source clock and a duration or an exported chapter listing. They need to answer three questions together.

1. At a join, which of several source boundaries still has playable material? Can the reviewer see the original intervals behind every answer, including the discarded ones?
2. Does the measured length agree with the summed keeps, and would changing the last end produce a valid chapter?
3. Even if the length agrees, does the delivered list match every predicted start, end and title?

The last question needs the delivered list. A duration alone cannot answer it. This package takes metadata only and produces a review record plus a conditional correction file.

## What to reuse

| Existing work | Use it for | Remaining review step |
| --- | --- | --- |
| [LosslessCut features](https://github.com/mifi/lossless-cut/blob/master/docs/features.md) and [cut accuracy notes](https://github.com/mifi/lossless-cut/blob/master/docs/troubleshooting.md) | Import chapters and edit lists, cut or merge, and generate chapters from segments. | Compare an already delivered chapter table to the original chapter spans across multiple joins. [Issue 2646](https://github.com/mifi/lossless-cut/issues/2646) describes a timing discrepancy reported by a user. It does not establish a defect in current versions. |
| [FFmpeg metadata format](https://github.com/FFmpeg/FFmpeg/blob/master/doc/metadata.texi), [chapter mapping](https://ffmpeg.org/ffmpeg.html#Advanced-options) and [ffprobe](https://ffmpeg.org/ffprobe.html) | Read, write, map and inspect chapter metadata. | Supply the edit intent and the rules for ambiguous joins. The ledger uses the existing formats. It rejects source titles ending in a backslash because the [FFmetadata reader](https://github.com/FFmpeg/FFmpeg/blob/master/libavformat/ffmetadec.c) can treat the following newline as escaped. |
| [ChapterTool](https://github.com/tautcony/ChapterTool), [MKVToolNix chapter editor](https://mkvtoolnix.download/doc/mkvtoolnix-gui.html) and [mkvmerge](https://mkvtoolnix.download/doc/mkvmerge.html) | Author and convert chapter lists, edit timestamps or use a global delay and scale with `--chapter-sync`. | A single shift or scale cannot explain several disjoint removals. A reviewer still needs to identify every discarded row. |
| [MarkersToChapters](https://github.com/SylvainKlein/MarkersToChapters) and [comchap / comcut](https://github.com/BrettSheleski/comchap) | Convert Resolve marker EDLs to chapter text, or mark/remove commercials identified by Comskip. | EDL entries can mean markers, cuts or commercials. This CLI takes explicitly retained spans only. |
| [CodeRefinery ffmpeg-editlist](https://github.com/coderefinery/ffmpeg-editlist) | Map source table-of-contents times while assembling a video from a YAML edit list. | The mapping already exists. The handoff here starts after assembly and preserves a decision for each input row even if it has no output. |
| [yt-dlp ModifyChaptersPP](https://github.com/yt-dlp/yt-dlp/blob/master/yt_dlp/postprocessor/modify_chapters.py) | Recalculate chapters around removals and check durations in a download and postprocessing workflow. | Check an independent export from another editor, including same-length internal drift, without initiating a download or a cut. |
| [Debuly single-trim example](https://debuly.com/blog/ffmpeg-rebase-chapters-after-trim) | Intersect chapter intervals with one excerpt and verify the result with ffprobe. | Extend the check to a list of keeps, coincident projections, split chapters and explicit reasons for losses. |

## A testable difference

Run both [quick starts](README.md#quick-start) with the same eight original rows and four keeps. At 3,500 ms three source rows share one projected boundary. Only row 5 has material left. Its two surviving pieces can be traced to keeps 2 and 3. Both exports report 9,000 ms, yet one moves that boundary to 3,625 ms. The two neighboring chapter comparisons must fail on that export, with no change in the duration verdict. A third run with a measured length of 9,001 ms and zero tolerance must keep the evidence and withhold the correction.

Within the reviewed material I did not find a single documented command providing that combination. For editing, EDL interpretation, subtitle handling or muxing, use the tools above.

## 中文摘要

已有工具能在剪辑时重排章节、按时间偏移调整章节，或把 EDL 标记转成目录。这里处理交付后的复核。示例中三个原始起点折叠到成片的 3,500 毫秒，只有第 5 行仍有内容。两份成片清单的总长都为 9 秒，其中一份把内部边界移到了 3,625 毫秒。逐行证据能解释保留了谁、丢弃了谁，以及哪两个相邻章节受影响。只给总时长时，工具会将成片章节核对标为未执行。
