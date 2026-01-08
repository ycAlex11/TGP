# profile_agent.py
from langchain_openai import ChatOpenAI
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import StrOutputParser

from config import MODEL_NAME, TEMPERATURE

# 这个 system prompt 专门给“简历画像”用
RESUME_SYSTEM_PROMPT = """
你是一名高级技术招聘顾问。
现在给你一份候选人的简历（Markdown 文本），请你输出一段对候选人的“用户画像”描述。

要求：
1. 用 3-6 条要点总结候选人的背景（年限、技术栈、行业/领域）。
2. 用 3-5 条要点给出可以在简历中重点突出/强化的亮点。
3. 用 3-5 条要点给出具体的改进建议（结构、措辞、量化指标等）。

用中文回答，使用 Markdown 列表（- 开头）组织内容。
"""

llm = ChatOpenAI(
    model=MODEL_NAME,
    temperature=TEMPERATURE,
)

prompt = ChatPromptTemplate.from_messages(
    [
        ("system", RESUME_SYSTEM_PROMPT),
        ("human", "下面是候选人的简历（Markdown 格式）：\n\n{resume_markdown}"),
    ]
)

chain = prompt | llm | StrOutputParser()


def analyze_resume_markdown(resume_markdown: str) -> str:
    """
    输入：简历 Markdown 文本
    输出：DeepSeek 生成的简历画像/分析（Markdown 文本）
    """
    if not resume_markdown.strip():
        return "上传的简历内容为空，请确认文件是否有内容。"

    try:
        result = chain.invoke({"resume_markdown": resume_markdown})
        return result
    except Exception as e:
        return f"分析简历时调用模型出错：{e}"
