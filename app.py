import json
import os
import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request
from openai import OpenAI


BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"
load_dotenv(dotenv_path=ENV_PATH)

app = Flask(__name__)


SYSTEM_PROMPT = """你是专业的 draw.io 图表架构师。
请把用户的中文或英文自然语言需求转换成严格 JSON，不要输出 Markdown。
JSON 结构必须是：
{
  "title": "图标题",
  "diagram_type": "flowchart|architecture|mindmap|sequence|generic",
  "nodes": [
    {
      "id": "n1",
      "label": "节点显示文本",
      "kind": "start|end|process|decision|database|external|actor|service|group",
      "description": "可选说明",
      "group": "可选分组"
    }
  ],
  "edges": [
    {"source": "n1", "target": "n2", "label": "可选连线文本"}
  ]
}
规则：
1. id 只能使用英文字母、数字、下划线，且必须唯一。
2. label 要短，适合放在图形里；复杂信息放 description。
3. 如果用户没有指定图类型，请根据内容选择最合适的 diagram_type。
4. 节点数量建议 4 到 18 个，避免过密。
5. 只返回 JSON 对象。"""


@dataclass
class Node:
    id: str
    label: str
    kind: str = "process"
    description: str = ""
    group: str = ""
    x: int = 0
    y: int = 0
    w: int = 150
    h: int = 70


@dataclass
class Edge:
    source: str
    target: str
    label: str = ""


def clean_id(value: str, fallback: str) -> str:
    value = re.sub(r"[^A-Za-z0-9_]", "_", value or "")
    value = re.sub(r"_+", "_", value).strip("_")
    return value or fallback


def extract_json(text: str) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        raise ValueError("模型没有返回 JSON 对象")
    return json.loads(match.group(0))


def call_llm(prompt: str, diagram_type: str) -> dict[str, Any]:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError(f"缺少 OPENAI_API_KEY，请先在 {ENV_PATH} 或系统环境变量中配置。")

    client = OpenAI(
        api_key=api_key,
        base_url=os.getenv("OPENAI_BASE_URL") or None,
    )
    model = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")

    user_prompt = prompt
    if diagram_type and diagram_type != "auto":
        user_prompt = f"请生成 {diagram_type} 类型图。\n\n用户需求：{prompt}"

    response = client.chat.completions.create(
        model=model,
        temperature=0.2,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    )
    content = response.choices[0].message.content or ""
    return extract_json(content)


def fallback_spec(prompt: str, diagram_type: str) -> dict[str, Any]:
    parts = [
        p.strip(" .。；;，,\n\t")
        for p in re.split(r"(?:->|=>|到|然后|再|之后|；|;|\n)", prompt)
        if p.strip()
    ]
    if len(parts) < 2:
        parts = ["用户需求", "AI 分析", "生成 draw.io 图", "人工微调", "导出 SVG"]
    nodes = [
        {
            "id": f"n{i + 1}",
            "label": part[:28],
            "kind": "start" if i == 0 else "end" if i == len(parts) - 1 else "process",
        }
        for i, part in enumerate(parts[:12])
    ]
    edges = [
        {"source": nodes[i]["id"], "target": nodes[i + 1]["id"], "label": ""}
        for i in range(len(nodes) - 1)
    ]
    return {
        "title": "自然语言生成图",
        "diagram_type": diagram_type if diagram_type != "auto" else "flowchart",
        "nodes": nodes,
        "edges": edges,
    }


def normalize_spec(spec: dict[str, Any]) -> tuple[str, str, list[Node], list[Edge]]:
    title = str(spec.get("title") or "AI 生成图")
    diagram_type = str(spec.get("diagram_type") or "generic").lower()
    raw_nodes = spec.get("nodes") or []
    raw_edges = spec.get("edges") or []

    nodes: list[Node] = []
    seen: set[str] = set()
    old_to_new: dict[str, str] = {}
    for index, item in enumerate(raw_nodes):
        if not isinstance(item, dict):
            continue
        old_id = str(item.get("id") or f"n{index + 1}")
        node_id = clean_id(old_id, f"n{index + 1}")
        while node_id in seen:
            node_id = f"{node_id}_{index + 1}"
        seen.add(node_id)
        old_to_new[old_id] = node_id
        nodes.append(
            Node(
                id=node_id,
                label=str(item.get("label") or item.get("name") or node_id)[:80],
                kind=str(item.get("kind") or "process").lower(),
                description=str(item.get("description") or ""),
                group=str(item.get("group") or ""),
            )
        )

    edges: list[Edge] = []
    node_ids = {node.id for node in nodes}
    for item in raw_edges:
        if not isinstance(item, dict):
            continue
        source = old_to_new.get(str(item.get("source")), clean_id(str(item.get("source") or ""), ""))
        target = old_to_new.get(str(item.get("target")), clean_id(str(item.get("target") or ""), ""))
        if source in node_ids and target in node_ids and source != target:
            edges.append(Edge(source=source, target=target, label=str(item.get("label") or "")[:40]))

    if not nodes:
        nodes = [Node(id="n1", label="需求"), Node(id="n2", label="输出")]
        edges = [Edge(source="n1", target="n2")]

    return title, diagram_type, nodes, edges


def layout_nodes(nodes: list[Node], edges: list[Edge], diagram_type: str) -> None:
    if diagram_type == "mindmap":
        center_x, center_y = 440, 260
        nodes[0].x, nodes[0].y, nodes[0].w, nodes[0].h = center_x, center_y, 170, 80
        radius_x, radius_y = 300, 190
        total = max(len(nodes) - 1, 1)
        for i, node in enumerate(nodes[1:], start=0):
            angle = (2 * 3.14159 * i / total) - 1.5708
            node.x = int(center_x + radius_x * __import__("math").cos(angle))
            node.y = int(center_y + radius_y * __import__("math").sin(angle))
            node.w, node.h = 150, 64
        return

    if diagram_type == "architecture":
        groups = sorted({node.group for node in nodes if node.group})
        group_index = {group: i for i, group in enumerate(groups)}
        cols = max(2, min(4, len(groups) or 3))
        counters: dict[int, int] = {}
        for i, node in enumerate(nodes):
            col = group_index.get(node.group, i % cols)
            row = counters.get(col, 0)
            counters[col] = row + 1
            node.x = 80 + col * 230
            node.y = 90 + row * 125
            node.w, node.h = 170, 76
        return

    if diagram_type == "sequence":
        for i, node in enumerate(nodes):
            node.x = 70 + i * 190
            node.y = 90
            node.w, node.h = 150, 58
        return

    for i, node in enumerate(nodes):
        col = i % 3
        row = i // 3
        node.x = 100 + col * 240
        node.y = 80 + row * 140
        node.w = 160 if node.kind != "decision" else 140
        node.h = 72 if node.kind != "decision" else 90


def node_style(kind: str) -> str:
    common = "whiteSpace=wrap;html=1;rounded=1;arcSize=10;strokeWidth=2;fontSize=14;"
    palette = {
        "start": "fillColor=#DDF7E8;strokeColor=#2E7D59;",
        "end": "fillColor=#FDE7E7;strokeColor=#B94A48;",
        "process": "fillColor=#EAF2FF;strokeColor=#4078C0;",
        "decision": "rhombus;whiteSpace=wrap;html=1;fillColor=#FFF4CC;strokeColor=#B98500;strokeWidth=2;fontSize=14;",
        "database": "shape=cylinder3d;boundedLbl=1;backgroundOutline=1;size=15;whiteSpace=wrap;html=1;fillColor=#F0ECFF;strokeColor=#7357C8;strokeWidth=2;fontSize=14;",
        "external": "fillColor=#F5F5F5;strokeColor=#666666;dashed=1;",
        "actor": "shape=umlActor;verticalLabelPosition=bottom;verticalAlign=top;html=1;outlineConnect=0;fillColor=#FFFFFF;strokeColor=#444444;",
        "service": "fillColor=#E7F7F7;strokeColor=#288C8C;",
        "group": "swimlane;whiteSpace=wrap;html=1;fillColor=#F7F7F7;strokeColor=#999999;",
    }
    return common + palette.get(kind, palette["process"])


def build_drawio_xml(spec: dict[str, Any]) -> str:
    title, diagram_type, nodes, edges = normalize_spec(spec)
    layout_nodes(nodes, edges, diagram_type)

    mxfile = ET.Element(
        "mxfile",
        {
            "host": "app.diagrams.net",
            "agent": "drawio-ai-builder",
            "version": "24.7.17",
            "type": "device",
        },
    )
    diagram = ET.SubElement(mxfile, "diagram", {"id": uuid.uuid4().hex[:12], "name": title[:60]})
    model = ET.SubElement(
        diagram,
        "mxGraphModel",
        {
            "dx": "1200",
            "dy": "800",
            "grid": "1",
            "gridSize": "10",
            "guides": "1",
            "tooltips": "1",
            "connect": "1",
            "arrows": "1",
            "fold": "1",
            "page": "1",
            "pageScale": "1",
            "pageWidth": "1169",
            "pageHeight": "827",
            "math": "0",
            "shadow": "0",
        },
    )
    root = ET.SubElement(model, "root")
    ET.SubElement(root, "mxCell", {"id": "0"})
    ET.SubElement(root, "mxCell", {"id": "1", "parent": "0"})

    title_cell = ET.SubElement(
        root,
        "mxCell",
        {
            "id": "title",
            "value": title,
            "style": "text;html=1;strokeColor=none;fillColor=none;fontSize=22;fontStyle=1;align=left;",
            "vertex": "1",
            "parent": "1",
        },
    )
    ET.SubElement(title_cell, "mxGeometry", {"x": "80", "y": "30", "width": "500", "height": "40", "as": "geometry"})

    for node in nodes:
        value = node.label
        if node.description:
            value += f"<br><font style=\"font-size: 11px; color: #666666\">{node.description[:90]}</font>"
        cell = ET.SubElement(
            root,
            "mxCell",
            {
                "id": node.id,
                "value": value,
                "style": node_style(node.kind),
                "vertex": "1",
                "parent": "1",
            },
        )
        ET.SubElement(
            cell,
            "mxGeometry",
            {
                "x": str(node.x),
                "y": str(node.y),
                "width": str(node.w),
                "height": str(node.h),
                "as": "geometry",
            },
        )

    for i, edge in enumerate(edges):
        cell = ET.SubElement(
            root,
            "mxCell",
            {
                "id": f"e{i + 1}",
                "value": edge.label,
                "style": "edgeStyle=orthogonalEdgeStyle;rounded=1;orthogonalLoop=1;jettySize=auto;html=1;strokeWidth=2;endArrow=block;endFill=1;strokeColor=#555555;fontSize=12;",
                "edge": "1",
                "parent": "1",
                "source": edge.source,
                "target": edge.target,
            },
        )
        ET.SubElement(cell, "mxGeometry", {"relative": "1", "as": "geometry"})

    return ET.tostring(mxfile, encoding="unicode", method="xml")


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/api/generate")
def generate():
    payload = request.get_json(force=True)
    prompt = (payload.get("prompt") or "").strip()
    diagram_type = payload.get("diagram_type") or "auto"
    use_fallback = bool(payload.get("use_fallback"))
    if not prompt:
        return jsonify({"error": "请输入图表需求。"}), 400

    started_at = time.time()
    try:
        spec = fallback_spec(prompt, diagram_type) if use_fallback else call_llm(prompt, diagram_type)
        xml = build_drawio_xml(spec)
        return jsonify(
            {
                "xml": xml,
                "spec": spec,
                "elapsed": round(time.time() - started_at, 2),
            }
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app.run(host="127.0.0.1", port=port, debug=True)
