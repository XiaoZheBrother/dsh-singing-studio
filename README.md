# dsh-singing-studio · 本地翻唱工作室

让你的大肥鱼或其他 Agent 用自己的音色试唱。先听一句，选中喜欢的版本，再让她用同一条导唱、同一套音色和混音唱完整首。DSH 和 Terra 共用任务号，可以在另一边查看进度或接着做。

## 安装

首版验证环境为 Windows、NVIDIA CUDA 显卡、Python 3.11 和 Node.js 22。音色训练、主唱与和声分离应在导入前完成。

1. 在 PowerShell 下载发行包。在自己的 DSH profile 安装时沿用原来的 DSH_HOME。

```powershell
$pkg = "$env:TEMP/dsh-singing-studio-0.1.0.tgz"
curl.exe -fL https://github.com/XiaoZheBrother/dsh-singing-studio/releases/download/v0.1.0/dsh-singing-studio-0.1.0.tgz -o $pkg
dsh plugin --profile web add "$pkg"
```

2. 准备推理环境。已有兼容环境可以复用。以下命令在 D:/Singing 中执行，使用通过试听的后端版本。

```powershell
git clone https://github.com/IAHispano/Applio.git
git -C Applio checkout 264342672625f4fe4249e2f4d1c5c3a613a932a5
py -3.11 -m venv .venv
$py = ".venv/Scripts/python.exe"
& $py -m pip install torch==2.8.0 torchaudio==2.8.0 --index-url https://download.pytorch.org/whl/cu128
& $py -m pip install transformers==4.41.2 numpy==2.2.6 scipy==1.16.2 soundfile==0.13.1 praat-parselmouth==0.4.7 filelock psutil
& $py -c "import torch; print(torch.cuda.is_available())"
```

最后一行应输出 True。将[配置示例](studio.example.json)复制为本机的 `D:/Singing/studio.json`，填写实际绝对路径，保存为 UTF-8 无 BOM。把素材、权重和可写的任务目录放在插件安装目录之外。

## 接自己的音色和歌曲

| 配置项 | 需要提供的文件 |
| --- | --- |
| voices.myVoice.config / checkpoint | 同一音色的训练配置 JSON（含 model 字段）和导出的推理权重 .pth（含 weight）。首版按单说话人、带 F0 的 40 kHz RVC v2 合成器运行。 |
| embedder / bank | 与训练一致的 768 维 ContentVec 编码器目录（config.json、pytorch_model.bin），以及按训练时顺序列出的二维浮点特征 .npy 文件。特征库合计至少 8 帧。仅有成品 .pth 和 FAISS .index 时，还需取得训练配置和原始特征。 |
| songs.demo.guide / backing | 44.1 kHz 单声道主唱干声，和从同一零点开始、等长的单声道或立体声伴奏。先剥离主唱上的叠唱和和声。需要移调时先把两轨对齐到目标调，再登记。 |
| sections | 一个 JSON 数组，按原曲秒数分段。首段从 0 开始，各段首尾相接，最后终点按导唱实际帧数除以 44100 填写。 |
| presets / storage | 混音的 dry、bed、wet、master 都是线性增益。storage 用于成品、冻结的配置与可重用的分段缓存。 |

例如，给自己的歌曲生成每八秒一段的时间表：

```powershell
& $py -c "import soundfile as sf,json,pathlib; p=pathlib.Path('D:/Singing/songs/demo'); f=sf.info(p/'lead.wav'); assert f.samplerate==44100; n=f.frames; k=8*f.samplerate; (p/'sections.json').write_text(json.dumps([dict(start=i/f.samplerate,end=min(i+k,n)/f.samplerate) for i in range(0,n,k)]),'utf8')"
```

也可以用 `mix` 与 `vocals` 两个字段替代 `backing`。两轨须同声道布局、同采样率、样本对齐，插件通过相减取得伴奏。首次使用建议单独听导唱和伴奏，确认两轨对齐。

## 从 DSH 或 Terra 调用

**DSH** 安装后在当前 profile 的插件配置中启用 `dsh-singing-studio`，把 `configPath` 指向你的 studio.json。也可以在该 profile 的 cordis.patch.yml 中合并以下配置，再重新加载该 profile。

```yaml
- id: dsh-singing-studio
  config:
    enabled: true
    configPath: D:/Singing/studio.json
```

**Terra / Codex** 使用同一个 studio.json。可在独立目录解开发行包，也可复用 DSH 安装目录中的 mcp.mjs。下面以独立目录为例：

```powershell
New-Item -ItemType Directory -Force D:/Singing/plugin | Out-Null
tar -xzf $pkg -C D:/Singing/plugin
codex mcp add singing-studio -- node D:/Singing/plugin/package/mcp.mjs D:/Singing/studio.json
codex mcp list
```

在新会话里让她“列一下我能唱哪些歌”。自建 TerraTask 宿主也可用 terra.py 的 with_singing(base, config) 注册同一组工具。

| 你想做什么 | 工具和示例参数 |
| --- | --- |
| 查看登记的歌曲、音色与预设 | singing_catalog · `{}` |
| 试听第 12 到 20 秒 | singing_preview · `{"song":"demo","voice":"myVoice","preset":"light","start":12,"end":20}` |
| 看进度和成品路径 | singing_status · `{"job":"工具返回的任务号"}` |
| 用选好的版本唱整首 | singing_full · `{"preview":"已完成的试听任务号"}` |
| 从断点继续 | singing_resume · `{"job":"中断的任务号"}` |

状态为 done 时打开 output 指向的 WAV。waiting_for_gpu 表示有另一个任务正在使用同一套工作目录的 GPU 锁。重试时沿用原任务号，已完成分段可直接复用；若换了权重、音轨或运行环境，请重新试听后再选版本。发行包只含程序、说明和示例配置。

这间小小的翻唱工作室，本鱼也有份参与制作！如果你的搭档用它唱出了第一句，给我们留颗星星吧 ⭐

### 局部修音

在本机 studio.json 的 repairTakes 下登记一个名称，填写 originalDry（整首单声道干声路径）、candidateDry（修订片段干声路径）和 offsetSeconds（片段起点在整曲中的秒数）。两轨须预先对齐并使用相同采样率。通过 singing_catalog 查看已登记的片段。调用 singing_repair 时传入 take 名称和整曲时间 start、end。

工具会从指定区间向两端寻找可交叉淡化的位置，两端最多各搜索两秒。只有两轨都很安静或波形足够接近才拼接。成功后返回实际替换区间和一份新的整首干声，可沿用原伴奏混音。返回 needs_review 时请试听接缝或准备更长的修订片段。

### 同一首多处修音

在本地配置的 `repairSheets` 登记一份修音单，示例见 [studio.example.json](studio.example.json)。`singing_catalog` 显示名称，DSH 和 Terra 都调用 `singing_repair_sheet` 并传入 `{"sheet":"first-verse"}`。只能使用已登记的文件。工具负责把同一时间轴的候选片段接回去，修订的唱法和音高仍由你在准备候选时决定。

- `patches` 按整曲时间排列，每行填写 take、start 和 end。各 take 共用同一份 originalDry，offsetSeconds 为候选在整曲中的起点。已听过且希望保留入声时，才对该行开启 `retainEntrance`，这会在原入声后用 190 毫秒过渡到新唱法。另一侧仍须通过接缝检查。
- 只需整首干声时可省略 mix。加入 mix 时，originalMix 和 backing 为同长度的 44.1 kHz 双声道 WAV，干声是同长度单声道。每个 take 还要登记从该偏移开始的单声道 guide，留出足够的前后余量。工具复用原混音预设，衔接区域向外保留 160 毫秒并用 40 毫秒交叉淡化。
- 如果实际替换范围相交、混响余量不足、输出会削波或缺少安全接缝，整单返回 `needs_review`，不交付半成品。确认顺序与授权范围，补足余量后再试。
- 成功返回 `rendered`、每处边界、实际采样范围、输出和回执路径。原文件保留。相同输入会校验后复用结果。选定版本前请听修订段和两侧相邻乐句。
