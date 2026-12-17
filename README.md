# NTEUID

<p align="center">
  <a href="https://github.com/tyql688/NTEUID"><img src="ICON.png" width="256" height="256" alt="NTEUID"></a>
</p>
<h1 align="center">NTEUID 0.1.0</h1>
<h4 align = "center">🚧支持OneBot(QQ)、QQ频道、微信、开黑啦、Telegram的异环插件🚧</h4>
<div align="center">
  <a href="https://docs.sayu-bot.com/" target="_blank">安装文档</a> &nbsp; · &nbsp;
  <a href="https://github.com/Genshin-bots/gsuid_core" target="_blank">gsuid_core</a> &nbsp; · &nbsp;
  <a href="NTEUID/scoring/README.md">评分系统与评分包</a>
</div>

## 丨安装提醒

> **注意：该插件为 [早柚核心(gsuid_core)](https://github.com/Genshin-bots/gsuid_core) 的扩展，具体安装方式可参考上方安装文档**
>
> **运行环境要求 Python `3.11+`**
>
> **如果已经是最新版本的 `gsuid_core`，可以直接对 bot 发送 `core安装插件NTEUID`，然后重启 Core 以应用安装**
>
> 首次使用登录功能前，请确认 Core 的 Web 服务可以被浏览器访问
>
> 如需手动指定登录地址，可在配置中填写 `NTELoginUrl`
>
> 🚧 插件仍在持续完善中 🚧
>
> 交流反馈群 662548513
>
> ✨ 如果需要添加其他异环相关功能欢迎在 issues 中提出 ✨

## 丨自定义资源

自定义资源保存在 gsuid_core 根目录的 `data/NTEUID/custom/`。

- 自定义攻略图：`data/NTEUID/custom/guide/<攻略作者>/`
  - 目录结构与资源仓的 `resource/guide/` 一致。
  - 图片文件名需要包含标准角色名，例如 `早雾.webp`、`早雾_配装.webp`。
  - `NTEGuide` 选择 `all` 时，会与资源仓攻略一起读取；同名作者的图片合并显示。
- 自定义面板图：`data/NTEUID/custom/panel/<角色 ID>/`
  - 推荐使用 `上传<角色名>面板图` 命令管理，插件会按角色 ID 分目录并保存为 WebP。
  - 一个角色有多张面板图时，角色详情卡会随机选取一张。

## 丨使用限制

> [!CAUTION]
> 本项目内的所有模板文件，以及任何用于 UI 渲染的相关资源，**未经原作者书面授权，不得以任何形式拷贝、二次修改或重新发布**。该限制涵盖但不局限于以下场景：
>
> - 上传至公开仓库或个人网站托管
> - 转载、二次散布或在社群中分享原始 / 修改版文件
> - 打包或内嵌进其他插件、应用、项目使用
>
> 如需取得授权，请联系 [Wuyi 无疑](https://github.com/KimigaiiWuyi)。

## 丨其他

- 本项目仅供学习使用，请勿用于商业用途
- [GPL-3.0 License](LICENSE)

## 丨致谢

- [Wuyi 无疑](https://github.com/KimigaiiWuyi)
- [gsuid_core](https://github.com/Genshin-bots/gsuid_core)
- [NTE DPS Toolkit](https://github.com/NTE-tools/nte-dps-toolkit) 提供了逐击战报格式、伤害效果和技能归属的参考。

## 丨攻略组

- [零号攻略组](https://space.bilibili.com/3546897499294077)
