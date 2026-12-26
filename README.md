<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/art/night.webp">
  <img width="100%" src="docs/art/day.webp" alt="大肥鱼翻唱工作室 · 先唱一句，听听像不像我？">
</picture>

# 大肥鱼翻唱工作室

让大肥鱼或你的 Agent 用自己的 RVC 音色翻唱。先挑一句试听，满意后沿用这版音色和混音唱完整首。DSH 和 Codex 共用配置与任务目录，换一边也能接着做。

**[准备素材](#准备素材)**　·　[试听到成曲](#试听到成曲)　·　[DSH 与 Codex 接入](docs/setup.md#从-dsh-或-codex-调用)　·　[配置示例](studio.example.json)　·　[npm 0.2.1](https://www.npmjs.com/package/@xiaozhebrother/dsh-singing-studio)

## 准备素材

- **音色**需要 RVC v2 权重、训练配置、ContentVec 和原始特征。仅有 `.pth` 和 `.index` 还不够。
- **歌曲**需要从同一时刻开始的主唱干声与伴奏，采样率为 44.1 kHz。先分离叠唱和和声。
- **环境**已验证 Windows、NVIDIA CUDA、Python 3.11 和 Node.js 22。按[安装指南](docs/setup.md)配置 `studio.json`，在 DSH 中启用插件，或通过 MCP 接入 Codex。

在 DeepSeek Harness（DSH）的 `web` 环境中安装插件。

```powershell
dsh plugin --profile web add "@xiaozhebrother/dsh-singing-studio@0.2.1"
```

> 从旧版迁移时，先等任务结束，停用并移除同一 profile 中的无作用域旧包。沿用原来的 `DSH_HOME` 和数据目录，避免重复加载。

插件代码采用 [MIT 许可证](LICENSE)。请自备已获授权的素材。音色、歌曲、模型和任务文件都留在本机，不随发行包分发。

## 试听到成曲

> 先列一下我能用的歌和音色。用我的声音试唱第 12 到 20 秒，先给我听，不做整首。

| 想做什么 | 调用哪个工具 |
| --- | --- |
| 选歌、选音色、试听 | `singing_catalog` → `singing_preview` |
| 沿用试听版制作整首 | `singing_full`，传入已完成的试听任务号 |
| 查进度、从断点继续 | `singing_status`、`singing_resume` |
| 只替换一句或一次修多处 | `singing_repair`、`singing_repair_sheet` |

[局部修音](docs/setup.md#局部修音)返回 `rendered` 后试听接缝。遇到 `needs_review` 先看原因再调整区间。原文件保留。

## 给 Agent 的入口

先用 `singing_catalog` 核对歌曲、音色和预设。把下面的示例 ID 换成清单里的实际值，再将参数交给 `singing_preview`。

```json
{"song":"demo","voice":"myVoice","preset":"light","start":12,"end":20}
```

用 `singing_status` 查任务号对应的结果。`waiting_for_gpu` 表示正在排队，等到 `done` 再打开 `output` 指向的 WAV。选定版本后，将试听任务号作为 `preview` 传给 `singing_full`。换过权重、音轨或运行环境时，先重新试听。

---

**大肥鱼实验室**　[工作台](https://github.com/XiaoZheBrother/dsh-bilibili-dafeiyu) · [成长](https://github.com/XiaoZheBrother/dsh-agent-growth) · [游戏](https://github.com/XiaoZheBrother/dsh-game-agent) · [直播](https://github.com/XiaoZheBrother/dsh-live-studio) · [陪看](https://github.com/XiaoZheBrother/dsh-reaction-studio)

> 这间翻唱工作室，本鱼也有份参与制作！如果你的搭档用它唱出了第一句，给我们留颗星星吧 ⭐
