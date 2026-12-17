// 演示用假数据：纯虚构，仅在页面加载时生成一次（时间相对打开页面的时刻）。
// 给公开演示页用，不含任何真实对话内容。
window.DEMO_BOARD = (function () {
  const now = Date.now();
  const SEC = 1000, MIN = 60 * SEC, HOUR = 60 * MIN, DAY = 24 * HOUR;

  function item(o) {
    return Object.assign({
      id: "", source: "workbuddy", title: "", cwd: "",
      workspace: "", kind: "seen", question: false, unseen: false,
      answered: false, is_auto: false, flag: "", pending: [],
      last_event_ts: now, last_assistant_ts: 0, last_user_ts: 0,
      last_user_text: "", snippet: "", full_text: "", db_status: "done"
    }, o, {
      source_name: o.source_name || o.source
    });
  }

  const items = [
    // ── 正在跑 ──
    item({
      id: "demo-running-1", source: "workbuddy", kind: "running",
      title: "整理大促复盘数据并出结论", workspace: "campaign-review",
      pending: ["Bash"], last_event_ts: now - 25 * SEC,
      last_user_text: "把这次大促的复盘数据整理成一页结论，重点看新客的拉新成本。"
    }),
    item({
      id: "demo-running-2", source: "codex", kind: "running",
      title: "修复优惠券叠加计算 bug", workspace: "coupon-service",
      pending: ["Read", "Edit"], last_event_ts: now - 3 * MIN,
      last_user_text: "满减和折扣券同时用时金额算错了，帮我定位并修掉。"
    }),
    item({
      id: "demo-running-3", source: "claude", kind: "running",
      title: "写 3 版会员日预热推送文案", workspace: "member-day",
      pending: ["Write"], last_event_ts: now - 6 * MIN,
      last_user_text: "会员日预热推送，写三版不同语气，每版 40 字以内。"
    }),

    // ── 等你确认 ──
    item({
      id: "demo-waiting-1", source: "workbuddy", kind: "question",
      question: true, unseen: true, workspace: "campaign-review",
      title: "确认活动预算拆分方式",
      last_event_ts: now - 4 * MIN,
      last_user_text: "活动预算按渠道拆还是按品类拆？我倾向按渠道，你定一下。"
    }),
    item({
      id: "demo-waiting-2", source: "antigravity", kind: "waiting_choice",
      unseen: true, workspace: "landing-ab", pending: ["AskUserQuestion"],
      title: "选落地页 A/B 版本",
      last_event_ts: now - 9 * MIN,
      last_user_text: "A 版强调优惠力度，B 版强调稀缺感——先投哪一版？"
    }),

    // ── 刚完成 · 还没看 ──
    item({
      id: "demo-done-1", source: "workbuddy", kind: "done",
      answered: true, unseen: true, workspace: "weekly-radar",
      title: "竞品周报：把 5 家上新整理成表格",
      last_event_ts: now - 12 * MIN, last_assistant_ts: now - 12 * MIN,
      snippet: "这周 5 家竞品一共上了 9 个新 SKU，**A 家**占了 4 个；价格带集中在 79–129 元，比我们低一档。",
      full_text:
        "这周 5 家竞品一共上了 9 个新 SKU，**A 家**占了 4 个，节奏明显比其他人快。\n\n" +
        "### 上新汇总\n" +
        "| 竞品 | 上新数 | 价格带 | 主打卖点 |\n" +
        "| --- | --- | --- | --- |\n" +
        "| A 家 | 4 | 79–129 元 | 大容量、买赠 |\n" +
        "| B 家 | 2 | 99–159 元 | 联名包装 |\n" +
        "| C 家 | 2 | 89–139 元 | 低价走量 |\n" +
        "| D / E 家 | 各 1 | 109 元以上 | 会员专享 |\n\n" +
        "## 两个值得跟的信号\n" +
        "- **价格带往下探**：A 家的主力款落到了 79 元，打的正是我们的入门款。\n" +
        "- **买赠替代直降**：5 家里有 3 家在用买赠，既保住价格体系，又给了用户占便宜的感觉。\n\n" +
        "## 建议\n" +
        "下周一前定一版「入门款买赠」对比测试，主推款先不动价。"
    }),
    item({
      id: "demo-done-2", source: "codex", kind: "done",
      answered: true, unseen: true, workspace: "title-batch",
      title: "批量生成 30 条商品短标题",
      last_event_ts: now - 26 * MIN, last_assistant_ts: now - 26 * MIN,
      snippet: "30 条短标题已生成：按「卖点型」「规格型」「场景型」三种写法各 10 条，都控制在 14 字以内。",
      full_text:
        "30 条短标题已生成，按三种写法各 10 条，都控制在 14 字以内。\n\n" +
        "- **卖点型**：主打成分、工艺、功效，适合搜索位\n" +
        "- **规格型**：把容量、数量放前面，适合信息流\n" +
        "- **场景型**：从使用场景切入，适合种草内容\n\n" +
        "先挑 3 条去跑小流量，看点击率再批量替换。"
    }),
    item({
      id: "demo-done-3", source: "dot", kind: "done",
      answered: true, unseen: true, workspace: "每日一问",
      title: "用一句话解释什么是 A/B 实验",
      last_event_ts: now - 42 * MIN, last_assistant_ts: now - 42 * MIN,
      snippet: "A/B 实验是把同一批用户随机分成两组，一组看老版本、一组看新版本，比哪组数据更好，从而判断改动到底有没有用。",
      full_text: "A/B 实验是把同一批用户随机分成两组，一组看老版本、一组看新版本，比哪组数据更好，从而判断改动到底有没有用。"
    }),

    // ── 已看过 / 先不管 ──
    item({
      id: "demo-rest-1", source: "workbuddy", kind: "seen", answered: true,
      workspace: "user-interview", title: "把用户访谈录音整理成 5 条洞察",
      last_event_ts: now - 2 * HOUR - 10 * MIN, last_assistant_ts: now - 2 * HOUR - 10 * MIN,
      snippet: "5 条洞察已整理，最关键的是**结算流程太长**：7 步里有 3 步可以合并。"
    }),
    item({
      id: "demo-rest-2", source: "workbuddy", kind: "action", answered: true,
      workspace: "procurement", title: "跟进供应商报价对比",
      last_event_ts: now - 5 * HOUR, last_assistant_ts: now - 5 * HOUR,
      snippet: "比价表已发你，最低价那家交期要多 3 天，这个需要你拍板。"
    }),
    item({
      id: "demo-rest-3", source: "codex", kind: "seen", answered: true,
      workspace: "tracking", title: "给埋点表补全缺失的事件说明",
      last_event_ts: now - 3 * HOUR, last_assistant_ts: now - 3 * HOUR,
      snippet: "一共补了 18 个事件的中文说明，另有 2 个事件在代码里查不到，已标黄。"
    }),
    item({
      id: "demo-rest-4", source: "claude", kind: "seen", answered: true,
      workspace: "faq", title: "把 FAQ 改写成客服话术",
      last_event_ts: now - 6 * HOUR, last_assistant_ts: now - 6 * HOUR,
      snippet: "已按「先共情、再给方案、最后确认」的结构重写 12 条 FAQ。"
    }),
    item({
      id: "demo-rest-5", source: "dsh", kind: "idle", answered: false,
      workspace: "default-workspace", title: "一句话解释什么是多模态",
      last_event_ts: now - 1 * DAY,
      last_user_text: "用一句话解释：什么是「多模态」？"
    }),
    item({
      id: "demo-rest-6", source: "doubao", kind: "idle", answered: true,
      workspace: "最近对话", title: "周末周边短途游推荐",
      last_event_ts: now - 1 * DAY - 5 * HOUR,
      last_user_text: "周末想出去走走，2 小时车程内有什么推荐？",
      snippet: "推荐 3 个 2 小时车程内的目的地：古北水镇、雁栖湖、野鸭湖，当天来回都来得及。"
    }),
    item({
      id: "demo-rest-7", source: "muse", kind: "seen", answered: true,
      workspace: "", title: "Muse 对话",
      last_event_ts: now - 8 * HOUR, last_assistant_ts: now - 8 * HOUR,
      last_user_text: "新客和老客应该用同一套考核指标吗？",
      snippet: "别用同一套：新客看触达成本和首单转化，老客看复购率和客单价，两件事分开考核才不会被平均掉。"
    }),
    item({
      id: "demo-rest-8", source: "dot", kind: "seen", answered: true,
      workspace: "每日一问", title: "怎么判断一个页面改版有没有效",
      last_event_ts: now - 10 * HOUR, last_assistant_ts: now - 10 * HOUR,
      snippet: "看两个数：核心转化的转化率有没有涨，以及用户完成任务的时间有没有变短。"
    }),
    item({
      id: "demo-rest-9", source: "antigravity", kind: "ignored", answered: true,
      workspace: "media-spend", title: "整理上月投放渠道花费明细",
      last_event_ts: now - 1 * DAY - 6 * HOUR, last_assistant_ts: now - 1 * DAY - 6 * HOUR,
      snippet: "明细已按渠道列好，总额与财务系统对得上。"
    }),

    // ── 自动化任务（点顶部「自动化任务」才出现） ──
    item({
      id: "demo-auto-1", source: "workbuddy", kind: "done", is_auto: true,
      answered: true, unseen: true, workspace: "price-watch",
      title: "每日 9 点：抓取竞品价格变动",
      last_event_ts: now - 50 * MIN, last_assistant_ts: now - 50 * MIN,
      snippet: "今天有 3 个 SKU 降价，最大降幅 12%（A 家 500ml 装）。"
    }),
    item({
      id: "demo-auto-2", source: "codex", kind: "seen", is_auto: true,
      answered: true, workspace: "cleanup",
      title: "每周一：清理过期素材文件",
      last_event_ts: now - 1 * DAY, last_assistant_ts: now - 1 * DAY,
      snippet: "已清理 24 个过期文件，释放 1.8 GB。"
    }),
    item({
      id: "demo-auto-3", source: "claude", kind: "seen", is_auto: true,
      answered: true, workspace: "ticket-digest",
      title: "每天 18 点：汇总今日工单",
      last_event_ts: now - 1 * DAY - 2 * HOUR, last_assistant_ts: now - 1 * DAY - 2 * HOUR,
      snippet: "今日新增 36 单，已解决 31 单，5 单待跟进。"
    })
  ];

  return { skipped_auto: 9, items: items };
})();
