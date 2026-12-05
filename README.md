# dsh-singing-studio

本地导唱翻唱工具。DSH 原生工具和 Terra 的 stdio MCP 共用版本库、任务和 GPU 工作锁。当前支持 Windows、CUDA、44.1 kHz 的单声道主唱和对齐的伴奏。可直接提供伴奏，或用同一混音减去对应的全人声 stem。分轨、训练音色和发布由调用方另外完成。

先用 singing_catalog 找到歌曲、音色和混音预设。用 singing_preview 传入 song、voice、preset、start、end，按原曲秒数试听。用 singing_status 查看 job，直到返回 done 和 output。选好后把试听 job 传给 singing_full 的 preview 参数。失败或工作进程中断时，调用 singing_resume 并传原 job，再用 status 查进度。

本机配置的顶层字段为 python、pythonPaths、storage、songs、voices、presets。song 包含 guide、backing（或 mix 与 vocals）、sections。sections 是连续的 start/end 秒数列表，覆盖整首。voice 包含本机 Applio 路径 applio、模型 config、checkpoint、内容编码器目录 embedder 和按原训练顺序排列的特征文件数组 bank。preset 使用固定线性增益 dry、bed、wet、master 和可选的动态补偿参考 median（dB）。素材、音色和配置不进安装包。登记资源的文件内容变化时应重新试听。

DSH 将本包加入 profile bundles 并设置 enabled 和 configPath。Terra 可用 node mcp.mjs <本地配置绝对路径> 注册 MCP，也可在已有 TerraTask 上使用 terra.py 的 with_singing。推理依赖由配置的 Python 提供，包括 torch/CUDA、transformers、praat-parselmouth、scipy、numpy、soundfile、filelock、psutil 及本机 Applio 后端。

同一版的导唱、音色、混音和渲染算法有指纹。中间段落完成后原子写入，局部试听和整首共享分段，并使用同一混音参数。status 中 completed 是本次输出已经拼好的段数。音色模型或源文件被替换后，旧版任务会报错，避免混用两个版本。
