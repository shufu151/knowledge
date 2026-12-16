# 参与项目贡献

感谢你关注“康尚知识问答助手”。欢迎提交问题反馈、修复缺陷、改进功能或补充中文文档。

## 贡献前请阅读

请先阅读[行为准则](./CODE_OF_CONDUCT.md)，并搜索现有议题，确认相同问题尚未提交。涉及安全、隐私或密钥泄露的问题，请先联系项目维护者，不要在公开议题中粘贴凭证或内部资料。

## 提交代码

1. Fork 仓库并克隆到本地。

   ```bash
   git clone https://github.com/shufu151/knowledge.git
   cd knowledge
   ```

2. 基于 `main` 创建单独的工作分支。

   ```bash
   git checkout -b fix/简短的问题说明
   ```

3. 按项目现有结构修改代码。前端代码位于 `frontend/src/`，Python 服务、接口和索引组件位于 `libs/ktem/` 与 `libs/kotaemon/`。

4. 运行与修改范围相关的检查。前端修改至少执行：

   ```powershell
   npm.cmd --prefix frontend run build
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\test_frontend_e2e.ps1
   ```

   Python 修改请运行对应测试或静态检查，并在提交说明中记录未能执行的检查及原因。

5. 提交清晰的 Git 记录并推送分支。

   ```bash
   git add <修改的文件>
   git commit -m "简要说明本次修改"
   git push -u origin fix/简短的问题说明
   ```

6. 在 GitHub 上向 `shufu151/knowledge` 的 `main` 分支创建 Pull Request。描述问题背景、实现内容、验证方式及可能影响。界面或交互有变化时，请附上截图。

## 文档与配置

- 用户可见的介绍、帮助和错误提示优先使用简体中文。
- 配置示例中只能填写占位值，不能提交真实 API Key、Cookie 密钥、用户资料或公司文档。
- 涉及权限、索引或数据格式的修改，应说明其对私有文档、公开文档及既有数据的影响。

## 提交内容许可

贡献内容按项目的 [Apache License 2.0](./LICENSE.txt) 发布。提交内容前，请确认你有权将其纳入该许可证。
