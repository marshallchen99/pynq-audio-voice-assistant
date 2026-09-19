#!/opt/python3.6/bin/python3.6
"""诊断 mic 数据问题 - 检查原始 PDM 数据."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from load_overlay_pynq2 import load_audio_dma_overlay
from audio_dma_driver import MicCapture
import numpy as np

# 加载 overlay
print("Loading overlay...")
overlay = load_audio_dma_overlay('audio_dma.bit')
mic = MicCapture(overlay.dma_rx)

print("\n开始诊断 mic 数据...")
print("=" * 60)

# 录 10 个 chunk
MIC_BUF_WORDS = 8192
mic.start(buf_words=MIC_BUF_WORDS, n_buffers=4)

chunks = []
for i in range(10):
    chunk = mic.read_chunk()
    chunks.append(chunk)
    
    # 分析这个 chunk
    unique_values = np.unique(chunk)
    most_common = np.bincount(chunk.astype(np.uint16)).argmax()
    
    print("\n[Chunk {}]".format(i))
    print("  长度: {}".format(len(chunk)))
    print("  唯一值数量: {}".format(len(unique_values)))
    print("  最常见值: 0x{:04X} ({})".format(most_common, most_common))
    print("  前 10 个值: {}".format([hex(x) for x in chunk[:10]]))
    
    # 检查是否全是相同值
    if len(unique_values) == 1:
        print("  ✗ 警告: 所有值都相同！")
    
    # 检查是否是简单重复模式
    if len(chunk) >= 4:
        pattern = chunk[:4]
        is_repeating = True
        for j in range(4, len(chunk), 4):
            if not np.array_equal(chunk[j:j+4], pattern):
                is_repeating = False
                break
        if is_repeating:
            print("  ✗ 警告: 检测到 4 字重复模式: {}".format([hex(x) for x in pattern]))

mic.stop()

# 统计所有 chunk
all_data = np.concatenate(chunks)
print("\n" + "=" * 60)
print("总体统计 ({} 个字):".format(len(all_data)))
print("  唯一值数量: {}".format(len(np.unique(all_data))))
print("  最小值: 0x{:04X}".format(np.min(all_data)))
print("  最大值: 0x{:04X}".format(np.max(all_data)))
print("  平均值: {:.1f}".format(np.mean(all_data)))

# 检查 bit 分布
bit_counts = np.zeros(16, dtype=int)
for val in all_data[:1000]:  # 只检查前 1000 个
    for bit in range(16):
        if val & (1 << bit):
            bit_counts[bit] += 1

print("\nBit 分布 (前 1000 个字):")
for bit in range(16):
    print("  Bit {:2d}: {} / 1000 ({:.1f}%)".format(
        bit, bit_counts[bit], bit_counts[bit] / 10.0))

# 检查是否是时钟信号
# 如果是 2 MHz 时钟，每 16 bit 应该有规律的 0101... 或 1010... 模式
print("\n检查是否是时钟信号:")
clock_like = 0
for val in all_data[:100]:
    # 0x5555 = 0101010101010101
    # 0xAAAA = 1010101010101010
    if val == 0x5555 or val == 0xAAAA:
        clock_like += 1

if clock_like > 50:
    print("  ✗ 警告: 检测到类似时钟的模式 ({}/100)".format(clock_like))
    print("  可能原因: pdm_data 和 pdm_clk 信号接反了")
else:
    print("  ✓ 不像时钟信号")

print("\n" + "=" * 60)
print("诊断完成")
