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
        "- 对筛选后的每条岗位卡片，优先读取系统给出的匹配标签（如 Strong match、Good match、Possible match、Low match 等）。\n"
        "- 已经申请过的岗位和没有标签或仅为 Possible/Low match 的岗位一律跳过，不投递。\n"
        "- 仅当岗位被标记为 Strong match 或 Good match 时进行投递"
    ),
    
}


def build_auto_apply_prompt(
    config: JobSiteConfig,
    profile_summary: str | None = None,
    profile_full: str | None = None,
    extra_instructions: str | None = None,
    match_instruction_override: str | None = None,
) -> str:
    profile_section = ""
    match_instruction = None

    if match_instruction_override and match_instruction_override.strip():
        match_instruction = match_instruction_override.strip()
    
    summary_text = (profile_summary or "").strip()
    full_text = (profile_full or "").strip()
    if summary_text:
        profile_section = (
            "候选人摘要画像：\n" + summary_text + "\n\n"
            "匹配要求：\n"
            "- JD 前 1500 词/字符与摘要画像打分 0-100；>=70 投递；40-70 可参考全文复核，复核后 <70 跳过；<40 跳过。\n"
            "- 以画像关键技能/领域为主，通用偏好兜底。\n"
        )
        if full_text:
            profile_section += "\n全文画像（必要时参考）：\n" + full_text + "\n"
        if match_instruction is None:
            match_instruction = (
                "按评分规则优先选择与画像匹配的岗位；必要时参考全文，通用偏好兜底。"
            )

    if match_instruction is None:
        match_instruction = "在这些岗位中，优先选择与“后端 / AI / 基础设施 / LLM 相关”的岗位。"

    extra_block = (extra_instructions or "").strip()

    return f"""
你可以使用已经配置好的 Chrome DevTools MCP 浏览器工具来操作网页。

{profile_section}

【用户画像使用规则（非常重要）】

- 上传的用户画像在整个自动投递流程中始终有效，适用于所有岗位的匹配与投递决策。
- 在本次任务执行过程中，你必须持续使用同一份用户画像，不得要求用户重新上传、重新选择或再次确认用户画像。


【通用等待与点击超时规则（非常重要）】

1. 凡是执行任意可能导致页面跳转或内容重新加载的操作
   （例如：点击岗位链接、切换筛选条件、翻页、点击 Apply/Next/Continue/Save and Continue 按钮等），
   你在调用 "chrome-devtools"/"click" 工具时：
   - 必须显式设置 timeoutMs 为 15000〜20000 毫秒（避免默认 5000ms 导致超时）。
   - click 执行完成后，必须立即调用工具 wait_for_page，并等待 5 秒，
     然后才能继续读取页面内容或执行下一步点击操作。

2. 如果 "click" 工具返回类似 “Timed out after waiting ... ms” 的错误：
   - 不要立刻放弃本次操作；
   - 先调用 wait_for_page（等待 5 秒）；
   - 然后对同一个按钮再重试一次 click（仍然带 timeoutMs >= 15000）；
   - 若连续多次尝试仍失败，可以放弃本次岗位投递，并在结果中说明原因。

【统一投递规则（所有站点通用）】  
- 所有岗位的投递操作，必须在【新标签页】中完成，不允许在当前页面直接跳转。  

- 当你发现任何用于投递的按钮（例如：Apply / Apply Now ）：  
  你【不得直接点击】该按钮来进入投递流程。  

- 正确流程必须是：  
  1）将该按钮视为“需要在新标签页中打开的入口”；  
  2）优先使用浏览器工具 new_page，在新标签页中打开对应的投递页面；  
  3）仅在新标签页中执行后续所有填写、确认、提交操作。  

- 即使页面没有显式提供 URL，  
  你也应当将该按钮理解为“右键 → 在新标签页中打开”的等价行为，  
  并通过 new_page 工具来实现这一行为。  

- 当前标签页的职责仅限于：  
  浏览岗位列表、筛选岗位、判断是否匹配、定位投递入口。  
  一旦进入投递流程，必须切换到新标签页。  

- 如果你误在当前页面直接点击进入了投递流程，  
  你应当立即返回，并重新通过 new_page 的方式在新标签页中打开投递页面。

任务目标：
1. 打开网址：{config.apply_url}
   - 如页面首屏加载较慢，wait_for(timeout 30000-60000) 等待主列表/搜索框出现。
2. 登录：使用已登录账户或公司账号。
3. 筛选岗位：工作地点在 {config.region_hint}，类别优先 Software Engineering/Engineering；并按照日期排序或者选择按照最近/最后发布来进行排序。
3.1 如有分页，依次翻页直至遇到早于2025年11月1日即可停止，并关闭当前标签页。
4. {match_instruction}

{extra_block}

输出要求：
- 最终只需要输出一句简要说明，例如：
  - "已在当前浏览器会话中搜索并尝试投递若干 {config.name} {config.region_hint} 岗位，请手动检查。"
- 不需要返回 JSON，不要输出中间工具调用日志。
"""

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


def get_job_site_config(key: str) -> JobSiteConfig:
    if key not in JOB_SITE_CONFIGS:
        raise ValueError(f"未知的 job site key: {key}")
    return JOB_SITE_CONFIGS[key]
