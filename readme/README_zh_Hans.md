# Waifu Plugin

一个 LangBot 插件，旨在利用程式逻辑搭配 LLM 创建真实感聊天机器人，探索真实的聊天体验。

**Language / 语言**: [简体中文](README_zh_Hans.md) | [English](README_en.md) | [返回主页](../README.md)

[![Github stars](https://img.shields.io/github/stars/ElvisChenML/Waifu?color=cd7373&logo=github&style=flat-square)](https://github.com/ElvisChenML/Waifu/stargazers)
![github top language](https://img.shields.io/github/languages/top/ElvisChenML/Waifu?logo=github)
[![Static Badge](https://img.shields.io/badge/%E7%A4%BE%E5%8C%BA%E7%BE%A4-619154800-purple)](https://qm.qq.com/q/PClALFK242)
[![Static Badge](https://img.shields.io/badge/Waifu%E6%8F%92%E4%BB%B6%E4%BA%A4%E6%B5%81%E7%BE%A4-472263434-green)]

> 社区群为 LangBot 社区群，有项目主程序或插件相关问题可至群内询问。提问前请先查看文档及 Issue。

> **重要提示：** Waifu 项目后续将仅做必要的更新维护，2.0 及后续的功能将以独立项目呈现 [Husbando](https://github.com/ElvisChenML/Husbando)。

## Features

- **多级记忆系统**：短期 + 长期记忆总结
- **角色卡系统**：私聊 / 群聊独立模板
- **剧情模式**：旁白、好感度系统
- **拟人化模式**：打字延迟、分段回复
- **主动问候**：用户不活跃时自动发起
- **情绪感知**：分析用户情绪并调整回复语气
- **生活事件**：为角色虚构日常活动
- **联网搜索**：AI 自主决策是否搜索
- **破甲模式**：多位置提示注入
- **思维链**：提升拟人化程度

## Installation

1. 配置完成 [LangBot](https://github.com/RockChinQ/LangBot) 主程序
2. 在 LangBot **插件市场** 中搜索 `Waifu` 安装
3. 或在管理面板的插件页面中填入仓库地址：

```
https://github.com/ElvisChenML/Waifu
```

或查看详细的 [插件安装说明](https://docs.langbot.app/plugin/plugin-intro.html)

## Configuration

安装后在 LangBot 插件管理界面配置以下参数：

### 基础设置

| 配置项 | 类型 | 默认值 | 说明 |
|--------|------|--------|------|
| `character` | 字符串 | `default` | 角色卡名称。`default` 自动选择模板，`off` 不使用预设 |
| `llm_model` | 模型选择 | 第一个可用模型 | Waifu 使用的 LLM 模型 |
| `summarization_mode` | 布尔 | `true` | 启用长期记忆总结，关闭则超出限制直接截断 |
| `short_term_memory_size` | 整数 | `2000` | 短期对话记忆的最大字符数 |

### 模式设置

| 配置项 | 类型 | 默认值 | 说明 |
|--------|------|--------|------|
| `story_mode` | 布尔 | `false` | 剧情模式（旁白、好感度系统），仅私聊生效 |
| `thinking_mode` | 布尔 | `false` | 思维链，提升拟人化程度，可能影响回复风格 |
| `personate_mode` | 布尔 | `true` | 拟人化模式：打字延迟、分段回复 |
| `jail_break_mode` | 选择 | `off` | 破甲提示注入位置：`off` / `before` / `after` / `end` / `all` |
| `emotion_mode` | 布尔 | `true` | 情绪感知：分析用户情感，自动调整回复语气 |
| `event_mode` | 布尔 | `true` | 生活事件：为角色虚构日常活动，丰富对话话题 |

### 回复设置

| 配置项 | 类型 | 默认值 | 说明 |
|--------|------|--------|------|
| `response_rate` | 浮点 | `1.0` | 群聊达到最小对话数后的回复概率（0.0-1.0） |
| `group_response_delay` | 整数 | `0` | 群聊生成回复前的等待秒数（消息合并窗口） |
| `person_response_delay` | 整数 | `5` | 私聊生成回复前的等待秒数 |

### 主动问候设置

| 配置项 | 类型 | 默认值 | 说明 |
|--------|------|--------|------|
| `proactive_greeting_enabled` | 布尔 | `false` | 用户不活跃时启用主动问候 |
| `proactive_target_type` | 选择 | `person` | 主动问候目标类型：`person`（私聊）/ `group`（群聊） |
| `proactive_target_id` | 字符串 | 空 | 主动问候的目标用户/群 ID，留空则关闭 |

### 搜索设置

| 配置项 | 类型 | 默认值 | 说明 |
|--------|------|--------|------|
| `search_mode` | 布尔 | `false` | 联网搜索：AI 自主决定是否搜索并引入结果 |
| `search_api` | 选择 | `duckduckgo` | 搜索引擎：`duckduckgo` / `bing` / `google` |
| `search_api_key` | 字符串 | 空 | Bing 或 Google 的 API 密钥（Google 格式：`api_key:cx_id`） |

## Commands

> 命令组件分为两类：
> - **Command**：需要主动发送的指令
> - **EventListener**：监听消息事件自动触发，无需显式调用

### 基础命令

| 命令 | 说明 |
|------|------|
| `列出命令` | 列出所有支持的命令及介绍 |
| `全部记忆` | 显示当前所有长短期记忆 |
| `删除记忆` | 删除所有长短期记忆 |
| `加载配置` | 重新加载所有配置文件 |
| `撤回` | 从短期记忆中删除最后一条对话 |

### 剧情命令

| 命令 | 说明 |
|------|------|
| `修改数值[数值]` | 修改好感度数值，如 `修改数值100` |
| `态度` | 显示当前好感度对应的态度 |
| `停止活动` | 停止旁白计时器 |
| `开场场景` | 触发旁白输出角色卡中的开场场景 |
| `旁白` | 主动触发旁白推进剧情 |
| `继续` | 主动触发 Bot 继续回复推进剧情 |
| `控制人物[角色]\|[发言]` | 控制角色发言或触发 AI 生成角色消息 |
| `推进剧情[角色名称]` | 自动依序调用：旁白 → 控制人物 |

### 调试命令

| 命令 | 说明 |
|------|------|
| `请设计[内容]` | 设计一个列表 |
| `请选择[问题]\|[选项1,选项2]` | 从给定列表中选择 |
| `回答数字[问题]` | 返回数字答案 |
| `回答问题[系统提示]\|[用户提示]` | 可自定系统提示的问答模式 |

## Character Cards

### 目录结构

```
data/plugins/Waifu/
├── cards/      # 角色卡文件（.yaml）
├── config/     # 配置文件
└── data/       # 运行时数据（对话记录、记忆等）
```

`plugins/Waifu/templates/` 下存放模板文件，`data/plugins/Waifu/` 下的文件均由模板生成。

### 角色卡格式

```yaml
# 必填项
user_name: 老王           # 如何称呼用户
assistant_name: 苏苏      # 角色名字
language: 简体中文        # 对话语言
Profile:
  - 简介：你是…（角色人设描述）

# 非必填项
Skills:
  - 你说话温柔有梗，不用强势的词，让人感到舒服。
Background:
  - 你和用户透过 QQ 聊天。
Rules:
  - 介绍自己的时候，只说名字，不要带上职业等信息。
Prologue:
  - 每天，老王都会在学校门口卖西瓜……（开场场景描述）

# 剧情模式相关（非必填）
max_manner_change: 10
value_descriptions:
  - max: 100
    description:
      - 互动行为：保持适当距离，语言正式。
  - max: 500
    description:
      - 互动行为：进入暧昧阶段，言语间透露温柔和深情。
```

### 使用自定义角色卡

1. 参照模板 `plugins/Waifu/templates/default_person.yaml` 编写角色卡，例如 `example.yaml`
2. 将文件放入 `data/plugins/Waifu/cards/` 目录
3. 在 LangBot **插件管理面板 → Waifu → 配置** 中，将 `character` 项填写为 `example`，保存后生效

> **针对特定用户/群聊使用不同角色卡：**
> 在 `data/plugins/Waifu/config/` 下创建或编辑 `waifu_{会话ID}.yaml`，添加 `character: "example"` 一行即可覆盖全局配置。

## How It Works

1. **消息监听**：监听私聊/群聊消息事件
2. **情绪分析**：分析用户情绪状态（如启用）
3. **记忆检索**：获取短期记忆和长期记忆总结
4. **生活事件**：获取角色当前的虚构活动（如启用）
5. **联网搜索**：AI 决定是否需要搜索（如启用）
6. **思维链处理**：生成内部思考过程（如启用）
7. **回复生成**：基于上下文生成角色回复
8. **拟人化输出**：模拟打字延迟和分段回复（如启用）
9. **记忆更新**：更新短期记忆，必要时总结为长期记忆

## Version History

<details><summary>点击展开/收起</summary>

### Waifu! 3.0
- 兼容最新插件系统

### Waifu 2.0
- 情绪感知：分析用户情感状态，AI 自动调整回复语气
- 生活事件：为角色虚构日常活动，丰富对话话题
- 联网搜索：AI 自主决策是否搜索并引入上下文
- 迁移至 LangBot 插件新架构，支持插件管理界面配置

### Waifu 1.9
- 支持与其他插件同时运行，不再阻止后续事件
- 无需再修改群消息响应规则的随机响应概率
- 破限新增 `all` 模式，同时启用所有破限位置

### Waifu 1.6
- 新增 `character: off` 选项，不使用角色预设

### Waifu 1.5
- 新增群聊黑名单 `blacklist` 配置项
- 新增复读 `repeat_trigger` 配置项
- 新增最大旁白字数、最大思考字数配置

### Waifu 1.4
- 新增 `thinking_mode` 可关闭思维链
- 新增角色卡内置属性 `Prologue`（开场场景）及 `[开场场景]` 命令

### Waifu 1.3
- 新增集成破限，支持系统提示前/后/末尾三种位置
- 新增 `continued_rate` 自动延续发言
- 新增 `display_value` 控制是否每次显示数值
- 新增 `继续`、`剧情推进` 指令

### Waifu 1.2
- 群聊支持 @ 指令
- 消息支持图片
- 新增昵称识别

### Waifu 1.1
- 每个会话使用独立配置文件
- 新增撤回功能
- 新增消息累积处理
- 新增拟人模式（打字时间、分段回复）

### Waifu 1.0
- 基础框架：问答模块、角色模块、思考模块、记忆数据库、旁白、情绪感知、状态栏

</details>

## Contributing

1. Clone [LangBot](https://github.com/RockChinQ/LangBot)
2. Clone Waifu
3. 在 LangBot 根目录下新建 `plugins/` 目录
4. 将 Waifu 放在 `LangBot/plugins/` 目录下

## License

MIT

## Acknowledgments

- [LangBot](https://github.com/RockChinQ/LangBot) — 提供 Bot 功能及基础方法
- [LangGPT](https://github.com/langgptai/LangGPT) — 提供人物预设提示词范式
- [腾讯 TexSmart](https://ai.tencent.com/ailab/nlp/texsmart/zh/index.html) — 提供文本理解 API
- [CyberWaifu](https://github.com/Syan-Lin/CyberWaifu)、[koishi-plugin-aikanojo](https://github.com/HunterShenSmzh/koishi-plugin-aikanojo)、[Spit_chatBot](https://github.com/LUMOXu/Spit_chatBot) — 提供思路和代码参考
