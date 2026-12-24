# TaskForge 工作台

[在线体验](https://lyyonly1.github.io/TaskForge/) · [直接回放](https://lyyonly1.github.io/TaskForge/#studio) · [项目首页](../README.md) · [命令行手册](USAGE.md)

| 能力 | GitHub Pages 或离线 HTML | Python 本机服务 |
| --- | --- | --- |
| 6 版评测与压缩实验 | 筛选、收藏、导出 | 同一份公开归档 |
| 第四个导航页 | 回放 4 条 Qwen 轨迹，可跳步看证据 | 执行新任务，保存检查点与审批状态 |
| 输入自己的问题或文件 | 只读，无上传入口 | 配置本地 Qwen 后可用 |
| 数据范围 | 随网页打包的合成样本 | 本机任务另存于 `var/console/` |

[![跨表调查中一次提前结束被验收器拦截](replay.png)](https://lyyonly1.github.io/TaskForge/#studio/investigation/5)

选中步骤后，复制浏览器地址即可分享当前回放位置。也可以直接查看[文件问答第 3 步](https://lyyonly1.github.io/TaskForge/#studio/files/3)、[长任务第 10 步](https://lyyonly1.github.io/TaskForge/#studio/plan/10)或[报表审计第 5 步](https://lyyonly1.github.io/TaskForge/#studio/audit/5)。

## 本地启动

使用 Git、uv 和 Python 3.11～3.14。在已有仓库中直接运行最后一行。

```sh
git clone https://github.com/LYYONLY1/TaskForge.git
cd TaskForge
uv run --frozen python -m taskforge ui
```

打开 [http://127.0.0.1:8765/#studio](http://127.0.0.1:8765/#studio)。如果端口被占用，可加 `--port 8767`。终端会显示实际地址。服务绑定本机，按 Ctrl+C 停止。同一工作区一次运行一个服务、一个执行命令。浏览器关闭后任务仍可到达审批点，重启服务后可从本机历史打开已保存的运行。

### 建议试跑顺序

1. 选择「跨表工单调查」和「固定流程」，点击「单步」。刷新页面，再点「继续执行」。工具真实执行，固定策略无需模型。连续执行时可以请求在下一检查点暂停，已发出的模型请求或并行批次会先完成。
2. 选择「长任务规划」，生成计划，核对目标后确认执行。连续模式保留每批最多 4 个并发工具，单步模式每次最多推进 1 个工具。报告出现后先检查预览，批准才写入 `var/console/<任务 ID>/report.md` 及适用的 `sales.svg`。拒绝后不写入。
3. 启用[本地模型](USAGE.md#本地模型准备)后重启工作台。选择「文件问答」，可直接用两份示例 CSV，也可选择 1～8 份 UTF-8 文本、Markdown、日志、CSV 或 JSON，每份最多 500 KB，请求体上限 5 MB。上传的是文件名和文本，API 不接收服务器路径。问题最多 256 个字符。
4. 打开「动态压缩」，查看每步的估算输入、软目标、移出的结果编号和模型实际用量。软目标允许超出，硬上限仍然生效。若选择「记忆召回」，本地模型会按任务范围和关键词检索本工作区的记忆。
5. 选择「日志分析」固定流程，启动并批准三个独立任务。在「记忆与技能」检查新出现的待审 Skill、步骤与来源。批准技能后可点击「使用此技能」重新计算，新报告仍需独立审批。开放式调查和文件问答不提取固定流程。任务反思根据可验证信号更新经验，重复回放不会为同一技能增加样本。

### 模型与边界

- 固定流程执行预设任务。选择本地 Qwen 后可编辑问题。长任务按模型给出的目标编译依赖图，文件问答逐轮选择工具。短任务只在分支点调用模型。
- 可选的 `--allow-codex` 仅在安装并登录 Codex CLI 的机器上使用。页面检测到可执行文件后，销售、审计、日志与 CI 短任务可以选择 Codex CLI。它会把问题和工具说明发给外部模型服务，受登录状态、网络和额度限制。默认关闭。模型配置在新建任务时选择，恢复沿用原配置。
- 仅供可信的本机单用户使用。不要把服务端口转发到公网。页面由本机服务注入临时会话标识，API 校验 Host、会话头和写操作来源。无通用命令执行或服务器文件浏览接口。本机其他进程仍可能访问本机服务。
- 本机输入、检查点与报告可能含业务数据。它们存储在 Git 忽略的 `var/console/`，与 CLI 的 `var/runs/` 隔离。页面显示最近 100 个本机任务。归档收藏和显示偏好由浏览器本地保存。
- 回放中的中文注释用于解释对应步骤。模型输出限于结构化动作、工具反馈与用量。合成评测包含按预期阻断的用例，不能据此推断开放任务准确率。

## 数据口径

概览读取六版归档的汇总值。趋势图按样本编号排序，全部轮次每 6 次分组，单轮每 2 次分组。P50 和 P95 用最近秩法计算，小样本组的 P95 等于组内最大值。场景分布按独立场景计数，点击后进入对应的运行记录。CSV 和 JSON 导出当前版本的全部 204 条记录。

压缩实验用独立样本。报表比较两次决策累计输入，日志比较首次决策的实际输入。完整组未发起推理的样本单独标记，不纳入降幅分母。详见[评测说明](../evals/README.md)。

## 维护界面

前端采用 React、Tailwind CSS、Radix UI、Motion、Three.js。浏览器端复用同一份 [site/index.html](../site/index.html)。仅 Python 服务提供本机会话。前端每 300 毫秒查询活动任务，显示已经提交的步骤。决定与执行通过 [workflow.execute](../taskforge/workflow.py) 进入既有引擎。

使用 Node.js 22 或 24 和 pnpm 重新构建。

```sh
cd console
pnpm install --frozen-lockfile
pnpm build
pnpm test
pnpm preview
```

构建校验各版通过数、Token 合计和模型调用数，生成独立 HTML。静态预览使用端口 4286。浏览器测试默认使用 Edge，也可设置 `BROWSER_PATH` 指向 Chromium。后端测试在仓库根目录执行 `uv run --frozen python -m pytest -q`。

如需重新采集公开回放，在备有 Qwen 的仓库根目录运行 `uv run --frozen python -m console.scripts.samples`。该脚本使用空临时目录和仓库示例，停在审批前。逐条核对 `console/src/samples.json` 与 `Studio.jsx` 中的解说后再构建。禁止把本机工作目录加入站点。

发布时只从已提交的 `site/` 生成静态分支。在仓库根目录运行 `git subtree push --prefix=site origin gh-pages`。GitHub Pages 的源为 `gh-pages` 根目录。
