// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

// 中文 UI 字符串。
export default {
  nav: {
    dashboard: "仪表盘",
    plans: "计划控制台",
    audit: "审计",
    profile: "个人资料",
    settings: "设置",
    help: "帮助",
    signOut: "退出登录",
    signIn: "登录",
  },
  common: {
    version: "版本",
    search: "搜索",
    backend: "后端",
    online: "在线",
    offline: "离线",
    yes: "是",
    no: "否",
    required: "需要",
    held: "暂存",
    unreachable: "不可达",
    expand: "展开",
    collapse: "收起",
  },
  pages: {
    dashboard: {
      plans: "计划",
      dispatched: "已下发",
      auditRecords: "审计记录",
      verdicts: "Sage 判定",
      recentAudit: "最近审计",
    },
    login: {
      title: "登录 NereidPilot",
      body:
        "NereidSphere 是整个套件唯一的登录入口。Pilot 通过一次性 NS 票据换取本地会话。",
      button: "使用 NereidSphere 登录",
    },
    profile: {
      subject: "主体 (sub)",
      username: "用户名",
      name: "姓名",
      email: "邮箱",
      roles: "角色",
      authMode: "认证模式",
      save: "保存资料",
    },
    settings: {
      authMode: "认证模式",
      backend: "后端",
      version: "版本",
      sso: "SSO",
      ssoBody:
        "模式 1（NS 票据）。通过后端的 SSO_MODE / NS_BASE_URL / NS_CLIENT_SECRET 配置。",
      language: "语言",
      save: "保存",
      predictor: "LLM 预测器（OpenAI 兼容）",
      baseUrl: "Base URL",
      model: "模型",
      apiKey: "API 密钥",
      timeout: "超时（秒）",
      maxSteps: "最大步骤",
      savePredictor: "保存预测器",
      testConnection: "测试连接",
      testOk: "成功",
      testFail: "失败",
    },
    help: {
      searchPlaceholder: "搜索帮助…",
      noMatch: "没有匹配的帮助",
    },
    planConsole: {
      newIntent: "新建意图",
      intent: "意图",
      token: "确认令牌（仅写步骤）",
      create: "创建 Plan",
      backend: "后端",
      backendBody: "API 在 :8000（已代理）。只有 Sage 判定为 allow 的 Plan 才经 Link command_task 下发。",
      step: "步骤",
      tool: "工具",
      args: "参数",
      readOnly: "只读",
      confirm: "确认",
      write: "写",
      auditHint: "完整轨迹见「审计」菜单。",
      examples: "示例（点击填入）：",
      confirmResubmit: "确认并重新提交",
      history: "最近的 Plan（点击行查看完整 Plan JSON）",
    },
    audit: {
      planId: "Plan ID",
      decision: "判定",
      device: "设备",
      result: "结果",
      timestamp: "时间戳",
      intent: "意图",
      sageResult: "Sage 判定",
      dispatched: "已下发",
      steps: "步骤",
      planJson: "Plan JSON",
    },
  },
  helpDocs: {
    dashboard: {
      title: "仪表盘",
      body: `# 仪表盘

来自 PostgreSQL 的概览计数：Plan 总数、已下发数、审计记录数，
以及 Sage 判定分布。最近审计行按 plan_id 显示最新活动。

后端健康指示反映 :8000 的 GET /health。`,
    },
    "plan-console": {
      title: "计划控制台",
      body: `# 计划控制台

提交意图后，Pilot 会生成一个 Plan：按元工具目录编排的有序步骤，
read_only 始终取自目录，绝不由模型决定。

只有 NereidSage 判定为 allow 的 Plan 才下发，经 NereidLink
command_task。写步骤（invoke_device）始终需要确认，未确认前保持
暂存。

## 试试
- "List devices" —— 只读，直接下发。
- "Invoke the pump" —— 写操作，以 confirm_required 暂存。`,
    },
    audit: {
      title: "审计",
      body: `# 审计

每次调用都按 plan_id 记录：Sage 判定 id 与版本、设备、确认令牌
是否存在、结果与时间戳。边缘侧 NereidAgent 记录同样的字段，
Horizon 可按 plan_id 追踪完整链路。

存储为 PostgreSQL（plans + audit_records），由 migration 显式
建立，绝不在启动时自动创建。`,
    },
    sso: {
      title: "SSO / 单点登录",
      body: `# SSO（NereidSphere 票据，模式 1）

NereidSphere 是唯一与 NereidIdentity 通信 OIDC 的组件。Pilot
信任 NS 票据：

1. 登录 -> NS /auth/enter/nereidpilot（必要时先做 OIDC 登录）。
2. NS 签发一次性、30 秒、受众绑定的票据。
3. Pilot 服务端验票，JIT 建立本地用户，并设置签名会话 cookie。

Pilot 绝不信任浏览器传入的身份头。本地模式（SSO_MODE=local）
仅为开发 break-glass。`,
    },
  },
};
