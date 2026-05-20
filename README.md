# Draw.io AI Builder

把自然语言需求交给大模型，生成可编辑的 draw.io 图。生成后可以在右侧 diagrams.net 编辑器里人工微调，并下载 `.drawio` 或导出 `SVG`。

## 安装依赖

建议使用 Python 3.10+。

```bash
pip install -r requirements.txt
```

依赖包括：

- `flask`：提供 Web 服务和接口
- `openai`：调用 OpenAI 或 OpenAI 兼容的大模型接口
- `python-dotenv`：从 `.env` 读取密钥和模型配置

## 配置

复制 `.env.example` 为 `.env`，然后填入你的模型配置：

```bash
OPENAI_API_KEY=sk-your-key
OPENAI_MODEL=gpt-4.1-mini
PORT=5000
```

如果你使用的是 OpenAI 兼容接口，例如通义千问、DeepSeek、智谱或本地代理，再配置：

```bash
OPENAI_BASE_URL=https://your-compatible-endpoint/v1
```

## 运行

```bash
python app.py
```

打开浏览器访问：

```text
http://127.0.0.1:5000
```

## 使用方式

1. 在左侧输入自然语言需求。
2. 选择图类型，也可以保持“自动判断”。
3. 点击“生成图”。
4. 在右侧 draw.io 编辑器中拖拽、改字、调样式。
5. 点击“下载 .drawio”保存源文件，或点击“保存 SVG”导出图片。

如果暂时没有配置大模型密钥，可以勾选“不用大模型，使用本地规则快速生成”体验完整编辑和导出流程。

## 实现说明

后端不会直接让模型自由输出 draw.io XML，而是先要求模型输出固定 JSON：

- `nodes`：节点
- `edges`：连线
- `diagram_type`：图类型

然后由 Python 将 JSON 转换成 draw.io 的 `mxGraphModel` XML。这样比让模型直接拼 XML 更稳定，也更便于后续扩展布局、样式和校验逻辑。
