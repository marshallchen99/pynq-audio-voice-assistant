# ============================================================================
# 文件: tools/gen_tts.ps1
# 用法: .\tools\gen_tts.ps1 [-Out path\to\test_result.wav]
# 用途: 用 Windows TTS (Huihui 中文女声) 生成 "测试结果" 的 WAV
#
# !! 关键 !! 用 [char] 码点构造中文字符串, 不在源码里直接写汉字.
# 原因: Windows PowerShell 5 没 BOM 时会按系统代码页 (CN 系统是 GBK/CP936)
#       读 .ps1 文件. 我们的源文件是 UTF-8, 直接写 "测试结果" 会被误解码成
#       GBK 的 "娴嬭瘯缁撴灉" (TTS 念 xian-nai-cu-zi-dun-yong, 完全错乱).
#       用 Unicode 码点 ([char]0x6D4B 等) 在 ASCII 安全区构造, 不论文件编码
#       结果都正确.
# ============================================================================
param([string]$Out = (Join-Path $PSScriptRoot 'test_result.wav'))

Add-Type -AssemblyName System.Speech

# 测=U+6D4B 试=U+8BD5 结=U+7ED3 果=U+679C
$char_ce  = [char]0x6D4B
$char_shi = [char]0x8BD5
$char_jie = [char]0x7ED3
$char_guo = [char]0x679C
$word     = [string]$char_ce + $char_shi + $char_jie + $char_guo
$sentence = $word + ', ' + $word + ', ' + $word

Write-Host ('Sentence (Unicode codepoints): ' + $sentence)

$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$synth.SelectVoice('Microsoft Huihui Desktop')
$synth.Rate = -2

$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(
    16000,
    [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
    [System.Speech.AudioFormat.AudioChannel]::Mono
)

$out = $Out
$synth.SetOutputToWaveFile($out, $fmt)
$synth.Speak($sentence)
$synth.Dispose()

Write-Host ('Generated: ' + $out)
