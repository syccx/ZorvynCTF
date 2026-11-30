# WP 模式与解题证据

题目详情页的 WP 面板提供三种生成模式：`submit` 为赛事提交版（默认），`rookie` 为内部教学版，`both` 分别调用模型生成两篇。两版独立保存，重新生成其中一版不覆盖另一版。历史单篇 WP 会在服务启动时迁移为 `rookie`；如果默认提交版尚未生成，切换「内部教学版」即可阅读历史内容。

两份完整写作规则作为包内资源保存于 `zorvyn/server/writeup_skills/`，内容与升级包一致。生成继续使用已配置的 Worker 模型；没有可用模型或调用失败时，输出会明确标注为证据摘录，不会补造完整解题过程。

## 证据从哪里来

Bootstrap 和 Explore 会收到专属证据工具及任务目录，记录有效步骤、实际命令与关键回显、原样 EXP 和截图清单。截图节点为初始侦察 `init`、漏洞验证 `trigger`、获取 Flag `flag`。终端图通过 `freeze` 渲染已保存的命令回显片段；网页图使用现有 `playwright-cli` 会话截图。实时动态流仍是进度展示，不作为完整执行日志。

Dispatcher 在执行/收尾后、任务释放工作区前读取已登记的证据并上传。只收集专属任务目录内的文件，限制体积并拒绝符号链接。截图或上传失败会记录警告，解题继续。模型只收到结构化内容与可用截图路径，不接收图片 base64 或原始活动流。系统优先选用包含已确认 Flag 的证据作为 EXP/Flag 回显来源；没有对应证据时不会宣称脚本已验证成功。

正确 Flag 可能早于证据上传：新证据到达后，会刷新已有版本及正在生成的版本。清理容器会等待本题所有任务的证据收集结束。服务重启时，未完成的生成任务会标记为中断，可在面板重新生成，已有正文保留。

## 预览与导出

预览仅加载当前题目已登记的截图，屏蔽远程及跨题图片来源。服务器验证图片格式、体积和所属题目；BFF 保留图片原始字节。

单题 Word 下载当前阅读版本。赛事卡片可选择 `submit`、`rookie` 或 `both` 导出 DOCX 合集或 ZIP。ZIP 按题保存各版本 Markdown、Word 和相对路径图片，离线可读；缺少的版本会列入缺失清单，不会自动伪造。PNG/JPEG 可嵌入 Word；不支持或损坏的图片以说明文字降级。WebP 可随 ZIP 打包，Word 不原生嵌入。

## API 与数据兼容

- `POST /challenges/{id}/writeup`，JSON `{"mode":"both"}`；旧的无请求体调用默认 `submit`。`/writeup/generate` 为同义入口。
- `GET /challenges/{id}/writeup?mode=submit|rookie` 返回所选正文及 `variants`。所选版本缺失但其他版本存在时，返回空正文和 `status: missing`；完全没有 WP 时为 404。
- `GET /challenges/{id}/writeup/status` 返回生成状态、`generating_modes` 和各版状态。生成错误保留在对应版本；旧正文可继续阅读。
- `GET /challenges/{id}/writeup.docx?mode=submit|rookie` 下载指定单篇。
- `GET /competitions/{id}/writeup.docx?mode=both`、`GET /competitions/{id}/export-archive.zip?mode=both` 默认包含两版。
- `POST /projects/{id}/solve-evidence` 接收 Dispatcher 的结构化证据；重传同一任务且内容不变时不重复刷新。
- `GET /challenges/{id}/writeup/assets/{filename}` 仅返回本题已登记的图片。

`challenge_writeup_versions` 按题目和模式保存正文与状态；`challenge_writeups` 保留最近生成正文，供旧集成读取。证据在 `challenge_solve_evidence`，图片登记在 `challenge_writeup_assets`，图片文件位于数据库旁的 `writeup-assets/`。备份含图片的 WP 时应一并备份该目录，或使用赛事 ZIP 导出；单独 SQLite 快照不包含图片字节。

## 运行环境

新版 Worker Dockerfile 与精简 Dockerfile 已加入固定版本的 `freeze` 和中文字体。已有镜像需重建后才能具备该终端截图依赖；未安装时仍保存文本证据。网页截图沿用当前 Playwright CLI；本地执行模式也可用，但依赖宿主机现有 CLI 和渲染工具。

本次验证包括模型接口替身、真实本地证据工具执行、真实 Playwright CLI 截图、前端隔离浏览器交互及二进制代理验证。未调用生产模型；当前 Docker daemon 不可用，尚未构建 Worker 镜像。
