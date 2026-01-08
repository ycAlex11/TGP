# tools/job_sites.py
from dataclasses import dataclass
from typing import Iterable, List


@dataclass
class JobSiteConfig:
    key: str          # 配置键，比如 "nvidia_cn", "microsoft_cn"
    name: str         # 公司名（展示 / 放进 prompt 用）
    apply_url: str    # 招聘网站入口
    region_hint: str  # 区域描述，用在 prompt 里（比如 "中国", "亚太地区"）


def build_auto_apply_prompt(
    config: JobSiteConfig,
    skip_urls: Iterable[str] | None = None,
    profile_summary: str | None = None,
    profile_full: str | None = None,
) -> str:
    skip_urls_list: List[str] = list(skip_urls or [])
    if skip_urls_list:
        joined = "\n".join(f"- {u}" for u in skip_urls_list)
        skip_block = (
            "\n已投递过的岗位链接（请勿重复投递）：\n" + joined + "\n"
        )

    profile_section = ""
    match_instruction = "在这些岗位中，优先选择与“后端 / AI / 基础设施 / LLM 相关”的岗位。"
    summary_text = (profile_summary or "").strip()
    full_text = (profile_full or "").strip()
    if summary_text:
        profile_section = (
            "候选人摘要画像（用于首轮匹配）：\n"
            f"{summary_text}\n\n"
            "匹配要求：\n"
            "- 先基于摘要画像与 JD 前 1500 个词/字符进行初筛，打分 0-100：\n"
            "  · 分数 >= 70：点开链接进行投递。\n"
            "  · 分数在 40-70：加载下方全文画像重新评估；如复核后仍 <70 则跳过，否则进入投递。\n"
            "  · 分数 < 40：直接跳过（如纯 HR/销售/非技术岗位，或要求 20 年经验等明显不匹配）。\n"
            "- 复核时强调画像中的关键技能/领域/经验，如无实质匹配则不要勉强投递。\n"
        )
        if full_text:
            profile_section += (
                "\n候选人全文画像（仅在初筛匹配低时使用）：\n"
                f"{full_text}\n"
            )
        match_instruction = (
            "按上方评分规则执行匹配：阅读 JD 前 1500 词/字符与摘要画像打分（0-100），>=70 点开链接投递；40-70 读取全文画像复核，复核后仍 <70 则跳过，否则进行投递；<40 直接跳过。画像匹配优先，通用偏好仅兜底。"
        )

    return f"""
你可以使用已经配置好的 Chrome DevTools MCP 浏览器工具来操作网页。

{profile_section}

凡是执行任意可能导致页面跳转或内容重新加载的操作
（例如：点击岗位链接、切换筛选条件、翻页、点击 Apply 按钮等），
你必须立即调用工具 wait_for_page，并等待 5 秒，
然后才能继续读取页面内容或执行下一步点击操作。
多级下拉框的一般原则


任务目标：
1. 打开网址：{config.apply_url}
   - 如页面首屏加载较慢，使用上述等待策略，等待主列表/搜索框出现后再继续。
2. 先使用 google 账户或公司账户登录。
3. 在页面上筛选出**工作地点在 {config.region_hint} 的岗位**。
   - 如果有职位类别/职能筛选，请优先选择 Software Engineering / Engineering 相关类别，避免非技术/支持类岗位。
   - 只关注正式岗位，排除实习/校招/Graduate/Intern 类岗位，。
3.1 在搜索/筛选时，仅关注**发布日期在 2025-11-01 及以后**的岗位，跳过更早的职位。
3.2 如果搜索结果有分页，**依次翻页**，在每一页继续筛选并点击岗位，直到发现最早一页的岗位发布日期早于 2025-11-01 为止；到达该页后即可停止翻页。
   - 翻页或筛选后若列表刷新较慢，使用上述等待策略等待新列表渲染完成。
4. {match_instruction}
5. 有匹配的岗位，如果是view application则跳过，如可申请，点击申请后，等待出现选择简历/应用的弹窗，选择“使用上一次的 application”；此操作不代表投递完成。
6. 确认页面加载完毕，滚到到底部确认有“save/continue/next/”这些含义的按钮，在页面寻找 “如何得知岗位”的下拉选择：
    6.1.1-展开该下拉框 → 在当前可见选项中选择第 3 个选项。
    6.1.2-选取之后你必须立即调用工具 wait_for_page，并等待 5秒，然后在新出现的下拉框中选取第三个。
    6.1.3-选择完成之后进入下一页，立即调用工具 wait_for_page，并等待 5秒。
    6.2 双击“save/continue/next/”这些含义的按钮，你必须立即调用工具 wait_for_page，并等待5秒。
    6.3 在页面寻找“选择一个”的下拉框选项选择男，对是否遵从招聘协议/是否了解招聘规则选择是，然后进入下一页.
    6.4 提交application。
    6.5 提交完成之后点击确认，然后通过search for job回到职位列表寻找下一个匹配工作进行投递


输出要求：
- 最终只需要输出一句简要说明，例如：
  - "已在当前浏览器会话中搜索并尝试投递若干 {config.name} {config.region_hint} 岗位，请手动检查。"
- 不需要返回 JSON，不要输出中间工具调用日志。
"""


# 这里维护“支持哪些公司”的清单
JOB_SITE_CONFIGS = {
    # 目前只有 NVIDIA 中国，后面可以很容易加 Microsoft/Google
    "nvidia_cn": JobSiteConfig(
        key="nvidia_cn",
        name="NVIDIA",
        apply_url="https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite",
        region_hint="中国",
    ),
    # "microsoft_cn": JobSiteConfig(
    #     key="microsoft_cn",
    #     name="Microsoft",
    #     apply_url="https://jobs.careers.microsoft.com/global/en/search?location=China",
    #     region_hint="中国",
    # ),
    # 示例（以后你要加微软/Google就照这个格式来）：
    # "microsoft_cn": JobSiteConfig(
    #     key="microsoft_cn",
    #     name="Microsoft",
    #     apply_url="https://jobs.careers.microsoft.com/global/en/search",
    #     region_hint="中国",
    # ),
    # "google_apac": JobSiteConfig(
    #     key="google_apac",
    #     name="Google",
    #     apply_url="https://careers.google.com/jobs/results/",
    #     region_hint="亚太地区",
    # ),
}


def get_job_site_config(key: str) -> JobSiteConfig:
    """
    根据 key 拿到对应的配置。
    目前默认只有 nvidia_cn，可扩展。
    """
    if key not in JOB_SITE_CONFIGS:
        raise ValueError(f"未知的 job site key: {key}")
    return JOB_SITE_CONFIGS[key]
