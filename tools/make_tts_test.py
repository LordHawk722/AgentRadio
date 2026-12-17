"""开发工具：用 Windows 自带中文 TTS 生成 ASR 测试音频（工程自测用）。

用法: .venv/Scripts/python.exe tools/make_tts_test.py [输出路径]
再: .venv/Scripts/python.exe -c "from agentradio.transcribe import *; ..."
注意：此音频仅用于验证转写引擎，绝不进入系统数据。
"""
import subprocess
import sys
from pathlib import Path

OUT = sys.argv[1] if len(sys.argv) > 1 else "data/audio/tts_test.wav"
Path(OUT).parent.mkdir(parents=True, exist_ok=True)

PS = r"""
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voices = $s.GetInstalledVoices() | ForEach-Object { $_.VoiceInfo.Name }
Write-Output ("voices: " + ($voices -join ' | '))
$s.SelectVoice('Microsoft Huihui Desktop')
$s.Rate = -1
$s.SetOutputToWaveFile('%OUT%')
$s.Speak('CQ CQ CQ 这里是测试电台，正在验证语音转写引擎，收到请回答。现在是北京时间下午六点整，频率十四兆两百五十千赫兹。')
$s.Dispose()
"""
subprocess.run(["powershell", "-NoProfile", "-Command", PS.replace("%OUT%", OUT.replace("\\", "\\\\"))],
               check=True)
print("已生成:", OUT)
