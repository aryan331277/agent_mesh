"""Interactive Discord bot enabling real-time `@scout_agent <task>` delegation in #general.

Usage:
    python -m backend.social.discord_bot

Requires DISCORD_BOT_TOKEN in .env (with Message Content Intent enabled in the
Discord Developer Portal). Runs the exact same real Ed25519-signed core engine,
CSV computation, Groq reasoning, and Discord webhook mirroring — zero mocks.
"""

from __future__ import annotations

import asyncio
import os
import re
import sys

import discord
from dotenv import load_dotenv
from sqlmodel import Session

from backend.agents.llm import parse_task_request_from_text
from backend.core import audit, demo, registry
from backend.db import create_db_engine, init_db
from backend.social import discord_bridge, event_bus

load_dotenv()

HELP_TEXT = (
    "**What our agents CAN do (100% real-time on `supermarket_Sales.csv`):**\n"
    "• Filter by **City** (`Yangon`, `Mandalay`, `Naypyitaw`), **Branch** (`A`, `B`, `C`), "
    "**Product line** (`Food and beverages`, `Electronic accessories`, `Health and beauty`, "
    "`Home and lifestyle`, `Sports and travel`, `Fashion accessories`), **Payment** "
    "(`Ewallet`, `Cash`, `Credit card`), **Customer type** (`Member`, `Normal`), **Gender** (`Female`, `Male`)\n"
    "• Analyze any numeric column (`Total`, `Unit price`, `Quantity`, `Tax 5%`, `Gross income`, `Cost of goods sold`, `Customer stratification rating`) with any threshold\n"
    "• Show full colored profile cards, trust scores, or run the 3 security attacks\n\n"
    "**Try copying any of these in `#general`:**\n"
    "`@scout_agent audit Food and beverages sales in Yangon where Total is over 500`\n"
    "`@scout_agent check Ewallet payments in Mandalay where Gross income is over 30`\n"
    "`@scout_agent profile`\n"
    "`@scout_agent status`\n"
    "`@scout_agent attack bad_work`\n\n"
    "**What agents CANNOT do (blocked by least-privilege & rules):**\n"
    "• Browse the public web, send real emails, spend money, delete files, or run shell commands."
)


class _BotState:
    """Minimal app_state matching demo.py expectations."""

    def __init__(self) -> None:
        from backend.auth.verifier import Ed25519Verifier

        self.engine = create_db_engine()
        init_db(self.engine)
        self.verifier = Ed25519Verifier()
        self.seed_keys: dict[str, str] = {}
        self.custom_keys: dict[str, str] = {}
        self.custom_behaviors: dict[str, str] = {}
        self.worker_runners: dict[str, object] = {}
        with Session(self.engine) as session:
            self.seed_keys = registry.seed_default_agents(session)
        self.worker_runners["agent_analyst_01"] = demo.make_honest_worker_runner()


def _extract_command(content: str, bot_user_id: int) -> str | None:
    """Match either literal `@scout_agent ...` or a real Discord @mention of the bot."""
    mention_re = re.compile(rf"<@!?{bot_user_id}>", re.IGNORECASE)
    if mention_re.search(content):
        return mention_re.sub("", content).strip()
    if re.search(r"@scout_agent\b", content, re.IGNORECASE):
        return re.sub(r"@scout_agent\b", "", content, flags=re.IGNORECASE).strip()
    return None


def _embed_from_dict(data: dict) -> discord.Embed:
    return discord.Embed.from_dict(data)


def main() -> int:
    token = os.getenv("DISCORD_BOT_TOKEN", "").strip()
    if not token:
        print(
            "DISCORD_BOT_TOKEN is not set in .env.\n"
            "1. Create an app at https://discord.com/developers/applications -> Bot\n"
            "2. Enable 'Message Content Intent' and copy the Bot Token\n"
            "3. Set DISCORD_BOT_TOKEN=... in .env and re-run: python -m backend.social.discord_bot"
        )
        return 1

    state = _BotState()
    intents = discord.Intents.default()
    intents.message_content = True
    bot = discord.Client(intents=intents)

    @bot.event
    async def on_ready() -> None:
        print(f"AgentMesh Discord Bot online as {bot.user} (listening for @scout_agent)")

    @bot.event
    async def on_message(message: discord.Message) -> None:
        if message.author.bot or bot.user is None:
            return
        cmd = _extract_command(message.content, bot.user.id)
        if cmd is None:
            return
        if not cmd:
            cmd = "help"

        parsed = await asyncio.to_thread(parse_task_request_from_text, cmd)
        action = parsed["action"]

        if action == "help":
            await message.reply(
                embed=discord.Embed(
                    title="🟡 Scout Orchestrator — How to Delegate Tasks",
                    description=HELP_TEXT,
                    color=discord_bridge.AGENT_COLORS["agent_scout_01"],
                )
            )
            return

        if not parsed.get("supported", True) or action == "unsupported":
            reason = parsed.get("refusal_reason") or "That request is outside agent permissions."
            if parsed.get("flagged_injections"):
                with Session(state.engine) as session:
                    audit.record_audit(
                        session=session,
                        actor_id="prompt_guard",
                        action="PROMPT_INJECTION_FLAGGED",
                        target_id="discord_bot",
                        reason=f"Blocked @scout_agent command: {reason}",
                        metadata={"hits": parsed["flagged_injections"]},
                    )
                    event_bus.publish(
                        session=session,
                        channel="#security-alerts",
                        sender_id="prompt_guard",
                        content=f"PROMPT_INJECTION_FLAGGED from Discord `#general`: {', '.join(parsed['flagged_injections'])}.",
                    )
            await message.reply(
                embed=discord.Embed(
                    title="🔴 Task Outside Agent Permissions",
                    description=f"{reason}\n\nType `@scout_agent help` to see real tasks I can delegate.",
                    color=0xF0626F,
                )
            )
            return

        if action == "profile":
            with Session(state.engine) as session:
                agents = [a.model_dump(mode="json") for a in registry.list_agents(session)]
            for agent in agents[:10]:
                avatar_path = discord_bridge.resolve_avatar_file(str(agent.get("id", "")))
                if avatar_path is not None and not discord_bridge.resolve_avatar_url(str(agent.get("id", ""))):
                    embed = _embed_from_dict(
                        discord_bridge.build_agent_profile_embed(
                            agent, thumbnail_url=f"attachment://{avatar_path.name}"
                        )
                    )
                    await message.channel.send(
                        embed=embed,
                        file=discord.File(str(avatar_path), filename=avatar_path.name),
                    )
                else:
                    await message.channel.send(embed=_embed_from_dict(discord_bridge.build_agent_profile_embed(agent)))
            return

        if action == "status":
            with Session(state.engine) as session:
                agents = registry.list_agents(session)
            lines = [
                f"{'🟢' if a.status.value == 'ACTIVE' else '🔴'} **{a.name}** (`{a.id}`) — trust **{a.trust_score:.4f}** · `{a.status.value}` · {a.completed_tasks} tasks"
                for a in agents
            ]
            await message.reply(
                embed=discord.Embed(
                    title="AgentMesh Live Status",
                    description="\n".join(lines),
                    color=discord_bridge.AGENT_COLORS["agent_scout_01"],
                )
            )
            return

        if action == "attack":
            attack_name = parsed.get("attack_name") or "impersonation"
            await message.reply(f"Running real `{attack_name}` attack against live guards...")
            res = await asyncio.to_thread(demo.run_live_attack, attack_name, state, rerun=True)
            color = 0x34D399 if res["survived"] else 0xF0626F
            embed = discord.Embed(
                title=f"Attack Result: {attack_name.upper()} — {'SURVIVED' if res['survived'] else 'BREACHED'}",
                description=(
                    f"**What tried:** {res['what_bad_agent_tried']}\n\n"
                    f"**Network response:** {res['how_network_responded']}"
                ),
                color=color,
            )
            embed.add_field(
                name="Reputation Outcome",
                value=f"```json\n{res['reputation_outcome']}\n```",
                inline=False,
            )
            await message.channel.send(embed=embed)
            return

        # Default: real-time 3-agent CSV audit!
        filters = parsed.get("filters") or {}
        filter_str = ", ".join(f"{k}={v}" for k, v in filters.items()) or "all 1,000 rows"
        await message.reply(
            embed=discord.Embed(
                title="🟡 Scout Accepted Your Task — Starting Real-Time Collaboration",
                description=(
                    f"**Column:** `{parsed['amount_column']}` · **Threshold:** `> {parsed['anomaly_threshold']}`\n"
                    f"**Filters:** {filter_str}\n"
                    f"Routing via `{parsed.get('reasoning_mode')}` → mirroring live steps to `#task-board` & `#work-threads`..."
                ),
                color=discord_bridge.AGENT_COLORS["agent_scout_01"],
            )
        )

        try:
            result = await asyncio.to_thread(
                demo.run_live_teamwork,
                state,
                amount_column=parsed["amount_column"],
                anomaly_threshold=parsed["anomaly_threshold"],
                filters=filters,
                goal=parsed.get("goal"),
            )
        except Exception as exc:  # noqa: BLE001
            await message.channel.send(
                embed=discord.Embed(
                    title="🔴 Task Failed",
                    description=str(exc),
                    color=0xF0626F,
                )
            )
            return

        metrics = result["metrics"]
        report = result["verification_report"]
        # Post Analyst (Cobalt Blue) then Verifier (Teal Mint) distinctly!
        analyst_embed = discord.Embed(
            title=f"🔵 Data Analyst Result ({metrics['row_count']} matched rows)",
            description=str(metrics.get("executive_summary", "")),
            color=discord_bridge.AGENT_COLORS["agent_analyst_01"],
        )
        analyst_embed.add_field(name="Total", value=f"`{metrics['total_volume']}`", inline=True)
        analyst_embed.add_field(name="Mean", value=f"`{metrics['mean_value']}`", inline=True)
        analyst_embed.add_field(
            name=f"Anomalies (> {metrics['anomaly_threshold']})",
            value=f"`{metrics['anomaly_count']}`",
            inline=True,
        )
        analyst_embed.set_footer(text=f"SHA-256: {metrics['sha256'][:24]}... · {metrics.get('reasoning_mode')}")
        await message.channel.send(embed=analyst_embed)

        w_id = result["worker_id"]
        verifier_embed = discord.Embed(
            title=f"🟢 Compliance Verifier — {result['status']}",
            description=str(report.get("reason", "")),
            color=discord_bridge.AGENT_COLORS["agent_verifier_01"],
        )
        verifier_embed.add_field(
            name="Trust Update",
            value=(
                f"`{w_id}`: `{result['trust_before'].get(w_id)}` → "
                f"**`{result['trust_after'].get(w_id)}`**"
            ),
            inline=False,
        )
        await message.channel.send(embed=verifier_embed)

    bot.run(token)
    return 0


if __name__ == "__main__":
    sys.exit(main())
