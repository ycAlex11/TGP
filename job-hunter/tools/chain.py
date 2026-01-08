# chain.py
from langchain_openai import ChatOpenAI
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import StrOutputParser

from config import MODEL_NAME, TEMPERATURE, SYSTEM_PROMPT
from app_logger import get_logger, log_model_call 

logger = get_logger("chain")

llm = ChatOpenAI(
    model=MODEL_NAME,
    temperature=TEMPERATURE,
)

prompt = ChatPromptTemplate.from_messages([
    ("system", SYSTEM_PROMPT),
    ("human", "{input}")
])

chain = prompt | llm | StrOutputParser()


def ask_model(user_input: str) -> str:
    """
    调用模型并记录日志（app.log + model_calls.log）
    """
    logger.info(f"收到用户输入: {user_input!r}")
    try:
        reply = chain.invoke({"input": user_input})
        # 记录模型调用日志
        log_model_call(
            prompt=user_input,
            response=reply,
            ok=True,
            model_name=MODEL_NAME,
            extra={"source": "flask/api_chat"},
        )
        return reply
    except Exception as e:
        err_msg = f"{e}"
        logger.exception("调用模型出错")
        log_model_call(
            prompt=user_input,
            response=None,
            ok=False,
            model_name=MODEL_NAME,
            error=err_msg,
            extra={"source": "flask/api_chat"},
        )
        return f"调用模型出错：{err_msg}"
