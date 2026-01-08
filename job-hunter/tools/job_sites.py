# tools/job_sites.py
from dataclasses import dataclass
from typing import Iterable, List


@dataclass
class JobSiteConfig:
    key: str
    name: str
    apply_url: str
    region_hint: str


# 站点专属补充指令（仅写差异化部分）
SITE_EXTRA_PROMPTS = {
    # "nvidia_cn": ("...NVIDIA 专属补充..."),
    "microsoft_cn": (
        "- 搜索后确保 Location=China，岗位类型选 Full-time。"
        "- 表单按钮以 Next/Continue 为主，没有 Submit 也可通过 Continue 完成。"
    ),
}

# 站点专属匹配指令（任务目标第 4 步），覆盖通用匹配规则；未命中则使用通用匹配说明
SITE_MATCH_INSTRUCTIONS = {
    # "nvidia_cn": "",
    "microsoft_cn":(
        "- 对筛选后的每条岗位卡片，读取系统给出的匹配标签（如 Strong match、Good match、Possible match、Low match 等）。\n"
        "- 已经申请过的岗位和没有标签或仅为 Possible/Low match 的岗位一律跳过，不投递。\n"
        "- 仅当岗位被标记为 Strong match 或 Good match进行查看"
    ),
    
}

APPLIED_INSTRUCTIONS = {
    # "nvidia_cn": "",
    "microsoft_cn": (
        "【Microsoft 投递填写规则】，你必须填写以下几项，其它的跳过即可\n"
        "B1) Location（工作地点）\n"
        "- 若为多选（checkbox / multi-select），选择所有可选项。\n"
        "\n"
        "B2) Work Authorization（工作权限）\n"
        "- 是否有在申请地工作的权利（authorized to work）：选择 Yes。\n"
        "- 现在或未来是否需要雇主提供签证/担保（require sponsorship now or in the future）：选择 No。\n"
        "\n"
        "B3) Acknowledgment / Agreement\n"
        "- 所有确认/声明/同意类问题一律选择 Yes / I Agree。\n"
        "\n"
        "B4) 工作详情/经历类问题\n"
        "- 参考用户画像（full profile）作答。\n"
        "- 选择题：按最合理且保守原则，不编造。\n"
    ),
       
    
}
SITE_FILTER_PROMPTS = {
    # "nvidia_cn": (
    #     "- 筛选 Non-intern（排除 Intern/Internship）。\n"
    #     "- 类别优先 Software Engineering。\n"
    #     "- 按最新发布/日期排序。\n"
    # ),
    "microsoft_cn": (
        "- 搜索后确保 Location=China，岗位类型选 Full-time和software engineering\n"
        "- 以最后发布的顺序进行排序（点击选取latest）。\n"
    ),
}

# 站点清单
JOB_SITE_CONFIGS = {
    "microsoft_cn": JobSiteConfig(
        key="microsoft_cn",
        name="Microsoft",
        apply_url="https://jobs.careers.microsoft.com/global/en/search?location=China",
        region_hint="中国",
    ),
    # "nvidia_cn": JobSiteConfig(
    #     key="nvidia_cn",
    #     name="NVIDIA",
    #     apply_url="https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite",
    #     region_hint="中国",
    # ),
}

COMMON_WAIT_PROMPT = (
    "【通用等待与点击超时规则（非常重要）】\n"
    "- 对 chrome-devtools 的 new_page 调用，必须传入 timeoutMs=60000（或更高）\n。- new_page 后必须立即 wait_for_page 等待 5 秒。"
    "1. 凡是执行任意可能导致页面跳转或内容重新加载的操作（例如：点击岗位链接、切换筛选条件、翻页、点击 Apply/Next/Continue/Save and Continue 按钮等），你在调用 'chrome-devtools'/'click' 工具时："
   "- 必须显式设置 timeoutMs 为 15000〜20000 毫秒（避免默认 5000ms 导致超时）。\n"
   "- click 执行完成后，必须立即调用工具 wait_for_page，并等待 5 秒,然后才能继续读取页面内容或执行下一步点击操作。\n"

    "2. 如果 'click' 工具返回类似 “Timed out after waiting ... ms” 的错误："
    "- 不要立刻放弃本次操作；"
   "- 先调用 wait_for_page（等待 5 秒）；"
   "- 然后对同一个按钮再重试一次 click（仍然带 timeoutMs >= 15000）；"
   "- 若连续多次尝试仍失败，可以放弃本次岗位投递，并在结果中说明原因。"

     "3. 如果 click 报错包含 'No node with given id found'：\n"
    "- 这表示 DOM 重新渲染导致元素引用失效；\n"
    "- 你必须先重新读取当前页面/列表区域（重新获取可点击的岗位卡片元素），不要复用之前的元素引用；\n"
    "- 然后再对目标岗位卡片执行 click（仍带 timeout>=15000）；\n"
    "- click 后必须 wait_for_page 5 秒。\n"
    "4. 点击岗位卡片前，如列表可能未渲染完整：\n"
    "- 先 wait_for_page 2~5 秒，必要时轻微滚动列表区域触发渲染，再重新读取列表。\n"
)

# 通用用户画像使用规则
COMMON_PROFILE_PROMPT = (
    "用户画像使用规则（非常重要）】\n"
    "- 上传的用户画像在整个自动投递流程中始终有效，适用于所有岗位的匹配与投递决策。\n"
    "- 在本次任务执行过程中，不得要求用户重新上传、重新选择或再次确认用户画像。\n"
)


def get_job_site_config(key: str) -> JobSiteConfig:
    if key not in JOB_SITE_CONFIGS:
        raise ValueError(f"未知的 job site key: {key}")
    return JOB_SITE_CONFIGS[key]


def get_applied_instructions(site_key: str) -> str:
    return (APPLIED_INSTRUCTIONS.get(site_key) or "").strip()