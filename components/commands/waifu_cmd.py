"""Waifu Command component - Provides command interface for Waifu management.

Provides subcommands: memory, config, value, timer, help
"""

from __future__ import annotations

import logging

from langbot_plugin.api.definition.components.command.command import Command
from langbot_plugin.api.entities.builtin.command.context import ExecuteContext, CommandReturn

logger = logging.getLogger("Waifu.command")


class WaifuCommand(Command):

    async def initialize(self) -> None:
        @self.subcommand(
            name="memory",
            help="Display or manage memories",
            usage="waifu memory [all|session|latest|recall|L0-L5|threshold|delete]",
            aliases=["mem"],
        )
        async def cmd_memory(self, ctx: ExecuteContext):
            plugin = self.plugin
            launcher_id = str(ctx.session.launcher_id) if ctx.session else ""
            if launcher_id not in plugin.waifu_cache:
                yield CommandReturn(text="Waifu not initialized for this session. Send a message first.")
                return

            config = plugin.waifu_cache[launcher_id]
            sub = ctx.crt_params[0] if ctx.crt_params else "all"

            if sub == "all":
                yield CommandReturn(text=config.memory.get_all_memories())
            elif sub == "session":
                yield CommandReturn(text=config.memory.get_memories_session())
            elif sub == "latest":
                yield CommandReturn(text=config.memory.get_latest_memory())
            elif sub == "recall":
                yield CommandReturn(text=config.memory.get_last_recall_memories())
            elif sub.startswith("L") and len(sub) == 2 and sub[1].isdigit():
                level = int(sub[1])
                methods = {
                    0: config.memory.get_last_l0_recall_memories,
                    1: config.memory.get_last_l1_recall_memories,
                    2: config.memory.get_last_l2_recall_memories,
                    3: config.memory.get_last_l3_recall_memories,
                    4: config.memory.get_last_l4_recall_memories,
                    5: config.memory.get_last_l5_recall_memories,
                }
                fn = methods.get(level)
                if fn:
                    yield CommandReturn(text=fn())
                else:
                    yield CommandReturn(text=f"Invalid level: {sub}")
            elif sub == "threshold":
                yield CommandReturn(text=config.memory.format_thresholds())
            elif sub == "delete":
                resp = plugin.stop_timer(launcher_id)
                config.memory.delete_local_files()
                config.value_game.reset_value()
                yield CommandReturn(text=resp + "记忆已删除。")
            elif sub == "undo":
                result = await config.memory.remove_last_memory()
                yield CommandReturn(text=f"已撤回：\n{result}")
            else:
                yield CommandReturn(text=f"Unknown subcommand: {sub}\nUsage: waifu memory [all|session|latest|recall|L0-L5|threshold|delete|undo]")

        @self.subcommand(
            name="config",
            help="Reload Waifu configuration",
            usage="waifu config",
            aliases=["reload"],
        )
        async def cmd_config(self, ctx: ExecuteContext):
            plugin = self.plugin
            launcher_id = str(ctx.session.launcher_id) if ctx.session else ""
            if launcher_id not in plugin.waifu_cache:
                yield CommandReturn(text="Waifu not initialized for this session.")
                return
            launcher_type = plugin.waifu_cache[launcher_id].launcher_type
            await plugin.load_config(launcher_id, launcher_type)
            yield CommandReturn(text="配置已重载")

        @self.subcommand(
            name="value",
            help="View or change relationship value",
            usage="waifu value [view|set <amount>]",
            aliases=["val"],
        )
        async def cmd_value(self, ctx: ExecuteContext):
            plugin = self.plugin
            launcher_id = str(ctx.session.launcher_id) if ctx.session else ""
            if launcher_id not in plugin.waifu_cache:
                yield CommandReturn(text="Waifu not initialized for this session.")
                return
            config = plugin.waifu_cache[launcher_id]
            sub = ctx.crt_params[0] if ctx.crt_params else "view"

            if sub == "view":
                manner = config.value_game.get_manner_description()
                if manner:
                    yield CommandReturn(text=f"💕值：{config.value_game.get_value()}\n态度：{manner}")
                else:
                    yield CommandReturn(text="错误：未正确设定态度值相关配置")
            elif sub == "set" and len(ctx.crt_params) > 1:
                try:
                    amount = int(ctx.crt_params[1])
                    config.value_game.change_manner_value(amount)
                    yield CommandReturn(text=f"数值已改变：{amount}")
                except ValueError:
                    yield CommandReturn(text="请提供有效的数字")
            else:
                yield CommandReturn(text="Usage: waifu value [view|set <amount>]")

        @self.subcommand(
            name="timer",
            help="Stop narration timer",
            usage="waifu timer stop",
            aliases=["stop"],
        )
        async def cmd_timer(self, ctx: ExecuteContext):
            plugin = self.plugin
            launcher_id = str(ctx.session.launcher_id) if ctx.session else ""
            result = plugin.stop_timer(launcher_id)
            yield CommandReturn(text=result)

        @self.subcommand(
            name="help",
            help="Show all Waifu commands",
            usage="waifu help",
            aliases=["h"],
        )
        async def cmd_help(self, ctx: ExecuteContext):
            help_text = """Waifu Plugin Commands:
!waifu memory [all|session|latest|recall|L0-L5|threshold|delete|undo] - Memory management
!waifu config - Reload configuration
!waifu value [view|set <amount>] - Relationship value management
!waifu timer stop - Stop narration timer
!waifu emotion [view|reset] - Emotion state management
!waifu event [view|clear|today] - Event management
!waifu search [clear] - Search history management
!waifu help - Show this help"""
            yield CommandReturn(text=help_text)

        @self.subcommand(
            name="emotion",
            help="View or reset emotion state",
            usage="waifu emotion [view|reset]",
            aliases=["emo"],
        )
        async def cmd_emotion(self, ctx: ExecuteContext):
            plugin = self.plugin
            launcher_id = str(ctx.session.launcher_id) if ctx.session else ""
            if launcher_id not in plugin.waifu_cache:
                yield CommandReturn(text="Waifu not initialized for this session.")
                return
            config = plugin.waifu_cache[launcher_id]
            sub = ctx.crt_params[0] if ctx.crt_params else "view"

            if sub == "view":
                emotion = config.emotions.get_current_emotion()
                intensity = config.emotions.get_current_intensity()
                display = config.emotions.get_display_emotion() or config.emotions._format_emotion_display()
                yield CommandReturn(text=f"{display}\nEmotion: {emotion}\nIntensity: {intensity:.2f}")
            elif sub == "reset":
                config.emotions.reset()
                yield CommandReturn(text="Emotion state reset to neutral.")
            else:
                yield CommandReturn(text="Usage: waifu emotion [view|reset]")

        @self.subcommand(
            name="event",
            help="View or manage events",
            usage="waifu event [view|clear|today]",
            aliases=["evt"],
        )
        async def cmd_event(self, ctx: ExecuteContext):
            plugin = self.plugin
            launcher_id = str(ctx.session.launcher_id) if ctx.session else ""
            if launcher_id not in plugin.waifu_cache:
                yield CommandReturn(text="Waifu not initialized for this session.")
                return
            config = plugin.waifu_cache[launcher_id]
            sub = ctx.crt_params[0] if ctx.crt_params else "view"

            if sub == "view":
                if config.events._recent_events:
                    events_text = "\n".join([
                        f"- {e.content}" for e in config.events._recent_events[-5:]
                    ])
                    yield CommandReturn(text=f"Recent Events:\n{events_text}")
                else:
                    yield CommandReturn(text="No events recorded yet.")
            elif sub == "today":
                summary = config.events.get_daily_summary()
                yield CommandReturn(text=summary or "No events today.")
            elif sub == "clear":
                config.events.clear_events()
                yield CommandReturn(text="Event history cleared.")
            else:
                yield CommandReturn(text="Usage: waifu event [view|clear|today]")

        @self.subcommand(
            name="search",
            help="View or manage search history",
            usage="waifu search [view|clear]",
            aliases=["src"],
        )
        async def cmd_search(self, ctx: ExecuteContext):
            plugin = self.plugin
            launcher_id = str(ctx.session.launcher_id) if ctx.session else ""
            if launcher_id not in plugin.waifu_cache:
                yield CommandReturn(text="Waifu not initialized for this session.")
                return
            config = plugin.waifu_cache[launcher_id]
            sub = ctx.crt_params[0] if ctx.crt_params else "view"

            if sub == "view":
                if config.search._recent_searches:
                    searches_text = "\n".join([
                        f"- Q: {s.query}\n  A: {s.summary[:80]}" for s in config.search._recent_searches[-3:]
                    ])
                    yield CommandReturn(text=f"Recent Searches:\n{searches_text}")
                else:
                    yield CommandReturn(text="No searches recorded yet.")
            elif sub == "clear":
                config.search.clear_searches()
                yield CommandReturn(text="Search history cleared.")
            else:
                yield CommandReturn(text="Usage: waifu search [view|clear]")
        @self.subcommand(
            name="*",
            help="Fallback: show help for unknown subcommands",
            usage="waifu <subcommand>",
        )
        async def cmd_fallback(self, ctx: ExecuteContext):
            unknown = ctx.crt_params[0] if ctx.crt_params else ""
            hint = f'❌ 未知子命令: "{unknown}"\n\n' if unknown else ""
            help_text = (
                f"{hint}"
                "📖 Waifu 可用命令：\n"
                "  !waifu memory [all|session|latest|recall|L0-L5|threshold|delete|undo]\n"
                "  !waifu config        — 重载配置\n"
                "  !waifu value [view|set <数值>]  — 好感度管理\n"
                "  !waifu timer stop    — 停止旁白计时器\n"
                "  !waifu emotion [view|reset]  — 情绪状态\n"
                "  !waifu event [view|clear|today]  — 生活事件\n"
                "  !waifu search [view|clear]  — 搜索历史\n"
                "  !waifu help          — 显示此帮助"
            )
            yield CommandReturn(text=help_text)