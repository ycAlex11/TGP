📦 安装与启动指南（Installation & Run Guide）
1. 环境要求（Environment Requirements）


Python 3.11（项目基于 venv）

Node.js + npm（用于运行 Chrome MCP）

Chrome 浏览器（带你登录的个人账号 Profile）

推荐：VSCode + Python 插件

2. 克隆或进入项目目录
cd /jobHunter/job-ass


确保你在项目根目录（里面应该能看到 app.py、tools/、templates/ 等文件）。

3. 创建并激活虚拟环境（Python 3.11）
python3.11 -m venv venv
source venv/bin/activate


检查 Python 版本：

python --version
# 期望输出：Python 3.11.x

4. 安装 Python 依赖

确保你已经在虚拟环境中，然后运行：

pip install --upgrade pip
pip install -r requirements.txt


当前 requirements.txt 包含：

Flask

LangChain

LangChain-OpenAI（DeepSeek）

LangChain-MCP-Tools

dotenv 等

5. 配置 LLM API

在项目根目录创建 .env 文件：

touch .env
内容示例：
DEEPSEEK_API_KEY=你的deepseek_key
DEEPSEEK_API_BASE=https://api.deepseek.com
MODEL_NAME=deepseek-chat
TEMPERATURE=0.2

config.py 会自动从 .env 中读取这些变量。

6. 安装并启动 Chrome MCP（浏览器自动化）
6.1 安装 chrome-devtools-mcp（一次即可）
npm install -g chrome-devtools-mcp


或使用 npx（无需全局安装）：

npx -y chrome-devtools-mcp@latest

6.2 启动 MCP 并连接到你日常使用的 Chrome Profile

此步骤依赖你阅读官方文档的配置方式，例如：

chrome-devtools-mcp --profile-directory="Default"


MCP 成功启动后会显示日志，例如：

chrome-devtools-mcp is running. Avoid sharing sensitive information.


并能控制你的 Chrome 浏览器。

7. 启动 Flask 后端

确保你仍处于虚拟环境中：

source venv/bin/activate
python app.py


运行成功后会看到：

 * Running on http://127.0.0.1:5000/

8. 打开前端页面

访问：

http://127.0.0.1:5000/


你将看到：

聊天窗口

上传 Markdown 简历按钮

上传画像按钮

“一键自动搜索并投递 NVIDIA 中国岗位”按钮

9. 自动投递流程说明

点击前端按钮后：

Flask 调用 /api/nvidia_cn/auto_apply

该接口使用：

（LLM）

LangChain Agent

Chrome MCP （控制浏览器）

自动执行：

打开招聘网站

搜索中国地区岗位

过滤已投递链接（读取 data/applied_jobs.json）

尝试投递若干匹配岗位

Agent 输出“本次投递总结 JSON”

记录写入：data/applied_jobs.json

下一次投递会自动避免重复投递

10. 退出虚拟环境（可选）
deactivate